"""Run with python -m pytest tools/e2e/texture_review_check.py -q -p no:cacheprovider."""

import io
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

from buildbible.server.app import create_app

ORIGIN = 'http://127.0.0.1:8790'
TOOL = '/api/workbench/ui/textures/'


def tile(colour, grout, offset=0):
    image = Image.new('RGB', (256, 256), grout)
    draw = ImageDraw.Draw(image)
    for row in range(8):
        for col in range(-1, 5):
            x = col * 64 + (row % 2) * 32 + offset
            base = tuple(min(255, max(0, c + abs(col * 13 + row * 23) % 32 - 16)) for c in colour)
            draw.rectangle((x + 1, row * 32 + 1, x + 62, row * 32 + 30), fill=base)
            for k in range(4):
                points = [(x + 2, row * 32 + 7 + k * 5), (x + 34, row * 32 + 6 + k * 5), (x + 61, row * 32 + 7 + k * 5)]
                draw.line(points, fill=tuple(max(0, c - 12) for c in base), width=1)
    result = io.BytesIO()
    image.save(result, 'PNG')
    return result.getvalue()


def file(name, buffer):
    return {'name': name, 'mimeType': 'image/png', 'buffer': buffer}


def _button(frame, text):
    return frame.get_by_role('button', name=text, exact=True)


def _finish_picker(frame):
    frame.get_by_role('dialog', name='Загрузить набор').get_by_role('button', name='Добавить', exact=True).click()
    expect(frame.locator('.tr-picker')).to_be_hidden()


def test_texture_review_catalog_files_and_round_trip(tmp_path):
    product = tmp_path / 'product'
    companion = tmp_path / 'companion'
    texture = product / 'art/textures/Доски — исходник.png'
    texture.parent.mkdir(parents=True)
    source_bytes = tile((170,115,74),(53,31,24))
    texture.write_bytes(source_bytes)
    (product / 'AGENTS.md').write_text('# Test work',encoding='utf-8')
    variants = [
        file('Тёплый дуб.png',tile((182,132,88),(66,44,32))),
        file('Выбеленный дуб.png',tile((208,189,156),(94,83,69),6)),
        file('Обожжённый дуб.png',tile((108,66,42),(43,26,17))),
    ]
    app = create_app(tmp_path / 'buildbible.db')
    with TestClient(app, base_url=ORIGIN) as studio, sync_playwright() as pw:
        assert studio.get('/auth/bootstrap?code=' + app.state.session_mgr.issue_bootstrap_code()).status_code == 200
        connected = studio.post('/api/connected', json={'product':str(product),'companion':str(companion)}, headers={'Origin':ORIGIN})
        assert connected.is_success, connected.text
        browser = pw.chromium.launch(channel=os.environ.get('BUILDBIBLE_BROWSER_CHANNEL') or None, args=['--disable-gpu'])
        context = browser.new_context(viewport={'width':1450,'height':920}, accept_downloads=True)
        page = context.new_page()
        forbidden, errors = [], []

        def intercept(route):
            request = route.request
            url = urlsplit(request.url)
            if f'{url.scheme}://{url.netloc}' != ORIGIN or url.path.startswith('/api/services/tile-review'):
                forbidden.append(request.url)
                route.abort()
                return
            headers = {k: request.headers[k] for k in ('origin','referer','content-type') if k in request.headers}
            if request.method not in ('GET','HEAD') and url.path != '/api/workbench/tools/textures/action':
                forbidden.append(f'{request.method} {url.path}')
            response = studio.request(request.method,request.url,content=request.post_data_buffer,headers=headers,follow_redirects=False)
            outgoing = dict(response.headers)
            outgoing.pop('content-encoding',None)
            outgoing.pop('content-length',None)
            route.fulfill(status=response.status_code,body=response.content,headers=outgoing)

        context.route('**/*', intercept)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(ORIGIN + '/')
        page.locator('#nav-daily [data-workbench="textures"]').first.click(timeout=8500)
        page.locator('.tv-mode[data-mode=review]').click(timeout=8500)
        frame = page.frame_locator('iframe.tv-shop-frame[src^="/api/workbench/ui/textures/"]')
        expect(frame.locator('.tr-review')).to_be_visible()
        _button(frame,'Загрузить набор').click()
        frame.get_by_label('Исходник из библиотеки',exact=True).select_option(label=texture.name)
        frame.get_by_label('Файлы вариантов',exact=True).set_input_files(variants)
        _finish_picker(frame)
        expect(frame.locator('.tr-card')).to_have_count(3)

        card = frame.locator('.tr-card').filter(has_text='Тёплый дуб')
        _button(card,'Утвердить').click()
        card.get_by_role('textbox').fill('Стыки ровные, цвет подходит.')
        _button(card,'Увеличить: Тёплый дуб.png').click()
        detail = frame.locator('.tr-detail')
        expect(detail).to_be_visible()
        _button(detail,'3×3').click()
        expect(detail.locator('.tr-visual').first).to_have_css('background-size','33.3333% 33.3333%')
        _button(detail,'Следующий').click()
        _button(detail,'На доработку').click()
        expect(detail.get_by_role('group',name='Решение: Выбеленный дуб.png').get_by_role('button',name='На доработку')).to_have_attribute('aria-pressed','true')
        _button(detail,'Закрыть').click()
        _button(frame,'Утверждено: 1').click()
        expect(frame.locator('.tr-card')).to_have_count(1)
        _button(frame,'Все: 3').click()
        expect(frame.locator('.tr-card')).to_have_count(3)
        _button(frame.locator('.tr-card').filter(has_text='Обожжённый дуб'),'Брак').click()

        with page.expect_download() as downloaded:
            _button(frame,'Скачать JSON').click()
        saved = Path(downloaded.value.path())
        meta = json.loads(saved.read_bytes())
        assert [row['mark'] for row in meta['sets'][0]['variants']] == ['like','rework','dislike']
        assert meta['sets'][0]['variants'][0]['note'] == 'Стыки ровные, цвет подходит.'
        assert str(product) not in saved.read_text(encoding='utf-8')
        assert texture.read_bytes() == source_bytes

        evidence = os.environ.get('BUILDBIBLE_TEXTURE_REVIEW_EVIDENCE')
        if evidence:
            target = Path(evidence)
            target.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=target/'texture-review-1450.png')
            page.set_viewport_size({'width':390,'height':850})
            assert frame.locator('html').evaluate('el => el.scrollWidth === el.clientWidth')
            page.screenshot(path=target/'texture-review-390.png')
            _button(frame.locator('.tr-card').first,'Увеличить: Тёплый дуб.png').click()
            page.screenshot(path=target/'texture-review-detail-390.png')

        page.set_viewport_size({'width':900,'height':850})
        page.goto(ORIGIN + TOOL)
        expect(page.locator('.tr-review')).to_be_visible()
        expect(page.locator('.tr-card')).to_have_count(0)
        page.get_by_label('Файл разметки',exact=True).set_input_files(str(saved))
        expect(page.locator('.tr-card')).to_have_count(3)
        expect(page.locator('.tr-card').first.get_by_role('textbox')).to_have_value('Стыки ровные, цвет подходит.')
        page.get_by_label('Файлы для восстановления изображений',exact=True).set_input_files(variants)
        expect(page.locator('.tr-top .tr-note[role=status]')).to_have_text('Подключены изображения: 3.')
        assert page.locator('.tr-missing').count() == 3
        _button(page,'Загрузить набор').click()
        page.get_by_label('Файл исходника',exact=True).set_input_files(file('Новая плитка.png',source_bytes))
        page.get_by_label('Файлы вариантов',exact=True).set_input_files(variants[:1])
        _finish_picker(page)
        expect(page.locator('.tr-card')).to_have_count(1)
        expect(page.locator('.tr-missing')).to_have_count(0)
        page.reload()
        expect(page.locator('.tr-card')).to_have_count(1)
        expect(page.locator('.tr-missing')).to_have_count(2)
        assert not errors, errors
        assert not forbidden, forbidden
        context.close()
        browser.close()