"""Existing Motion Studio gate: opt-in, concurrent drafts, verdict and explicit retake."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from PIL import Image
from playwright.sync_api import expect, sync_playwright
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from buildbible.onboarding import jobs
from buildbible.server.app import create_app


class FixtureParams(BaseModel):
    pass


def wait_state(action, predicate, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        state = action()
        if predicate(state):
            return state
        time.sleep(0.15)
    raise AssertionError(state)


def make_video(root):
    for i, rgb in enumerate(((250, 25, 25), (25, 250, 25), (25, 25, 250))):
        Image.new('RGB', (160, 96), rgb).save(root / f'frame-{i}.png')
    result = root / 'fixture-video.mp4'
    ffmpeg = shutil.which('ffmpeg')
    assert ffmpeg and shutil.which('ffprobe'), 'ffmpeg and ffprobe must already be installed'
    subprocess.run([ffmpeg, '-hide_banner', '-v', 'error', '-framerate', '4',
                    '-i', str(root / 'frame-%d.png'), '-c:v', 'libx264', '-bf', '0',
                    '-pix_fmt', 'yuv420p', '-video_track_timescale', '24000', str(result)],
                   check=True, timeout=15, capture_output=True)
    return result


def open_waiting(page, url):
    """A run that waits for the owner is judged in the window over the bench."""
    page.goto(url)
    page.get_by_role('button', name='Запуски, которые ждут решения').click(timeout=20000)
    return page.locator('.bn-run')


def browser_run(base, app, temp, fixture):
    origin = urlsplit(base)
    with sync_playwright() as pw:
        launch = dict(headless=True, args=['--disable-background-networking'])
        if os.environ.get('BUILDBIBLE_CHROMIUM'):
            launch['executable_path'] = os.environ['BUILDBIBLE_CHROMIUM']
        browser = pw.chromium.launch(**launch)
        c = browser.new_context(service_workers='block', viewport={'width': 1440, 'height': 920})
        c.route('**/*', lambda route: route.continue_()
                if urlsplit(route.request.url).netloc == origin.netloc else route.abort())
        page = c.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(base + '/auth/bootstrap?code=' + app.state.session_mgr.issue_bootstrap_code())

        def post(url, data):
            r = c.request.post(url, headers={'Origin':base}, data=data)
            assert r.ok, (r.status,r.text())
            return r.json()

        product, comp = temp / 'game', temp / 'game-comp'
        product.mkdir()
        (product / 'TASKS.md').write_bytes(b'- [ ] **T1 Fixture.**\n')
        pid = post(base + '/api/connected', {'product':str(product),'companion':str(comp)})['project_id']
        api = f'{base}/api/connected/{pid}'
        source = jobs.add_asset_file(comp,'owner','review-video',fixture.name,fixture)
        initial = post(api + '/gated-runs',{
            'operation':'fixture-review-video','inputs':{'video':'review-video@' + source['sha']},'params':{},
        })
        run = initial['id']
        read_state = lambda:c.request.get(api + '/pipeline-runs/' + run).json()
        first = lambda:read_state()['steps'][0]['takes'][0]
        open_take = wait_state(first,lambda t:t['status']=='review')
        sha = open_take['outputs']['video']['sha']
        pin = {'job':open_take['job'],'output':'video','sha':sha}
        pack = {'schema':'motion-studio-pack/v1','selectedSlotId':'source','slots':[
            {'id':'source','title':'Source','provider':'pipeline:text-video-motion','prompt':'Review fixture clip','pipelineRun':run},
        ]}
        jobs.add_asset_bytes(comp,'owner','motion-studio-pack','motion-studio-pack.json',json.dumps(pack).encode())
        url = f'{base}/api/workbench/ui/motion-studio/index.html?project={pid}'
        step = open_waiting(page, url)
        gate = step.locator('.pg-take').first
        expect(gate.locator('.pg-actions button.primary')).to_be_visible(timeout=20000)  # legacy path still exists
        expect(gate.locator('.pg-round-editor')).to_have_count(0)
        gate.get_by_role('button',name='Открыть раунд замечаний').click()
        gate.get_by_label('Результат для раунда').select_option('video')
        draft = gate.get_by_label('Замечание к этому дублю')
        draft.fill('Initial draft')
        with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/review')) as first_write:
            gate.get_by_role('button',name='Сохранить черновик').click()
        assert first_write.value.status == 200
        assert first_write.value.request.post_data_json == {
            'action':'draft','expected_revision':0,'target':pin,'text':'Initial draft',
        }
        expect(gate.get_by_role('status').last).to_contain_text('Черновик сохранён')
        saved = first()
        assert saved['status']=='review' and saved['review']['revision']==1 and not saved['review']['rounds']
        no_new_jobs = [j['id'] for j in c.request.get(api + '/jobs').json()['jobs']]

        stale = c.new_page()
        stale.on('pageerror',lambda error:errors.append(str(error)))
        stale_step = open_waiting(stale, url)
        stale_gate = stale_step.locator('.pg-take').first
        stale_draft = stale_gate.get_by_label('Замечание к этому дублю')
        expect(stale_draft).to_have_value('Initial draft')
        stale_draft.fill('My local comment')
        draft.fill('Changed in first window')
        gate.get_by_role('button',name='Сохранить черновик').click()
        wait_state(first,lambda t:t['review']['revision']==2)
        with stale.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/review')) as rejected_stale:
            stale_gate.get_by_role('button',name='Сохранить черновик').click()
        assert rejected_stale.value.status == 409
        expect(stale_gate.get_by_text('Новая версия с сервера')).to_be_visible()
        expect(stale_draft).to_have_value('My local comment')
        stale_gate.get_by_role('button',name='Оставить мой текст для проверки').click()
        stale_gate.get_by_role('button',name='Отправить замечание без запуска').click()
        wait_state(first,lambda t:len(t['review']['rounds'])==1)
        assert [j['id'] for j in c.request.get(api + '/jobs').json()['jobs']]==no_new_jobs
        expect(stale_gate.locator('.pg-round-history')).to_contain_text('My local comment')

        stale_draft.fill('Unwanted draft')
        stale_gate.get_by_role('button',name='Сохранить черновик').click()
        wait_state(first,lambda t:t['review']['draft'] is not None)
        stale_gate.get_by_role('button',name='Отменить черновик').click()
        wait_state(first,lambda t:t['review']['draft'] is None)
        stale_draft.fill('Second round')
        stale_gate.get_by_role('button',name='Отправить замечание без запуска').click()
        wait_state(first,lambda t:len(t['review']['rounds'])==2)
        expect(stale_gate.get_by_role('button',name='Отклонить',exact=True)).to_be_enabled()
        stale_gate.get_by_role('button',name='Отклонить',exact=True).click()
        rejected_take = wait_state(first,lambda t:t['status']=='rejected')
        assert rejected_take['review']['verdict_round']==2
        assert [j['id'] for j in c.request.get(api + '/jobs').json()['jobs']]==no_new_jobs
        expect(stale_gate.locator('.pg-round-history')).to_contain_text('решение по этому раунду')
        stale_step.get_by_role('button',name='Подготовить новый дубль').click()
        with stale.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/again')) as retake:
            stale_step.get_by_role('button',name='Запустить новый дубль').click()
        assert retake.value.status == 202, retake.value.text()
        assert retake.value.request.post_data_json == {
            'source_take':1,'review_revision':rejected_take['review']['revision'],'review_target':pin,'edits':{},
        }
        next_take = wait_state(lambda:read_state()['steps'][0]['takes'][-1],
                               lambda t:t['n']==2 and t['status']=='review')
        assert next_take['review_required'] and next_take['attempt_of']['n']==1 and next_take['job']!=pin['job']
        required = stale_step.locator('.pg-take').nth(1)
        expect(required.locator('.pg-round-editor')).to_be_visible(timeout=20000)
        expect(required.get_by_role('button',name='Принять',exact=True)).to_be_disabled()
        required.get_by_label('Результат для раунда').select_option('video')
        required.get_by_role('button',name='Отправить раунд без замечаний').click()
        expect(required.get_by_role('button',name='Принять',exact=True)).to_be_enabled()
        required.get_by_role('button',name='Принять',exact=True).click()
        approved = wait_state(lambda:read_state()['steps'][0]['takes'][-1],lambda t:t['status']=='approved')
        assert approved['review']['target']['job']==next_take['job'] and approved['review']['verdict_round']==1
        expect(required.get_by_role('button',name='Сравнить с дублем 1',exact=False)).to_be_visible()
        assert not errors, errors
        print('Motion browser review-round smoke: opted in on exact media, 409 kept local text, '
              'submit/discard/reject no generation, explicit retake with lineage, next verdict gated, old comparison')
        browser.close()


def main():
    with tempfile.TemporaryDirectory(prefix='bb-motion-review-round-') as name:
        temp = Path(name)
        os.environ['BUILDBIBLE_STATE_DIR'] = str(temp / 'state')
        os.environ['BUILDBIBLE_AGENT_HOME'] = str(temp / 'agent-home')
        os.environ['CODEX_HOME'] = str(temp / 'agent-home' / '.codex')
        no_clients = temp / 'no-clients'
        no_clients.mkdir()
        os.environ['BUILDBIBLE_CLIENT_BIN_DIR'] = str(no_clients)
        fixture = make_video(temp)

        def copy_source(inputs, _, out):
            vid, pic = out / 'source.mp4', out / 'contact.png'
            shutil.copyfile(inputs['video'],vid)
            shutil.copyfile(temp / 'frame-0.png',pic)
            return {'video':vid,'contact':pic}

        jobs.register(jobs.Operation('fixture-review-video','Fixture review video',['video'],FixtureParams,
                                     copy_source,['video','contact'],derives=True))
        app = create_app(temp / 'state' / 'bb.db')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='warning'))
        thread = threading.Thread(target=server.run,daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.1)
            assert server.started
            browser_run(f'http://127.0.0.1:{port}',app,temp,fixture)
        finally:
            server.should_exit = True
            thread.join(10)


if __name__ == '__main__':
    main()
