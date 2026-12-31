"""Real loopback HTTP protocol tests, not a claim of running model inference."""
import base64
import copy
import io
import json
import socket
import threading
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image, PngImagePlugin

from buildbible.extensions.texture_workbench import TextureInputError
from buildbible.extensions.texture_workbench.model_backends import (
    ModelBackendError, probe_model_backend, render_model_preview,
)
from buildbible.extensions.texture_workbench import model_backends as module


def png(image, info=None):
    out = io.BytesIO(); image.save(out, format='PNG', pnginfo=info); return out.getvalue()


def pixels(data):
    with Image.open(io.BytesIO(data)) as image:
        image.load(); return image.copy()


def inputs():
    info = PngImagePlugin.PngInfo(); info.add_text('Private', 'PRIVATE-ORIGINAL-METADATA')
    source = png(Image.new('RGBA', (3, 3), (10, 20, 30, 75)), info)
    mask = Image.new('L', (3, 3), 0); mask.putpixel((1, 1), 128)
    return source, png(mask)


def workflow():
    return {
        '1': {'class_type': 'LoadImage', 'inputs': {'image': 'old.png'}},
        '2': {'class_type': 'LoadImageMask', 'inputs': {'image': 'mask.png', 'channel': 'red'}},
        '3': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'old prompt'}},
        '4': {'class_type': 'SaveImage', 'inputs': {'images': ['1', 0]}},
    }


def config(server, kind='images_edit'):
    result = {'id': 'test-backend', 'kind': kind, 'base_url': server['url']}
    if kind == 'images_edit':
        result['model'] = 'fixture-image-model'
    else:
        result.update(workflow=workflow(), bindings={'source': ['1', 'image'], 'mask': ['2', 'image'], 'prompt': ['3', 'text']}, output_node='4')
    return result


def multipart(headers, body):
    message = BytesParser(policy=default).parsebytes(('Content-Type: ' + headers['Content-Type'] + '\r\n\r\n').encode() + body)
    return {part.get_param('name', header='content-disposition'): part.get_payload(decode=True) for part in message.iter_parts()}


@pytest.fixture
def server():
    state = {'requests': [], 'pending': False, 'mode': 'ok',
             'image': png(Image.new('RGBA', (3, 3), (250, 100, 80, 0)))}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            self.handle_request()
        def do_POST(self):
            self.handle_request()
        def handle_request(self):
            body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
            state['requests'].append((self.command, self.path, dict(self.headers), body))
            status, data = 200, {}
            if self.path == '/models':
                data = {'data': [{'id': 'fixture-image-model'}]}
            elif self.path == '/object_info':
                data = {} if state['mode'] == 'missing_nodes' else {x['class_type']: {} for x in workflow().values()}
            elif self.path == '/upload/image':
                message = BytesParser(policy=default).parsebytes(('Content-Type: ' + self.headers['Content-Type'] + '\r\n\r\n').encode() + body)
                name = next(p.get_filename() for p in message.iter_parts() if p.get_filename())
                data = {'type': 'input', 'name': name, 'subfolder': ''}
            elif self.path == '/prompt':
                if state['mode'] == 'disconnect':
                    self.connection.shutdown(socket.SHUT_RDWR); self.connection.close(); return
                data = {'prompt_id': 'job-fixture'}
            elif self.path.startswith('/history/'):
                data = {} if state['pending'] else {'job-fixture': {
                    'status': {'completed': True, 'status_str': 'success'},
                    'outputs': {'4': {'images': [{'filename': 'result.png', 'subfolder': '', 'type': 'output'}]}},
                }}
                if state['mode'] == 'generation_failed':
                    data['job-fixture']['status'] = {'status_str': 'error'}
            elif self.path.startswith('/view?'):
                data = state['image']
            elif self.path == '/images/edits':
                data = {'data': [{'b64_json': base64.b64encode(state['image']).decode()}]}
                if state['mode'] == 'redirect':
                    self.send_response(302); self.send_header('Location', 'https://example.invalid/STEAL'); self.end_headers(); return
                if state['mode'] == 'url_only':
                    data = {'data': [{'url': 'https://example.invalid/STEAL'}]}
                if state['mode'] == 'malformed':
                    data = b'{NOT JSON; PRIVATE-KEY';
                if state['mode'] == 'http500':
                    status, data = 500, {'error': 'PRIVATE-KEY never include server body'}
            else:
                status = 404
            payload = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Content-Type', 'image/png' if self.path.startswith('/view?') else 'application/json')
            self.end_headers(); self.wfile.write(payload)
    http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    state['url'] = f'http://127.0.0.1:{http.server_port}'
    thread = threading.Thread(target=http.serve_forever, daemon=True); thread.start()
    try:
        yield state
    finally:
        http.shutdown(); http.server_close(); thread.join(timeout=5)


def run(server, kind='images_edit', **kwargs):
    source, mask = inputs()
    return render_model_preview(source, mask, config=config(server, kind), prompt='change only the marked pixel',
                                allow_model_request=True, timeout=1, poll_interval=0.02, **kwargs)


@pytest.mark.parametrize('kind', ['comfyui', 'images_edit'])
def test_real_protocol_returns_masked_png_and_no_false_owner_acceptance(server, kind):
    source, mask = inputs()
    result = run(server, kind)
    before, after = pixels(source), pixels(result.png)
    for y in range(3):
        for x in range(3):
            if (x, y) != (1, 1):
                assert after.getpixel((x, y)) == before.getpixel((x, y))
            assert after.getpixel((x, y))[3] == 75
    assert after.getpixel((1, 1)) != before.getpixel((1, 1))
    assert result.receipt['outside_mask_changed_pixels'] == 0
    assert result.receipt['owner_approved'] is False
    assert result.receipt['model_edit']['local_transport'] is True
    assert 'PRIVATE-ORIGINAL-METADATA' not in json.dumps(result.receipt)
    assert not any('/interrupt' in row[1] or row[1] == '/queue' for row in server['requests'])


def test_images_edit_mask_polarity_credential_separation_and_metadata_removal(server, monkeypatch):
    monkeypatch.setenv('TEST_TEXTURE_KEY', 'PRIVATE-KEY')
    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:1')
    binding = config(server); binding['api_key_env'] = 'TEST_TEXTURE_KEY'
    source, mask = inputs()
    result = render_model_preview(source, mask, config=binding, prompt='fix texture', allow_model_request=True)
    call = server['requests'][0]
    assert call[2]['Authorization'] == 'Bearer PRIVATE-KEY'
    parts = multipart(call[2], call[3])
    assert parts['model'] == b'fixture-image-model'
    decoded_mask = pixels(parts['mask'])
    assert decoded_mask.getpixel((1, 1))[3] == 0
    assert decoded_mask.getpixel((0, 0))[3] == 255
    assert 'Private' not in pixels(parts['image']).info
    assert pixels(parts['image']).tobytes() == pixels(source).tobytes()
    assert 'PRIVATE-KEY' not in json.dumps(result.receipt)


def test_comfy_explicit_bindings_immutable_template_and_ticket_callbacks(server):
    binding = config(server, 'comfyui'); original = copy.deepcopy(binding)
    events = []
    def prepared(ticket):
        assert not server['requests']
        events.append(('prepared', ticket))
    def submitted(ticket):
        assert server['requests'][-1][1] == '/prompt'
        events.append(('submitted', ticket))
    source, mask = inputs()
    result = render_model_preview(source, mask, config=binding, prompt='specific edit', allow_model_request=True,
                                  on_prepared=prepared, on_submitted=submitted)
    assert original == binding
    assert [kind for kind, _ in events] == ['prepared', 'submitted']
    assert events[1][1]['remote_id'] == 'job-fixture'
    posted = json.loads(next(row[3] for row in server['requests'] if row[1] == '/prompt'))
    assert posted['prompt']['3']['inputs']['text'] == 'specific edit'
    assert posted['prompt']['1']['inputs']['image'].endswith('-source.png')
    assert posted['prompt']['2']['inputs']['image'].endswith('-mask.png')
    assert events[0][1]['request_id'] == posted['client_id']
    assert result.receipt['model_edit']['ticket'] == events[1][1]


def test_timeout_resume_polls_same_comfy_job_without_resubmitting(server):
    source, mask = inputs(); binding = config(server, 'comfyui'); server['pending'] = True
    with pytest.raises(ModelBackendError, match='generation_pending') as caught:
        render_model_preview(source, mask, config=binding, prompt='edit', allow_model_request=True, timeout=0.1, poll_interval=0.02)
    ticket = caught.value.ticket
    assert caught.value.remote_may_be_running
    assert ticket['remote_id'] == 'job-fixture'
    assert sum(path == '/prompt' for _, path, _, _ in server['requests']) == 1
    count = len(server['requests']); server['pending'] = False
    result = render_model_preview(source, mask, config=binding, prompt='edit', allow_model_request=True, resume_ticket=ticket)
    assert result.png and all(row[0] == 'GET' for row in server['requests'][count:])
    with pytest.raises(TextureInputError, match='does not match'):
        render_model_preview(source, mask, config=binding, prompt='changed', allow_model_request=True, resume_ticket=ticket)
    assert sum(path == '/prompt' for _, path, _, _ in server['requests']) == 1


def test_cancel_does_not_interrupt_other_comfy_jobs(server):
    stop = [False]
    def accepted(ticket):
        stop[0] = True
    with pytest.raises(ModelBackendError, match='waiting_cancelled') as caught:
        run(server, 'comfyui', cancelled=lambda: stop[0], on_submitted=accepted)
    assert caught.value.remote_may_be_running and caught.value.ticket['remote_id'] == 'job-fixture'
    assert '/interrupt' not in [row[1] for row in server['requests']]


def test_interrupted_post_is_unknown_and_never_automatically_retried(server):
    server['mode'] = 'disconnect'; saved = []
    with pytest.raises(ModelBackendError, match='submission_unknown') as caught:
        run(server, 'comfyui', on_prepared=lambda ticket: saved.append(ticket))
    assert caught.value.remote_may_be_running
    assert caught.value.ticket['request_id'] == saved[0]['request_id']
    assert sum(path == '/prompt' for _, path, _, _ in server['requests']) == 1


@pytest.mark.parametrize('mode,code', [('redirect', 'backend_http_302'), ('http500', 'backend_http_500'),
                                       ('url_only', 'expected_single_base64'), ('malformed', 'invalid_backend_json')])
def test_errors_sanitized_no_redirect_or_result_url_download(server, mode, code):
    server['mode'] = mode
    with pytest.raises(ModelBackendError, match=code) as caught:
        run(server)
    assert 'PRIVATE-KEY' not in str(caught.value)
    assert len(server['requests']) == 1
    if mode in ('http500', 'malformed'):
        assert caught.value.remote_may_be_running


def test_wrong_output_size_is_not_resized(server):
    server['image'] = png(Image.new('RGB', (2, 2)))
    with pytest.raises(ModelBackendError, match='size_mismatch'):
        run(server)


def test_response_limit(server, monkeypatch):
    monkeypatch.setattr(module, 'JSON_LIMIT', 20)
    with pytest.raises(ModelBackendError, match='response_too_large'):
        run(server)


def test_missing_node_failure_occurs_before_upload(server):
    server['mode'] = 'missing_nodes'
    assert probe_model_backend(config(server, 'comfyui'))['ready'] is False
    with pytest.raises(ModelBackendError, match='nodes_missing'):
        run(server, 'comfyui')
    assert all(row[0] == 'GET' for row in server['requests'])


def test_unapproved_request_missing_key_and_bad_inputs_never_touch_network(server, monkeypatch):
    source, mask = inputs(); binding = config(server)
    with pytest.raises(ModelBackendError, match='not_authorized'):
        render_model_preview(source, mask, config=binding, prompt='edit')
    with pytest.raises(TextureInputError):
        render_model_preview(source, mask, config=binding, prompt='edit', allow_model_request=True, expected_source_sha256='0'*64)
    with pytest.raises(TextureInputError):
        render_model_preview(source, mask, config=binding, prompt='', allow_model_request=True)
    binding['api_key_env'] = 'NO_SUCH_TEXTURE_KEY'; monkeypatch.delenv('NO_SUCH_TEXTURE_KEY', raising=False)
    with pytest.raises(ModelBackendError, match='missing_or_invalid_api_key'):
        render_model_preview(source, mask, config=binding, prompt='edit', allow_model_request=True)
    assert not server['requests']


@pytest.mark.parametrize('endpoint', ['http://example.invalid/v1', 'https://example.invalid/v1',
                                      'http://127.0.0.1:0', 'http://user:key@127.0.0.1',
                                      'http://127.0.0.1?key=x', 'file:///data', 'http://127.0.0.1/a/../b'])
def test_owner_endpoint_policy_not_user_supplied_url(server, endpoint):
    binding = config(server); binding['base_url'] = endpoint
    source, mask = inputs()
    with pytest.raises(TextureInputError):
        render_model_preview(source, mask, config=binding, prompt='edit', allow_model_request=True)
    assert not server['requests']


def test_read_only_probe_is_not_claimed_generation(server):
    result = probe_model_backend(config(server))
    assert result['ready'] and result['model_listed']
    assert result['generation_verified'] is False
    assert [row[1] for row in server['requests']] == ['/models']


def test_noop_does_not_spend_a_request(server):
    source, _ = inputs()
    result = render_model_preview(source, png(Image.new('L', (3, 3))), config=config(server), prompt='edit', allow_model_request=True)
    assert result.png == source and result.receipt['no_op']
    assert not server['requests']


def test_owner_smoke_tool_defaults_to_plan_then_runs_only_when_authorized(server, tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys
    root = Path(__file__).resolve().parents[1]
    binding_path = tmp_path / 'owner.json'
    binding_path.write_text(json.dumps(config(server)), encoding='utf-8')
    source, mask = inputs()
    (tmp_path / 'source.png').write_bytes(source)
    (tmp_path / 'mask.png').write_bytes(mask)
    command = [sys.executable, str(root / 'tools/workbench/model_preview.py'), '--binding', str(binding_path),
               '--source', str(tmp_path / 'source.png'), '--mask', str(tmp_path / 'mask.png'), '--prompt', 'edit',
               '--out', str(tmp_path / 'preview')]
    plan = subprocess.run(command, capture_output=True, text=True, timeout=20)
    assert plan.returncode == 0, plan.stderr
    assert json.loads(plan.stdout)['status'] == 'plan_only'
    assert not server['requests'] and not (tmp_path / 'preview').exists()
    execute = subprocess.run(command + ['--execute'], capture_output=True, text=True, timeout=20)
    assert execute.returncode == 0, execute.stderr
    assert (tmp_path / 'preview/preview.png').is_file()
    assert (tmp_path / 'preview/prepared.json').is_file()
    assert json.loads((tmp_path / 'preview/receipt.json').read_text())['owner_approved'] is False
    assert (tmp_path / 'source.png').read_bytes() == source
    assert len(server['requests']) == 1
    repeat = subprocess.run(command + ['--execute'], capture_output=True, text=True, timeout=20)
    assert repeat.returncode == 2, 'Must not overwrite or re-send the same output folder'
    assert len(server['requests']) == 1


def test_ticket_persistence_failure_does_not_create_duplicate_submission(server):
    def fail(ticket):
        raise OSError('private filesystem detail')
    with pytest.raises(ModelBackendError, match='ticket_persistence_failed') as error:
        run(server, 'comfyui', on_submitted=fail)
    assert error.value.ticket['remote_id'] == 'job-fixture'
    assert error.value.remote_may_be_running
    assert 'private filesystem' not in str(error.value)
    assert sum(path == '/prompt' for _, path, _, _ in server['requests']) == 1


def test_prepared_intent_failure_never_calls_backend(server):
    def fail(ticket):
        raise OSError('failed durable intent')
    with pytest.raises(ModelBackendError, match='intent_persistence_failed'):
        run(server, 'comfyui', on_prepared=fail)
    assert not server['requests']
