"""BB-51.1 integration: real jobs, real PNGs and loopback HTTP (not model inference)."""
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from buildbible.onboarding import jobs
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.changes import pending, read_events
from buildbible.extensions.workbench import texture
from buildbible.extensions.texture_workbench import model_backends
# Reuse the existing protocol fixture, not a second imitation of the adapter.
from test_texture_model_backends import server as model_server, config, inputs as image_inputs, png, pixels


@pytest.fixture(autouse=True)
def registration():
    saved = dict(jobs.OPERATIONS)
    texture.configure(None)
    yield
    jobs.OPERATIONS.clear()
    jobs.OPERATIONS.update(saved)


@pytest.fixture
def project(tmp_path):
    product, companion, state = tmp_path / 'product', tmp_path / 'companion', tmp_path / 'state'
    product.mkdir()
    (product / 'TASKS.md').write_text('- [ ] **T1 Поправить текстуру.**\n', encoding='utf-8')
    source, mask = image_inputs()
    (product / 'source.png').write_bytes(source)
    adopt_project(product, companion, project_id='pilot', db_path=state / 'bb.db')
    asset = jobs.import_asset(companion, 'owner', 'skin', 'product', 'source.png', task='T1')
    selection = jobs.add_asset_bytes(companion, 'owner', 'mask', 'mask.png', mask)
    return product, companion, state, asset, {'image': f"skin@{asset['sha']}", 'mask': f"mask@{selection['sha']}"}


def registry(project, server, kind='images_edit', **changes):
    _, companion, state, _, _ = project
    binding = config(server, kind)
    entry = {'binding': binding, 'allow_model_request': True, 'allow_remote': False,
             'projects': {'pilot': {'companion': str(companion.resolve()), 'allow_remote': False}},
             'timeout': 5, 'poll_interval': 0.01, **changes}
    doc = {'schema': 'buildbible.texture_backends/1', 'backends': {binding['id']: entry}}
    file = state / 'workbench' / 'backends.json'
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(doc), encoding='utf-8')
    return file, doc


def output(companion, job, name):
    return (companion / 'jobs' / job['id'] / job['outputs'][name]['file']).read_bytes()


def model_job(project, key='model-one', **params):
    _, companion, _, _, refs = project
    return jobs.start_job(companion, 'agent:tester', 'texture-model-edit', refs,
                          {'backend_id': 'test-backend', 'prompt': 'Only the selected part', **params}, key=key, task='T1')


@pytest.mark.parametrize('operation,params', [
    ('texture-fill', {'color': '#F06450'}),
    ('texture-blur', {'radius': 2}),
    ('texture-patch', {'opacity': 192}),
])
def test_local_operations_preview_apply_undo_without_product_changes(project, operation, params):
    product, companion, _, before, refs = project
    original = (product / 'source.png').read_bytes()
    if operation == 'texture-patch':
        patch = jobs.add_asset_bytes(companion, 'owner', 'patch', 'patch.png',
                                     png(Image.new('RGB', (3, 3), (240, 100, 80))))
        refs = {**refs, 'patch': f"patch@{patch['sha']}"}
    job = jobs.start_job(companion, 'owner', operation, refs, params, key='once', task='T1')
    assert job['status'] == 'preview', job
    assert set(job['outputs']) == {'image', 'receipt'}
    receipt = json.loads(output(companion, job, 'receipt'))
    assert receipt['outside_mask_changed_pixels'] == 0
    assert receipt['alpha_preserved'] is True and receipt['owner_approved'] is False
    old, new = pixels(original), pixels(output(companion, job, 'image'))
    for xy in ((x, y) for x in range(3) for y in range(3)):
        assert old.getpixel(xy)[3] == new.getpixel(xy)[3]
        if xy != (1, 1):
            assert old.getpixel(xy) == new.getpixel(xy)
    assert jobs.asset_state(companion, 'skin')['sha'] == before['sha']
    assert jobs.start_job(companion, 'owner', operation, refs, params, key='once', task='T1')['id'] == job['id']
    applied = jobs.apply(companion, 'owner', job['id'], 'image', 'skin', expected=before['sha'], generation=before['generation'])
    assert (companion / applied['file']).read_bytes() == output(companion, job, 'image')
    undone = jobs.undo(companion, 'owner', 'skin', expected=applied['sha'], generation=applied['generation'])
    assert undone['sha'] == before['sha']
    assert (product / 'source.png').read_bytes() == original
    assert any(e['kind'] == 'job_preview' for e in pending(companion, 'next-agent'))


def test_noop_is_preview_and_aba_generation_still_protects_owner(project):
    _, companion, _, before, refs = project
    job = jobs.start_job(companion, 'owner', 'texture-fill', refs, {'color': '#F06450', 'opacity': 0})
    assert job['status'] == 'preview' and json.loads(output(companion, job, 'receipt'))['no_op'] is True
    assert hashlib.sha256(output(companion, job, 'image')).hexdigest() == before['sha']
    applied = jobs.apply(companion, 'owner', job['id'], 'image', 'skin', before['sha'], generation=before['generation'])
    undone = jobs.undo(companion, 'owner', 'skin', applied['sha'], generation=applied['generation'])
    assert undone['sha'] == before['sha']
    with pytest.raises(jobs.Conflict):
        jobs.apply(companion, 'agent:old', job['id'], 'image', 'skin', before['sha'], generation=before['generation'])


@pytest.mark.parametrize('params', [
    {'color': '#000000\n'}, {'color': 'red'}, {'color': '#000000', 'opacity': True},
    {'color': '#000000', 'opacity': '255'}, {'color': '#000000', 'opacity': 256},
    {'color': '#000000', 'url': 'https://example.invalid'}, {'color': '#000000', 'command': 'anything'},
])
def test_parameters_rejected_before_job(project, params):
    _, companion, _, _, refs = project
    count = len(read_events(companion))
    with pytest.raises(ValueError):
        jobs.start_job(companion, 'owner', 'texture-fill', refs, params)
    assert len(read_events(companion)) == count


def test_format_errors_and_stale_input_are_failed_jobs(project):
    _, companion, _, _, refs = project
    bad = jobs.add_asset_bytes(companion, 'owner', 'badmask', 'mask.png', b'NOT PNG')
    job = jobs.start_job(companion, 'owner', 'texture-fill', {**refs, 'mask': f"badmask@{bad['sha']}"}, {'color': '#FF0000'})
    assert job['status'] == 'failed' and job['error']
    original = companion / jobs.asset_state(companion, 'mask')['file']
    original.write_bytes(png(Image.new('L', (3, 3), 255)))
    corrupted = jobs.start_job(companion, 'owner', 'texture-fill', refs, {'color': '#FF0000'})
    assert corrupted['status'] == 'failed' and 'changed after its revision was pinned' in corrupted['error']


def test_missing_owner_file_never_activates_model_from_project(project, model_server):
    _, companion, state, _, _ = project
    file, _ = registry(project, model_server)
    fake = companion / 'workbench' / 'backends.json'
    fake.parent.mkdir()
    fake.write_bytes(file.read_bytes())
    file.unlink()
    texture.configure(state)
    assert 'texture-model-edit' not in jobs.OPERATIONS
    assert {'texture-fill', 'texture-blur', 'texture-patch'} <= set(jobs.load_operations())
    assert model_server['requests'] == []


@pytest.mark.parametrize('kind', ['comfyui', 'images_edit'])
def test_model_protocol_flows_through_shared_job_and_apply(project, model_server, kind):
    product, companion, state, before, _ = project
    registry(project, model_server, kind)
    texture.configure(state)
    descriptor = next(row for row in jobs.describe_operations() if row['id'] == 'texture-model-edit')
    assert set(descriptor['params']['properties']) == {'backend_id', 'prompt', 'opacity'}
    job = model_job(project)
    assert job['status'] == 'preview', job
    receipt = json.loads(output(companion, job, 'receipt'))
    assert receipt['model_edit']['kind'] == kind and receipt['outside_mask_changed_pixels'] == 0
    ticket_path = companion / 'jobs' / job['id'] / 'model-ticket.json'
    saved = json.loads(ticket_path.read_text(encoding='utf-8'))
    assert saved['ticket']['request_id'] == receipt['model_edit']['ticket']['request_id']
    assert saved['phase'] == ('submitted' if kind == 'comfyui' else 'prepared')
    calls = len(model_server['requests'])
    assert model_job(project)['id'] == job['id'] and len(model_server['requests']) == calls
    applied = jobs.apply(companion, 'owner', job['id'], 'image', 'skin', before['sha'], generation=before['generation'])
    assert applied['sha'] != before['sha']
    assert hashlib.sha256((product / 'source.png').read_bytes()).hexdigest() == before['sha']


@pytest.mark.parametrize('mode', ['timeout', 'disconnect', 'http500'])
def test_unknown_submission_retains_ticket_and_does_not_resubmit(project, model_server, mode):
    _, companion, state, before, _ = project
    # each question to the model's program waits as long: too short, a busy computer is refused before the request is handed over at all
    registry(project, model_server, 'images_edit' if mode == 'http500' else 'comfyui', timeout=2 if mode == 'timeout' else 5)
    model_server['pending'] = mode == 'timeout'
    model_server['mode'] = mode
    texture.configure(state)
    job = model_job(project)
    assert job['status'] == 'uncertain' and job['ticket']['request_id']
    if mode == 'timeout':
        assert job['ticket']['remote_id'] == 'job-fixture'
    calls = len(model_server['requests'])
    assert model_job(project)['id'] == job['id'] and len(model_server['requests']) == calls
    with pytest.raises(ValueError):
        jobs.apply(companion, 'owner', job['id'], 'image', 'skin', before['sha'])
    assert not any(row[1] == '/interrupt' for row in model_server['requests'])


@pytest.mark.parametrize('change', ['disabled', 'project_id', 'companion', 'removed'])
def test_owner_grant_rechecked_at_execution(project, model_server, change):
    _, companion, state, _, _ = project
    file, doc = registry(project, model_server)
    texture.configure(state)
    entry = doc['backends']['test-backend']
    if change == 'disabled':
        entry['allow_model_request'] = False
    elif change == 'project_id':
        entry['projects'] = {'other': entry['projects']['pilot']}
    elif change == 'companion':
        entry['projects']['pilot']['companion'] = str(companion.parent / 'other')
    if change == 'removed':
        file.unlink()
    else:
        file.write_text(json.dumps(doc), encoding='utf-8')
    job = model_job(project)
    assert job['status'] == 'failed' and model_server['requests'] == []


def test_remote_and_private_data_require_exact_project_permission(project, model_server, monkeypatch):
    _, companion, state, _, _ = project
    file, doc = registry(project, model_server)
    entry = doc['backends']['test-backend']
    entry['binding']['base_url'] = 'https://example.invalid/v1'
    entry['allow_remote'] = True
    file.write_text(json.dumps(doc), encoding='utf-8')
    texture.configure(state)
    called = []
    def forbidden(*args, **kwargs):
        called.append(True)
        raise AssertionError('Must refuse before transport')
    monkeypatch.setattr(model_backends, 'render_model_preview', forbidden)
    job = model_job(project)
    assert job['status'] == 'failed' and 'remote' in job['error'].lower() and called == []


@pytest.mark.parametrize('field,value', [('base_url', 'https://example.invalid'), ('allow_remote', True),
    ('api_key_env', 'SECRET'), ('workflow', {}), ('resume_ticket', {}), ('timeout', 0.01)])
def test_model_request_cannot_override_backend_policy(project, model_server, field, value):
    _, _, state, _, _ = project
    registry(project, model_server)
    texture.configure(state)
    with pytest.raises(ValueError):
        model_job(project, **{field: value})
    assert model_server['requests'] == []


def test_corrupt_owner_config_does_not_keep_cached_model_permission(project, model_server):
    _, _, state, _, _ = project
    file, _ = registry(project, model_server)
    texture.configure(state)
    file.write_text('{"SECRET":"do-not-log","backends":', encoding='utf-8')
    with pytest.raises(ValueError) as exc:
        texture.configure(state)
    assert 'do-not-log' not in str(exc.value)
    assert 'texture-model-edit' not in jobs.OPERATIONS and 'texture-fill' in jobs.OPERATIONS
    assert model_server['requests'] == []


def test_input_named_receipt_json_cannot_overwrite_image_output(project):
    _, companion, _, _, refs = project
    other = jobs.add_asset_bytes(companion, 'owner', 'other-image', 'receipt.json', image_inputs()[0])
    job = jobs.start_job(companion, 'owner', 'texture-fill', {**refs, 'image': f"other-image@{other['sha']}"}, {'color': '#FF0000'})
    assert job['status'] == 'preview'
    assert job['outputs']['image']['file'] != job['outputs']['receipt']['file']
    assert pixels(output(companion, job, 'image')).size == (3, 3)
