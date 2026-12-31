"""Exercise the local font editor in Chromium over the real Studio static routes.

    python -m pytest tools/e2e/font_objects_check.py -q -p no:cacheprovider
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

from buildbible.onboarding.services import add_from_catalog
from buildbible.server.app import create_app

ROOT = '/static/tools/font-viewer/'
ORIGIN = 'http://127.0.0.1:8790'
SVG = {'s': 'http://www.w3.org/2000/svg'}


def glyph_sheet() -> bytes:
    image = Image.new('RGB', (250, 140), 'white')
    draw = ImageDraw.Draw(image)
    draw.ellipse((18, 30, 82, 100), fill='black')
    draw.ellipse((35, 48, 65, 82), fill='white')
    draw.rectangle((106, 29, 117, 40), fill='black')
    draw.rectangle((108, 48, 115, 98), fill='black')
    draw.rectangle((150, 43, 216, 99), fill='black')
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def _upload(page, file):
    page.locator('#fo-add').click()
    page.locator('#fo-files').set_input_files(file)
    page.locator('#fo-import-submit').click()
    expect(page.locator('#fo-import')).to_be_hidden()
    expect(page.locator('#fo-canvas')).to_be_visible()


def _object(page, ident):
    return page.locator(f'[data-object-id="{ident}"]')


def _status(page, text):
    expect(page.locator('#fo-status')).to_contain_text(text)


def _click_point(page, x, y):
    box = page.locator('#fo-canvas').bounding_box()
    return box['x'] + x / 250 * box['width'], box['y'] + y / 140 * box['height']


def test_font_objects_offline_and_exports(tmp_path):
    add_from_catalog(tmp_path, 'font-viewer', 'font-viewer')
    app = create_app(tmp_path / 'buildbible.db')
    with TestClient(app, base_url=ORIGIN) as studio, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get('BUILDBIBLE_BROWSER_CHANNEL') or None)
        context = browser.new_context(accept_downloads=True, viewport={'width': 1380, 'height': 850})
        page = context.new_page()
        writes, outside, errors = [], [], []

        def intercept(route):
            target = urlsplit(route.request.url)
            if f'{target.scheme}://{target.netloc}' != ORIGIN:
                outside.append(target.hostname)
                route.abort()
                return
            if route.request.method != 'GET':
                writes.append(f'{route.request.method} {target.path}')
            response = studio.get(route.request.url, follow_redirects=False)
            headers = dict(response.headers)
            headers.pop('content-encoding', None)
            headers.pop('content-length', None)
            route.fulfill(status=response.status_code, headers=headers, body=response.content)

        context.route('**/*', intercept)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(ORIGIN + ROOT + 'index.html')
        expect(page.get_by_role('tab', name='Просмотр шрифтов')).to_have_attribute('aria-selected', 'true')
        page.get_by_role('tab', name='Редактор объектов').click()
        _upload(page, {'name': 'Проверочный лист.png', 'mimeType': 'image/png', 'buffer': glyph_sheet()})
        expect(page.locator('#fo-count')).to_have_text('4')
        expect(page.locator('html')).to_have_attribute('data-unsaved', 'true')

        _object(page, 1).click()
        _object(page, 4).click(modifiers=['Shift'])
        page.get_by_role('button', name='Объединить', exact=True).click()
        expect(page.locator('#fo-count')).to_have_text('3')
        page.get_by_role('button', name='Разобрать', exact=True).click()
        expect(page.locator('#fo-count')).to_have_text('4')
        page.get_by_role('button', name='Отменить', exact=True).click()
        expect(page.locator('#fo-count')).to_have_text('3')
        page.get_by_role('button', name='Повторить', exact=True).click()
        expect(page.locator('#fo-count')).to_have_text('4')

        _object(page, 7).click()
        page.get_by_role('button', name='Исключить', exact=True).click()
        page.locator('#fo-filter').select_option('excluded')
        expect(_object(page, 7)).to_contain_text('Исключён')
        page.get_by_role('button', name='Вернуть', exact=True).click()
        expect(_object(page, 7)).to_have_count(0)
        page.locator('#fo-filter').select_option('all')

        _object(page, 3).click()
        page.get_by_role('button', name='Разрез линией', exact=True).click()
        page.mouse.move(*_click_point(page, 184, 37))
        page.mouse.down()
        page.mouse.move(*_click_point(page, 184, 105))
        page.mouse.up()
        expect(page.locator('#fo-count')).to_have_text('5')
        page.get_by_role('button', name='Разрез контуром', exact=True).click()
        for x, y in [(145, 40), (181, 40), (181, 65), (145, 65)]:
            page.mouse.click(*_click_point(page, x, y))
        page.get_by_role('button', name='Разрезать', exact=True).click()
        expect(page.locator('#fo-count')).to_have_text('6')

        page.locator('#fo-require').check()
        page.locator('#fo-export').click()
        _status(page, 'есть непринятые объекты')
        page.once('dialog', lambda dialog: dialog.accept())
        page.locator('#fo-review-sheet').click()
        with page.expect_download() as downloaded:
            page.locator('#fo-export').click()
        with zipfile.ZipFile(downloaded.value.path()) as archive:
            assert archive.testzip() is None
            assert len([n for n in archive.namelist() if n.startswith('objects/')]) == 6
            collection = ElementTree.fromstring(archive.read('collection.svg'))
            assert collection.attrib['viewBox'] == '0 0 250 140'
            assert len(collection.findall('.//s:image', SVG)) == 0
            assert collection.attrib['fill-rule'] == 'evenodd'
            ring = collection.find(".//s:g[@id='sheet-1-object-2']/s:path", SVG)
            assert ring is not None and ring.attrib['d'].count('Z') == 2

        with page.expect_download() as downloaded:
            page.locator('#fo-save').click()
        expect(page.locator('html')).to_have_attribute('data-unsaved', 'false')
        saved = Path(downloaded.value.path())
        assert len(json.loads(saved.read_bytes())['sheets'][0]['objects']) == 6
        page.set_viewport_size({'width': 390, 'height': 840})
        page.reload()
        page.locator('#fo-project-input').set_input_files(str(saved))
        expect(page.locator('#fo-count')).to_have_text('6')
        assert page.evaluate('document.documentElement.scrollWidth') == 390
        page.get_by_role('tab', name='Просмотр шрифтов').click()
        expect(page.locator('#panelViewer')).to_be_visible()
        expect(page.locator('#panelObjects')).to_be_hidden()

        page.set_viewport_size({'width': 1380, 'height': 850})
        # The way in is walked here: a redirect in the browser would go past ``intercept``, to whatever Studio really runs at this address.
        studio.get('/auth/bootstrap?code=' + app.state.session_mgr.issue_bootstrap_code())
        page.goto(ORIGIN + '/')
        ready = '#nav-daily [data-workbench=font-viewer]'
        page.locator(ready).click(timeout=8000)
        embedded = page.locator('iframe.tv-frame[src^="/api/workbench/ui/font-viewer/"]')
        expect(embedded).to_be_visible()
        frame = page.frame_locator('iframe.tv-frame[src^="/api/workbench/ui/font-viewer/"]')
        page.locator('.tv-mode[data-mode="objects"]').click()
        expect(frame.locator('#fo-add')).to_be_visible()
        expect(frame.locator('.tp-head')).to_be_hidden()

        real = os.environ.get('BUILDBIBLE_FONT_OBJECTS_REAL_SHEET')
        if real:
            image = Path(real)
            before = hashlib.sha256(image.read_bytes()).digest()
            evidence = Path(os.environ['BUILDBIBLE_FONT_OBJECTS_EVIDENCE'])
            evidence.mkdir(parents=True, exist_ok=True)
            _upload(frame, str(image))
            _status(frame, 'Добавлено листов: 1')
            expect(frame.locator('#fo-count')).not_to_be_empty()
            frame.locator('#fo-view').select_option('result')
            with page.expect_download() as downloaded:
                frame.locator('#fo-export').click()
            with zipfile.ZipFile(downloaded.value.path()) as archive:
                manifest = json.loads(archive.read('objects.json'))
                assert len(manifest['sheets']) == 1
                assert len(manifest['sheets'][0]['objects']) > 4
                assert archive.testzip() is None
            page.set_viewport_size({'width': 390, 'height': 840})
            frame.locator('#fo-fit').click()
            frame.locator('html').evaluate('el => { el.scrollTop = 0; }')
            assert frame.locator('html').evaluate('el => el.scrollWidth === el.clientWidth')
            page.screenshot(path=evidence / 'font-objects-real-390.png')
            page.set_viewport_size({'width': 1380, 'height': 850})
            frame.locator('#fo-fit').click()
            frame.locator('html').evaluate('el => { el.scrollTop = 0; }')
            page.screenshot(path=evidence / 'font-objects-real-1380.png')
            assert before == hashlib.sha256(image.read_bytes()).digest()
        else:
            _upload(frame, {'name': 'Проверочный лист.png', 'mimeType': 'image/png', 'buffer': glyph_sheet()})

        expect(frame.locator('html')).to_have_attribute('data-unsaved', 'true')
        close = page.locator('.tv-actions [data-act=close]')
        page.once('dialog', lambda dialog: dialog.dismiss())
        close.click()
        expect(embedded).to_be_visible()
        page.once('dialog', lambda dialog: dialog.accept())
        close.click()
        expect(embedded).to_have_count(0)

        assert not outside
        assert not [w for w in writes if w != 'POST /api/start'], writes   # the page of the first steps remembers that it was seen
        assert not errors
        context.close()
        browser.close()