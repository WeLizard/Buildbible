"""U1.4: the common viewer in real Chromium, on a throwaway project, with no AI keys or external requests.

A synthetic project holds two small GLB models, two textures and two sounds. The check opens the
viewer from the project page, compares the window's numbers with the server inspection, compares
two models with one camera, tiles a texture 3x3, compares two sounds, opens a file from the
«Документы» tab and a job result and a snapshot from the project feed. Screenshots at 1280x860 and
1600x1000 go to ``BB_E2E_OUT`` (default ``artifacts/viewer``); the product must stay unchanged.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
from buildbible.onboarding import changes as ch  # noqa: E402
from buildbible.onboarding import snapshots as snaps  # noqa: E402
from buildbible.server.app import create_app  # noqa: E402
from studio_nav import open_places, open_project, open_tab  # noqa: E402
from synthetic_media import brick_png, build_glb, wav_bytes  # noqa: E402

SIZES = ((1280, 860), (1600, 1000))
BG = (15, 30, 43)  # --ink-bg, the clear colour of the 3D view


def tree(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


def make_product(product: Path):
    art = product / 'art'
    art.mkdir(parents=True)
    (product / 'TASKS.md').write_text('- [ ] **T1 Проверить модель колонны.**\n', encoding='utf-8')
    (product / 'AGENTS.md').write_text('Queue: `TASKS.md`.\n', encoding='utf-8')
    before, _ = build_glb(texture=brick_png(64))
    after, _ = build_glb(rings=9, sides=12, height=2.6, radius=0.26, root_translation=(0.0, 0.0, 0.0),
                         clips=(('Наклон', 1.25), ('Вдох', 0.75)), texture=brick_png(64, tint=(96, 120, 150)))
    (art / 'column.glb').write_bytes(before)
    (art / 'column_v2.glb').write_bytes(after)
    (art / 'brick.png').write_bytes(brick_png(64))
    (art / 'brick_v2.png').write_bytes(brick_png(64, tint=(84, 128, 92)))
    (art / 'tone.wav').write_bytes(wav_bytes(seconds=1.2, freq=330))
    (art / 'tone_v2.wav').write_bytes(wav_bytes(seconds=1.6, freq=220))
    (art / 'notes.txt').write_text('Колонна: 2 м, три кости, два клипа.\n', encoding='utf-8')


def painted(page, selector='.vw-stage canvas'):
    """Share of pixels in the left and right halves of the 3D canvas that differ from the background."""
    return page.evaluate("""([sel, bg]) => {
      const src = document.querySelector(sel);
      const c = document.createElement('canvas');
      c.width = src.width; c.height = src.height;
      const g = c.getContext('2d');
      g.drawImage(src, 0, 0);
      const d = g.getImageData(0, 0, c.width, c.height).data;
      let left = 0, right = 0;
      for (let y = 0; y < c.height; y += 4) for (let x = 0; x < c.width; x += 4) {
        const i = (y * c.width + x) * 4;
        if (Math.abs(d[i] - bg[0]) + Math.abs(d[i + 1] - bg[1]) + Math.abs(d[i + 2] - bg[2]) > 60) { if (x < c.width / 2) left++; else right++; }
      }
      const half = (c.width / 8) * (c.height / 4);
      return [left / half, right / half];
    }""", [selector, list(BG)])


def fact(page, label):
    return page.locator('.vw-dl dt', has_text=label).first.locator('xpath=following-sibling::dd[1]').inner_text().strip()


def main() -> int:
    for key in list(os.environ):
        if key.endswith('API_KEY'):
            os.environ.pop(key)
    out = Path(os.environ.get('BB_E2E_OUT', str(ROOT / 'artifacts' / 'viewer')))
    out.mkdir(parents=True, exist_ok=True)
    checks, details = {}, {}
    errors, console_errors, external = [], [], []
    real_connect = socket.socket.connect

    def local_only(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ('127.0.0.1', '::1'):
            external.append('server:' + str(address))
            raise OSError('External network disabled for this check')
        return real_connect(sock, address)

    with tempfile.TemporaryDirectory(prefix='bb-viewer-e2e-') as temp:
        temp = Path(temp)
        os.environ['BUILDBIBLE_AGENT_HOME'] = str(temp / 'agent-home')
        (temp / 'no-clients').mkdir()
        os.environ['BUILDBIBLE_CLIENT_BIN_DIR'] = str(temp / 'no-clients')
        os.environ['CODEX_HOME'] = str(temp / 'agent-home' / '.codex')
        product = temp / 'product'
        make_product(product)
        before = tree(product)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        socket.socket.connect = local_only
        server = thread = None
        try:
            app = create_app(temp / 'bb.db')
            server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.1)
            if not server.started:
                raise RuntimeError('Test server did not start')
            with sync_playwright() as playwright:
                launch = {'args': ['--disable-background-networking', '--enable-unsafe-swiftshader', '--use-angle=swiftshader']}
                if os.environ.get('BUILDBIBLE_CHROMIUM'):
                    launch['executable_path'] = os.environ['BUILDBIBLE_CHROMIUM']
                browser = playwright.chromium.launch(**launch)
                for n, (width, height) in enumerate(SIZES):
                    context = browser.new_context(service_workers='block', viewport={'width': width, 'height': height})

                    def network(route):
                        url = urlsplit(route.request.url)
                        if url.hostname == '127.0.0.1' and url.port == port:
                            route.continue_()
                        else:
                            external.append('browser:' + (url.hostname or 'unknown'))
                            route.abort()

                    context.route('**/*', network)
                    page = context.new_page()
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
                    page.goto(base + '/auth/bootstrap?code=' + app.state.session_mgr.issue_bootstrap_code())
                    if n == 0:
                        open_places(page)
                        # «Добавить проекты»: the project folder becomes a place, then it is ticked and connected.
                        page.get_by_label('Путь к месту с проектами', exact=True).fill(str(product))
                        page.get_by_role('button', name='Добавить', exact=True).click()
                        page.locator('#cx-depot .cx-depot-row').filter(has=page.get_by_text(product.name, exact=True)).get_by_role('checkbox').check()
                        page.locator('#cx-depot .cx-depot-go').click()
                        expect(page.locator('#nav-projects .nav-project')).to_have_count(1)
                        companion = Path(context.request.get(base + '/api/connected').json()[0]['companion'])
                    else:
                        open_project(page, 'product')
                    expect(page.locator('.tb-title')).to_be_visible()
                    tag = f'{width}x{height}'

                    # 1. One model: the window's numbers are the server's inspection.
                    page.get_by_role('button', name='Файлы', exact=True).click()
                    viewer = page.locator('.vw')
                    expect(viewer).to_be_visible()
                    viewer.locator('.vw-open', has_text='art').click()
                    viewer.locator('.vw-open', has_text='column.glb').first.click()
                    expect(viewer.locator('.vw-dl')).to_contain_text('Треугольники')
                    viewer.get_by_role('button', name='Вращение').click()
                    page.wait_for_timeout(1500)
                    server_numbers = page.evaluate("fetch('/api/connected/product/inspect?root=product&path=art/column.glb').then(r => r.json())")
                    m = server_numbers['model']
                    shown = {k: fact(page, k) for k in ('Треугольники', 'Вершины')}
                    checks.setdefault('window_numbers_are_server_numbers', True)
                    checks['window_numbers_are_server_numbers'] &= (shown['Треугольники'] == str(m['triangles'])
                                                                    and shown['Вершины'] == str(m['vertices'])
                                                                    and fact(page, 'Кости').startswith(str(m['bones'])))
                    clips = viewer.locator('.vw-dl dd').filter(has_text='Наклон').inner_text()
                    checks['clip_durations_shown'] = checks.get('clip_durations_shown', True) and '1,50 с' in clips and '0,75 с' in clips
                    left, _ = painted(page)
                    checks['model_rendered'] = checks.get('model_rendered', True) and left > 0.01
                    details[f'{tag}_model_painted'] = round(left, 4)
                    page.screenshot(path=str(out / f'{tag}-1-model.png'))

                    # 2. Before/after with one camera: both halves drawn, the camera turned once for both.
                    row = viewer.locator('.vw-row', has_text='column_v2.glb')
                    row.hover()
                    row.locator('.vw-cmp').click()
                    expect(viewer.locator('.vw-table')).to_be_visible()
                    expect(viewer.locator('.vw-table tr.differs', has_text='Треугольники')).to_be_visible()
                    page.wait_for_timeout(1200)
                    canvas = viewer.locator('.vw-stage canvas')
                    box = canvas.bounding_box()
                    page.mouse.move(box['x'] + box['width'] * 0.3, box['y'] + box['height'] * 0.55)
                    page.mouse.down()
                    page.mouse.move(box['x'] + box['width'] * 0.18, box['y'] + box['height'] * 0.5, steps=8)
                    page.mouse.up()
                    page.wait_for_timeout(900)
                    left, right = painted(page)
                    checks['compare_draws_both_models'] = checks.get('compare_draws_both_models', True) and left > 0.01 and right > 0.01
                    details[f'{tag}_compare_painted'] = [round(left, 4), round(right, 4)]
                    page.screenshot(path=str(out / f'{tag}-2-compare-3d.png'))

                    # 3. A texture tiled 3x3, then two textures under a wipe.
                    viewer.locator('.vw-open', has_text='brick.png').first.click()
                    expect(viewer.locator('.vw-dl')).to_contain_text('64 × 64')
                    viewer.get_by_role('button', name='Плитка 3×3').click()
                    page.wait_for_timeout(400)
                    page.screenshot(path=str(out / f'{tag}-3-texture-tile.png'))
                    row = viewer.locator('.vw-row', has_text='brick_v2.png')
                    row.hover()
                    row.locator('.vw-cmp').click()
                    expect(viewer.locator('.vw-table')).to_be_visible()
                    viewer.get_by_role('button', name='Шторка').click()
                    page.wait_for_timeout(400)
                    page.screenshot(path=str(out / f'{tag}-4-texture-wipe.png'))
                    viewer.get_by_role('button', name='Плитка 3×3').click()  # back to one tile for the next pass

                    # 4. Two sounds: waveforms, the server's length, listening switches keep the place.
                    viewer.locator('.vw-open', has_text='tone.wav').first.click()
                    expect(viewer.locator('.vw-dl')).to_contain_text('1,20 с')
                    row = viewer.locator('.vw-row', has_text='tone_v2.wav')
                    row.hover()
                    row.locator('.vw-cmp').click()
                    expect(viewer.locator('.vw-table')).to_contain_text('1,60 с')
                    page.wait_for_timeout(800)
                    wave = viewer.locator('.vw-wave').first
                    wb = wave.bounding_box()
                    page.mouse.click(wb['x'] + wb['width'] * 0.4, wb['y'] + wb['height'] / 2)
                    page.wait_for_timeout(300)
                    checks['audio_waveforms'] = checks.get('audio_waveforms', True) and viewer.locator('.vw-wave').count() == 2
                    page.screenshot(path=str(out / f'{tag}-5-audio.png'))
                    page.keyboard.press('Escape')
                    expect(viewer).to_be_hidden()

                    if n == 0:
                        # 5. From the «Документы» tab: a project file opens in the same window.
                        open_tab(page, 'docs')
                        book = page.locator('.pj-panel[data-panel="docs"]')
                        book.get_by_role('button', name=re.compile('TASKS')).first.click()
                        expect(book.locator('.bk-main')).to_contain_text('Проверить модель колонны')
                        checks['opens_from_documents_tab'] = True

                        # 6. From the project feed: a job result and a snapshot (before/after markup).
                        job = 'j-' + '0' * 24
                        out_dir = companion / 'jobs' / job / 'out'
                        out_dir.mkdir(parents=True)
                        (out_dir / 'brick_fixed.png').write_bytes(brick_png(64, tint=(150, 70, 60)))
                        ch._record(companion, 'owner', 'job_preview', None, 'Правка текстуры: image', ref=job,
                                   outputs={'image': {'file': 'out/brick_fixed.png', 'sha': 'x', 'size': 1}})
                        snaps.add_snapshot(companion, note='шов на кирпиче', original=brick_png(32),
                                           preview=brick_png(32, tint=(200, 40, 40)))
                        page.reload()
                        open_project(page, 'product', 'now')
                        page.locator('.nw-made').get_by_role('button', name=re.compile('Правка текстуры')).click()
                        expect(viewer.locator('.vw-dl')).to_contain_text('64 × 64')
                        expect(viewer.locator('.vw-sub')).to_contain_text('спутник/jobs/')
                        page.keyboard.press('Escape')
                        open_tab(page, 'timeline')
                        page.get_by_role('button', name='Все записи').click()
                        page.get_by_role('button', name='Открыть изображение Снимок экрана').first.click()
                        expect(viewer.locator('.vw-table')).to_be_visible()
                        checks['opens_job_result_and_snapshot_from_feed'] = True
                        page.screenshot(path=str(out / f'{tag}-6-snapshot.png'))
                        page.keyboard.press('Escape')
                    context.close()
                browser.close()
            checks['project_files_unchanged'] = tree(product) == before
            checks['no_browser_errors'] = not errors
            checks['no_console_errors'] = not console_errors
            checks['no_external_requests'] = not external
        except Exception as exc:
            checks['workflow_completed'] = False
            details['error'] = f'{type(exc).__name__}: {exc}'
        finally:
            if server:
                server.should_exit = True
            if thread:
                thread.join(timeout=10)
            socket.socket.connect = real_connect
    details.update(browser_errors=errors, console_errors=console_errors[:20], external_requests=external)
    report = {'checks': checks, 'details': details}
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if checks and all(checks.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
