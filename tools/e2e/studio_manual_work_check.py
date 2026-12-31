"""BB-47: human task workflow in real Chromium, with no AI keys or external requests.

Uses a throwaway project only. Outputs a small JSON report and screenshot; no
owner repositories, tokens, client configuration or model downloads are involved.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from buildbible.server.app import create_app
from buildbible.onboarding.changes import ack, pending, record_agent_event, record_owner_event, read_events
from buildbible.onboarding.claims import claim_state, save_checkpoint, transition_claim
from buildbible.onboarding.route import place_tasks, set_route
from studio_nav import open_list, open_places, open_project, open_tab, open_task


def snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file() and '.git' not in p.relative_to(root).parts}


def check_capabilities(page, out):
    """Use only the project owner's visible controls, and check the returned files."""
    from io import BytesIO
    from PIL import Image

    open_tab(page, 'tools')
    library = page.locator('[data-capability-library]')
    if not library.locator('input[type=file]').is_visible():
        library.locator(':scope > summary').click()
    toggle = library.locator('[data-cap-toggle="all"]')
    if toggle.is_visible():
        toggle.click()
    skill = library.locator('[data-capability="local.review-notes"]')
    library.locator('input[type=file]').set_input_files(str(ROOT / 'examples/discovery/review-skill.json'))
    skill.get_by_role('button', name='Инструкция').click()
    expect(library.locator('pre')).to_contain_text('ответственный')
    skill.get_by_role('button', name='Разрешить проекту').click()
    expect(skill.get_by_role('button', name='Отозвать')).to_be_visible()

    def open_operation(cid):
        card = library.locator(f'[data-capability="{cid}"]')
        card.get_by_role('button', name='Разрешить проекту').click()
        card.get_by_role('button', name='Открыть мастерскую').click()
        return library.locator('.wb'), card

    def add(view, name, mime, body):
        view.locator('input[data-add=computer]').set_input_files({'name': name, 'mimeType': mime, 'buffer': body})
        expect(view.locator(f'li[data-assets~="{Path(name).stem}"]')).to_be_visible()

    view, card = open_operation('contact-sheet.v1')
    for slot, colour in [('first', 'red'), ('second', 'blue')]:
        image = BytesIO()
        Image.new('RGB', (40, 30), colour).save(image, format='PNG')
        add(view, slot + '.png', 'image/png', image.getvalue())
        view.locator(f'select[name="in:{slot}"]').select_option(slot)
    view.get_by_role('button', name='Запустить').click()
    result = view.locator('[data-output=sheet] a[data-act=open]')
    expect(result).to_be_visible(timeout=65000)
    with Image.open(BytesIO(page.request.get(urljoin(page.url, result.get_attribute('href'))).body())) as sheet:
        assert sheet.getpixel((1, 1)) == (255, 0, 0) and sheet.getpixel((241, 1)) == (0, 0, 255)
    view.get_by_role('button', name='Оставить в проекте').click()
    expect(view.locator('li[data-assets~=sheet]')).to_be_visible()
    card.get_by_role('button', name='Отозвать').click()
    expect(card.get_by_role('button', name='Открыть мастерскую')).to_have_count(0)

    view, _ = open_operation('locale-check.v1')
    for slot, contents in [('reference', b'{"ok":"OK","bye":"Bye"}'), ('translation', b'{"ok":"OK"}')]:
        add(view, slot + '.json', 'application/json', contents)
        view.locator(f'select[name="in:{slot}"]').select_option(slot)
    view.get_by_role('button', name='Запустить').click()
    result = view.locator('[data-output=report]')
    expect(result).to_be_visible(timeout=65000)
    result.get_by_text('Показать текст').click()
    expect(result.locator('pre')).to_contain_text('missing')
    expect(result.locator('pre')).to_contain_text('bye')
    page.screenshot(path=str(out / 'capabilities.png'))
    page.reload()
    open_project(page, 'product', 'tools')
    if not library.locator('input[type=file]').is_visible():
        library.locator(':scope > summary').click()
    expect(skill.get_by_role('button', name='Отозвать')).to_be_visible()
    library.locator('[data-cap-toggle="all"]').click()  # one is not allowed, so it is offered; the page may be redrawn once more after it is read
    expect(card.get_by_role('button', name='Разрешить проекту')).to_be_visible()


def past_tools(detail):
    """After the wizard the list of tools stands before the project's page, when there is something to connect."""
    project = detail.get_by_role('button', name='Открыть проект', exact=True)
    expect(project.or_(detail.locator('.pj-secs'))).to_be_visible()
    if project.is_visible():
        project.click()


def check_tools_list(detail):
    """Connect one part of BuildBible itself, see that it answers, take it back."""
    expect(detail.get_by_role('heading', name=re.compile('^Инструменты проекта'))).to_be_visible()
    ref = detail.locator('.kt-row').filter(has_text='раздел BuildBible, ставить нечего').first.get_attribute('data-ref')
    row = detail.locator(f'.kt-row[data-ref="{ref}"]')
    while detail.locator('.kt-row input:checked').count():
        detail.locator('.kt-row input:checked').first.uncheck()
    expect(detail.get_by_role('button', name=re.compile('^Подключить'))).to_have_count(0)
    row.get_by_role('checkbox').check()
    detail.get_by_role('button', name='Подключить 1 инструмент', exact=True).click()
    expect(row).to_have_class(re.compile('is-on'))
    expect(row).to_contain_text('раздел BuildBible')
    expect(detail.locator('.kt-foot')).to_contain_text('Подключено: 1')
    row.get_by_role('button', name=re.compile('^Убрать из списка')).click()
    expect(row.get_by_role('checkbox')).to_be_visible()
    past_tools(detail)


def check_project_wizard(page, temp, companion, out):
    """Switch real project controls in Chromium and create a second, disposable project."""
    detail = page.locator('#cx-detail')

    def open_kit():
        open_tab(page, 'overview')
        detail.get_by_role('button', name=re.compile('Пройти мастер|Настроить комплект')).click()
        expect(detail.get_by_role('heading', name=re.compile('^Настройки проекта'))).to_be_visible()
        expect(detail.get_by_role('complementary', name='Маршрут')).to_have_count(0)

    before = snapshot(companion / 'route')
    events = (companion / 'events/events.jsonl').read_bytes()
    for enabled in [True, False]:
        open_kit()
        for label in ['Проверки проекта', 'Рабочие файлы', 'Модели проекта']:
            detail.get_by_role('checkbox', name=re.compile(label)).set_checked(enabled)
        detail.get_by_role('button', name='Сохранить настройки').click()
        past_tools(detail)
        open_tab(page, 'tools')
        expect(detail.locator('#pj-checks')).to_have_count(int(enabled))
        expect(page.locator('.pj-tab[data-tab="workbench"]')).to_have_count(int(enabled))
        models = detail.locator('.tb-acts').get_by_role('button', name='Модели проекта')
        expect(models).to_have_count(int(enabled))
        if enabled:
            models.click()
            expect(page.locator('.tv-shop-frame')).to_have_attribute('src', re.compile(r'project=product'))
            open_project(page, 'product')
    assert snapshot(companion / 'route') == before
    assert (companion / 'events/events.jsonl').read_bytes() == events
    page.reload()
    open_project(page, 'product')
    open_kit()
    expect(detail.get_by_role('checkbox', name=re.compile('Проверки проекта'))).not_to_be_checked()
    detail.get_by_role('button', name='Отмена', exact=True).click()

    open_list(page)
    page.locator('#project-switch [data-view="wizard"]').click()
    wizard = page.locator('#wizard-body')
    # One page: a phrase ticks the cards, the tools and the route are beside them at once.
    route = wizard.get_by_role('complementary', name='Маршрут')
    wizard.get_by_label('Проект одной фразой').fill('стратегия с элементами головоломки')
    expect(wizard.get_by_role('button', name=re.compile('^Стратегия.*основа', re.S))).to_have_attribute('aria-pressed', 'true')
    expect(wizard.get_by_role('button', name=re.compile('^Головоломка.*элементы', re.S))).to_have_attribute('aria-pressed', 'true')
    expect(route.get_by_text('Баланс сил и ресурсов', exact=True)).to_be_visible()
    route.get_by_role('button', name='Проба', exact=True).click()
    expect(route.get_by_role('button', name='Проба', exact=True)).to_have_attribute('aria-pressed', 'true')
    route.get_by_role('button', name=re.compile('^Убрать этап: ')).first.click()
    expect(route.get_by_role('button', name=re.compile('^вернуть «'))).to_have_count(1)
    route.get_by_label('Название своего этапа').fill('Показать соседу')
    route.get_by_role('button', name='Добавить', exact=True).click()
    expect(route.get_by_role('button', name='Показать соседу', exact=True)).to_be_visible()
    wizard.get_by_text('Разделы страницы проекта', exact=True).click()
    files = wizard.get_by_role('checkbox', name=re.compile('Рабочие файлы'))
    files.check()
    cast = wizard.locator('.wz-resource-template').filter(has_text=re.compile('Персонаж', re.I)).first
    cast.locator('summary').click()
    cast.locator('textarea').fill('Искра\nМох')
    expect(cast.locator('summary')).to_contain_text('2 имени')
    for kind, item in [('Предмет', 'Кувшин'), ('Звук', 'Колокол'), ('Материал', 'Глина')]:
        group = wizard.locator('.wz-resource-template').filter(has_text=re.compile(kind, re.I)).first
        group.locator('summary').click()
        group.locator('textarea').fill(item)
        group.locator('summary').click()
    cast.scroll_into_view_if_needed()
    page.screenshot(path=str(out / 'wizard-resources.jpg'), quality=85)
    name = wizard.get_by_label('Название проекта', exact=True)
    name.fill('P8 Example')
    folder = temp / 'new-project'
    wizard.get_by_label('Папка проекта', exact=True).fill(str(folder))
    # Leaving the page and coming back keeps what was filled in.
    open_project(page, 'product')
    open_list(page)
    page.locator('#project-switch [data-view="wizard"]').click()
    expect(files).to_be_checked()
    expect(name).to_have_value('P8 Example')
    expect(wizard.get_by_label('Папка проекта', exact=True)).to_have_value(str(folder))
    expect(cast.locator('textarea')).to_have_value('Искра\nМох')
    with page.expect_response('**/api/wizard/create') as response:
        wizard.get_by_role('button', name='Создать проект', exact=True).click()
    project = response.value.json()['project_id']
    check_tools_list(detail)
    expect(detail.get_by_role('heading', name='P8 Example', exact=True)).to_be_visible()
    expect(page.locator('.pj-tab[data-tab="workbench"]')).to_have_count(1)
    open_tab(page, 'overview')
    expect(detail.get_by_text('Показать соседу', exact=True).first).to_be_visible()
    assert folder.is_dir()
    catalog = page.request.get(f'{page.evaluate("location.origin")}/api/connected/{project}/conveyor/packages?resources=true').json()
    actors = {item['name']: item['thing'] for item in catalog['resources'] if item['kind'] == 'character'}
    assert set(actors) == {'Искра', 'Мох'}
    page.evaluate('([p, id]) => BBConnected.openThing(p, id)', [project, actors['Искра']])
    tools = detail.locator('.pk-template-tools')
    motion = tools.get_by_role('button', name=re.compile('Анимация персонажа'))
    expect(motion).to_be_visible()
    motion.scroll_into_view_if_needed()
    page.screenshot(path=str(out / 'wizard-card.jpg'), quality=85)
    motion.click()
    bench = page.frame_locator('.tv-shop-frame:visible').locator('.rb-source')
    expect(bench.get_by_role('button', name=re.compile('Искра'))).to_be_visible(timeout=15000)
    assert actors['Искра'] in page.locator('.tv-shop-frame:visible').get_attribute('src')
    switch = page.get_by_role('button', name='Инструменты · Искра', exact=True)
    switch.click()
    dossier = page.get_by_role('menuitem', name='Досье', exact=True)
    expect(dossier).to_be_visible()
    page.screenshot(path=str(out / 'wizard-bench.jpg'), quality=85)
    dossier.click()
    expect(page.locator('.tv-shop-frame:visible')).to_have_attribute('src', re.compile('tool=dossier.*card=' + actors['Искра']))
    expect(page.frame_locator('.tv-shop-frame:visible').get_by_text('Искра', exact=True).first).to_be_visible()
    # The same resource ID follows the user between the editors, including on an empty card.
    for title, key in [('Модели', 'models'), ('Проверка модели', 'mesh-check'), ('Текстуры', 'textures'),
                       ('Лицо из видео', 'face'), ('3D-модель', 'image-3d'), ('Анимация персонажа', 'motion-studio')]:
        switch.click()
        page.get_by_role('menuitem', name=title, exact=True).click()
        frame = page.locator('.tv-shop-frame:visible')
        expect(frame).to_have_attribute('src', re.compile(f'tool={key}.*card=' + actors['Искра']))
        expect(switch).to_be_visible()
    empty = bench.get_by_role('button', name=re.compile('Искра'))
    expect(empty).to_contain_text('Добавить риг', timeout=15000)
    empty.click()
    expect(detail.locator('.cv-step .cv-ttl').first).to_have_text('Риг')
    expect(motion).to_be_visible()
    check_resource_tools(page, project, folder, catalog, out, Path(response.value.json()['companion']))
    page.reload()


def check_resource_tools(page, project, folder, catalog, out, wizard_companion):
    """Only this wizard fixture has media and synthetic owner decisions."""
    sys.path.insert(0, str(ROOT / 'tests'))
    try:
        from synthetic_media import build_glb, prop_glb, wav_bytes, brick_png
    finally:
        sys.path.pop(0)
    cards = {r['kind']: r['thing'] for r in catalog['resources'] if r['kind'] != 'character'}
    frame = page.locator('.tv-shop-frame:visible')
    shop = page.frame_locator('.tv-shop-frame:visible')
    tools = page.locator('.pk-template-tools:visible')

    def accept(kind, name, content, step, role):
        (folder / name).write_bytes(content)
        api = f'/api/connected/{project}/conveyor/things/{cards[kind]}/packages'
        got = page.evaluate("""async ([url, body]) => {
            const r = await fetch(url, {method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)});
            return await r.json();
        }""", [api, {'step': step, 'origin': 'own', 'accept': True,
                     'files': [{'from': 'product:' + name, 'role': role}]}])
        assert got.get('version') == 1 and not got.get('problem'), str(got)[:500]
        data = page.request.get(page.evaluate('location.origin') + api).json()
        return data['versions'][0]['files'][0]

    def card(kind, title):
        page.evaluate('([p, id]) => BBConnected.openThing(p, id)', [project, cards[kind]])
        start = tools.get_by_role('button', name=re.compile(title + ' · версия 1'))
        expect(start).to_be_visible(timeout=10000)
        return start

    def handoff(title, tool):
        page.get_by_role('button', name='Инструменты · Кувшин', exact=True).click()
        page.get_by_role('menuitem', name=title, exact=True).click()
        # The model of the tool that is left is still drawn by the processor on a computer without a video card.
        expect(frame).to_have_attribute('src', re.compile(f'tool={tool}.*card=' + cards['prop'] + '.*sha256=[a-f0-9]{64}'), timeout=20000)

    cards['character'] = next(r['thing'] for r in catalog['resources'] if r['name'] == 'Искра')
    arm = build_glb(joint_names=('RightArm', 'RightForeArm', 'RightHand'))[0]
    accept('character', 'arm.glb', arm, 'rig', 'rig')
    page.evaluate('([p, id]) => BBConnected.openThing(p, id)', [project, cards['prop']])
    page.get_by_role('button', name='Физика и хват', exact=True).click()
    missing = page.get_by_role('dialog', name='Физика и хват')
    expect(missing).to_contain_text('Кувшин')
    expect(missing).to_contain_text('Выбери модель GLB')
    expect(missing.get_by_role('button', name='Открыть модели')).to_be_enabled()
    missing.get_by_role('button', name='Все предметы проекта').click()
    expect(missing.locator('.pv-unavailable')).to_contain_text('Кувшин')
    expect(missing.get_by_role('button', name='Принять выбранные')).to_have_count(0)
    missing.get_by_role('button', name='‹ Кувшин').click()
    missing.screenshot(path=str(out / 'prop-empty.png'))
    page.keyboard.press('Escape')
    expect(missing).not_to_be_visible()
    page.evaluate('([p, id]) => BBConnected.openThing(p, id)', [project, cards['character']])
    expect(tools.get_by_role('button', name='Лицо из видео')).to_be_visible(timeout=10000)
    model = accept('prop', 'pot.glb', prop_glb(), 'mesh', 'mesh')
    sound = accept('sound', 'bell.wav', wav_bytes(), 'variant', 'sound')
    extended = os.environ.get('BB_E2E_RESOURCE_EDIT') == '1'
    map_role = 'maps.height' if extended else 'maps.basecolor'
    tile = accept('material', 'clay.png', brick_png(), 'tile', map_role)
    # Card shortcuts and the generic operations panel must agree on every supplied map.
    resolved = page.evaluate("""file => {
        const tool = BBTools.shops().find(t => t.id === 'textures');
        const op = tool.offers.find(o => o.id === 'texture-material');
        return { input: BBWorkbench.inputFor(op, file), inputs: BBWorkbench.fill(op, [file]) };
    }""", tile)
    expected_map = map_role.split('.')[1]
    assert resolved == {'input': expected_map, 'inputs': {expected_map: tile['ref']}}, resolved
    start = card('prop', 'Модели')
    expect(tools).not_to_contain_text('Лицо из видео')
    review = page.get_by_role('button', name='Физика и хват', exact=True)
    expect(review).to_be_enabled(timeout=10000)
    review.click()
    panel = page.get_by_role('dialog', name='Физика и хват')
    expect(panel).to_be_visible()
    panel.get_by_role('button', name='По материалу', exact=True).click()
    panel.get_by_label('Плотность, кг/м³', exact=True).fill('900')
    expect(panel).to_contain_text('274,8 г')
    pin = panel.get_by_role('button', name='Переместить хват')
    page.wait_for_function("() => !!document.querySelector('.pv-pin')?.style.left", timeout=10000)
    panel.get_by_role('button', name='Сбросить', exact=True).click()
    expect(panel).to_contain_text('274,8 г')
    expect(pin).to_be_visible(timeout=10000)
    panel.get_by_role('button', name='Спереди', exact=True).click()
    panel.locator('summary').click()
    handle = panel.get_by_label('Центр хвата, м Y', exact=True)
    before_y = float(handle.input_value())
    pos = pin.bounding_box()
    x, y = pos['x'] + pos['width']/2, pos['y'] + pos['height']/2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 15, steps=6)
    page.mouse.up()
    assert abs(float(handle.input_value()) - before_y) > .001
    panel.locator('summary').click()
    panel.get_by_role('button', name='Сбоку', exact=True).click()
    panel.get_by_role('button', name='Сверху', exact=True).click()
    panel.get_by_role('button', name='¾', exact=True).click()
    panel.screenshot(path=str(out / 'prop-editor.png'), animations="disabled")
    page.screenshot(path=str(out / 'prop-physics.jpg'), quality=88)
    panel.get_by_role('button', name='Все предметы проекта').click()
    panel.get_by_label('Выбрать доступные').check()
    panel.screenshot(path=str(out / 'prop-selection.png'), animations="disabled")
    page.screenshot(path=str(out / 'prop-batch.jpg'), quality=85)
    panel.get_by_role('button', name='Принять выбранные · 1').click()
    expect(panel).not_to_be_visible(timeout=10000)
    expect(page.locator('.pk:visible')).to_contain_text('Принято ·')
    start.scroll_into_view_if_needed()
    page.screenshot(path=str(out / 'prop-card.jpg'), quality=85)
    start.click()
    expect(shop.locator('body')).to_contain_text(model['file'], timeout=15000)
    handoff('3D-модель', 'image-3d')
    expect(shop.locator('body')).to_contain_text(model['file'], timeout=10000)
    page.screenshot(path=str(out / 'prop-3d.jpg'), quality=85)
    handoff('Проверка модели', 'mesh-check')
    expect(shop.locator('.mc-package-head')).to_contain_text(model['file'], timeout=15000)
    page.screenshot(path=str(out / 'prop-check.jpg'), quality=85)
    handoff('Анимация персонажа', 'motion-studio')
    request = shop.locator('.bn-prop-request')
    expect(request).to_be_visible(timeout=15000)
    expect(request).to_contain_text('Кувшин')
    expect(request).to_contain_text('версия 1')
    expect(request.get_by_role('button')).to_be_disabled()
    page.screenshot(path=str(out / 'prop-hand.jpg'), quality=85)
    actor = shop.locator('.bn-file').filter(has_text='Искра')
    actor.get_by_role('button', name='Открыть', exact=True).click()
    expect(request.get_by_role('button')).to_be_enabled(timeout=15000)
    request.get_by_role('button').click()
    expect(shop.get_by_role('button', name='Убрать предмет', exact=True)).to_be_visible(timeout=10000)
    expect(shop.locator('body')).to_contain_text('В руке · Кувшин · версия 1')
    expect(shop.locator('body')).to_contain_text('По карточке ·')
    expect(shop.get_by_role('button', name='Сжать пальцы на рукояти', exact=True)).to_have_count(0)
    page.screenshot(path=str(out / 'prop-attached.jpg'), quality=85)
    card('sound', 'Звук').click()
    expect(shop.locator('body')).to_contain_text(sound['file'], timeout=15000)
    page.screenshot(path=str(out / 'sound-input.jpg'), quality=85)
    if extended:
        shop.get_by_role('button', name='Стерео', exact=True).click()
        shop.get_by_role('button', name='Обработать', exact=True).first.click()
        keep = shop.get_by_role('button', name='Оставить в проекте', exact=True).first
        expect(keep).to_be_visible(timeout=16000)
        with page.expect_response('**/keep') as answer:
            keep.click()
        assert answer.value.ok, answer.value.text()[:280]
        sound_api = page.evaluate('location.origin') + f'/api/connected/{project}/conveyor/things/{cards["sound"]}/packages'
        result = page.request.get(sound_api).json()
        assert result['current'] == 1 and [f['role'] for f in result['candidates']] == ['sound']
        assert result['candidates'][0]['base'] == 1

    card('material', 'Текстуры').click()
    expect(frame).to_have_attribute('src', re.compile('tool=textures.*card=' + cards['material'] + '.*role=' + re.escape(map_role)))
    expect(shop.locator('body')).to_contain_text('Глина', timeout=15000)
    assert tile['sha256'] in frame.get_attribute('src')
    page.screenshot(path=str(out / ('material-height.jpg' if extended else 'material-input.jpg')), quality=85)
    if extended:
        page.get_by_role('button', name='Рельеф', exact=True).click()
        expect(shop.locator('#fileName')).to_contain_text(tile['file'], timeout=10000)
        page.wait_for_function("""() => {
            const modes = document.querySelector('.tv-bar .tv-modes').getBoundingClientRect();
            const card = document.querySelector('.tv-actions .tv-thing').getBoundingClientRect();
            return modes.top >= card.bottom || modes.bottom <= card.top || modes.right <= card.left;
        }""", timeout=3500)
        page.screenshot(path=str(out / 'material-relief.jpg'), quality=85)
        card('prop', 'Projection Studio').click()
        expect(shop.locator('#status')).to_contain_text(model['file'], timeout=15000)
        page.screenshot(path=str(out / 'prop-projection.jpg'), quality=85)
        page.get_by_role('button', name='Кисть и маска', exact=True).click()
        expect(shop.locator('#sceneStatus')).to_contain_text(model['file'], timeout=15000)
        page.screenshot(path=str(out / 'prop-mask.jpg'), quality=85)

    # A card outside the conveyor, on the same path a real project describes once.
    from buildbible.onboarding import conveyor_sources as cs
    (folder / 'cards').mkdir()
    (folder / 'cards' / 'bell.json').write_text('{"name":"Колокол"}', encoding='utf-8')
    prop_row, = [r for r in catalog['resources'] if r['thing'] == cards['prop']]
    assert prop_row['name'] == 'Кувшин' and re.fullmatch(r'r-[0-9a-f]{32}', prop_row['resource_id'])
    (folder / 'cards' / 'pot.json').write_text(json.dumps({
        'name': 'Кувшин', 'resource_id': prop_row['resource_id']}, ensure_ascii=False), encoding='utf-8')
    (folder / 'bell.glb').write_bytes(prop_glb())
    (folder / 'sounds').mkdir()
    (folder / 'sounds' / 'tick.json').write_text('{"name":"Метроном"}', encoding='utf-8')
    (folder / 'tick.wav').write_bytes(wav_bytes())
    cs.save(wizard_companion, {"schema": cs.SCHEMA, "sources": [
        {"id": "inventory", "kind": "prop", "cards_only": True, "files": "cards/*.json", "name": "{name}",
         "card": {"resource_id": "{resource_id}", "fields": {"model": "{stem}.glb"}}},
        {"id": "voices", "kind": "sound", "cards_only": True, "files": "sounds/*.json", "name": "{name}",
         "card": {"fields": {"audio": "tick.wav"}}}]}, "agent:tester")
    api = page.evaluate('location.origin') + f'/api/connected/{project}/conveyor'
    rows = page.request.get(api + '/packages?resources=true').json()['resources']
    extra, = [r for r in rows if r['name'] == 'Колокол' and r['kind'] == 'prop']
    key = extra['thing']
    assert key.startswith('d-') and not extra['in_work'] and not extra['version']
    assert re.fullmatch(r'r-[0-9a-f]{32}', extra['resource_id'])
    pots = [r for r in rows if r['name'] == 'Кувшин' and r['kind'] == 'prop']
    assert len(pots) == 1 and pots[0]['thing'] == cards['prop'] and pots[0]['thing'].startswith('t-')
    assert pots[0]['resource_id'] == prop_row['resource_id']
    pot_detail = page.request.get(api + f"/packages?card={prop_row['resource_id']}")
    assert pot_detail.ok and pot_detail.json()['thing'] == cards['prop']
    assert pot_detail.json()['resource_id'] == prop_row['resource_id']
    page.evaluate("""p => BBTools.openShop(BBTools.shops().find(t => t.id === 'dossier'),
                  {project:p,thing:null,card:'cards/bell.json'})""", project)
    expect(shop.locator('h1')).to_contain_text('Колокол', timeout=15000)
    expect(shop.locator('.ds-resource-id')).to_contain_text(extra['resource_id'])
    page.screenshot(path=str(out / 'dossier-id.jpg'), quality=85)
    shop.get_by_role('button', name='Инструменты', exact=True).click()
    dialog = page.get_by_role('dialog', name='Инструменты карточки')
    expect(dialog).to_contain_text('Модели · из проекта')
    page.screenshot(path=str(out / 'dossier-tools.jpg'), quality=85)
    dialog.get_by_role('button', name='Физика и хват').click()
    expect(panel).to_contain_text('Модель из проекта', timeout=12000)
    expect(panel.locator('.pv-pin')).to_be_visible(timeout=12000)
    panel.get_by_role('button', name='Все предметы проекта').click()
    panel.get_by_label('Найти предмет').fill('колок')
    expect(panel.locator('.pv-row')).to_have_count(1)
    expect(panel.locator('.pv-row')).to_contain_text('Колокол')
    page.screenshot(path=str(out / 'dossier-search.jpg'), quality=85)
    panel.locator('.pv-x').click()
    expect(panel).not_to_be_visible()
    shop.get_by_role('button', name='Инструменты', exact=True).click()
    dialog.get_by_role('button', name='Модели · из проекта', exact=True).click()
    expect(frame).to_have_attribute('src', re.compile('tool=models.*open=product.*card=' + key))
    expect(shop.locator('body')).to_contain_text('bell.glb', timeout=15000)
    expect(shop.locator('.k-model-facts').first).to_contain_text('треугольник', timeout=15000)
    page.get_by_role('button', name='Инструменты · Колокол').click()
    page.get_by_role('menuitem', name='Другой ресурс из Досье').click()
    picker = page.get_by_role('dialog', name=re.compile('Из Досье'))
    picker.get_by_label('Найти ресурс').fill(extra['resource_id'])
    picker.get_by_role('button', name=re.compile('Колокол')).click()
    expect(picker).not_to_be_visible()
    # A product file may change after the metadata check, before the viewer fetches it.
    changed = re.compile(r'/file[?].*bell[.]glb.*sha256=')
    page.route(changed, lambda route: route.fulfill(status=200, body=b'changed after lookup'), times=1)
    shop.locator('.ml-acts [data-id="mesh-check"]').first.click(timeout=10000)
    expect(frame).to_have_attribute('src', re.compile('tool=mesh-check.*open=product.*card=' + key), timeout=6000)
    expect(shop.locator('body')).to_contain_text('Файл успел измениться', timeout=15000)
    shop.get_by_role('button', name='Повторить', exact=True).click()
    expect(shop.locator('.mc-package-head')).to_contain_text('Колокол', timeout=15000)
    expect(shop.locator('.mc-package-source').first).to_contain_text('bell.glb')
    expect(shop.locator('.mc-package-head')).to_contain_text('не принята')
    expect(shop.locator('.k-model-facts:visible').first).to_contain_text('треугольник', timeout=15000)
    page.get_by_role('button', name='Инструменты · Колокол').click()
    page.get_by_role('menuitem', name='Анимация персонажа').click()
    expect(request).to_contain_text('Колокол', timeout=15000)
    expect(request).to_contain_text('Исходный файл проекта', timeout=15000)
    expect(request).not_to_contain_text('версия 1')
    page.screenshot(path=str(out / 'dossier-motion.jpg'), quality=85)
    assert not page.request.get(api + f'/packages?card={key}').json()['current']
    sound_key, = [r['thing'] for r in rows if r['name'] == 'Метроном']
    page.evaluate("""p => BBTools.openShop(BBTools.shops().find(t => t.id === 'sound-fx'),
                  {project:p,thing:null})""", project)
    page.get_by_role('button', name='Из Досье', exact=True).click()
    picker.get_by_label('Найти ресурс').fill('метроном')
    picker.get_by_role('button', name=re.compile('Метроном')).click()
    expect(shop.locator('body')).to_contain_text('tick.wav', timeout=15000)
    shop.get_by_role('button', name='Стерео', exact=True).click()
    with page.expect_response('**/jobs') as started:
        shop.get_by_role('button', name='Обработать', exact=True).first.click()
    assert started.value.ok, started.value.text()[:300]
    expect(shop.get_by_role('button', name='Оставить в проекте', exact=True).first).to_be_visible(timeout=16000)
    with page.expect_response('**/keep') as answer:
        shop.get_by_role('button', name='Оставить в проекте', exact=True).first.click()
    assert answer.value.ok, answer.value.text()[:300]
    updated = page.request.get(api + f'/packages?card={sound_key}').json()
    assert not updated['current'] and updated['derived'][0]['state'] == 'derived'
    assert updated['derived'][0]['role'] == 'sound'
    assert updated['derived'][0]['inputs'] == [updated['sources'][0]['ref']]
    page.screenshot(path=str(out / 'dossier-sound.jpg'), quality=85)


def check_question_filters(page, companion, out):
    """Use only the throwaway companion. One question at a time with ready options, an answer taken back, then the
    whole list; a previous answer remains searchable in history."""
    from buildbible.onboarding.questions import ask_owner

    ask_owner(companion, "tester", "Показывать ли образец?", options=["Показывать", "Не показывать"], recommended=1,
              because="По нему сразу виден размер", blocks="снимок карточки")
    rules = {"history": {"questions.json#past": "Прежняя формулировка"},
             "later": {"questions.json#wait": "Другая глава"}}
    (companion / 'onboarding' / 'question_view.json').write_text(json.dumps(rules), encoding='utf-8')

    def open_questions():
        open_project(page, 'product', 'questions')

    page.reload()
    open_questions()
    deck = page.locator('.qs-deck')
    # What stands without an answer is asked first, and the advice is seen on its option.
    expect(deck.locator('.qs-title')).to_have_text('Показывать ли образец?')
    expect(deck.locator('.qs-blocks')).to_contain_text('снимок карточки')
    expect(deck.locator('.qs-opt.is-best')).to_contain_text('По нему сразу виден размер')
    waiting = int(re.search(r'из (\d+)', deck.locator('.qs-count').inner_text()).group(1))
    open_tab(page, 'timeline')
    summary = page.locator('.timeline-waiting-summary')
    expect(summary).to_contain_text('Ждут ответа (2)')
    expect(summary).to_contain_text('Из проекта — 1 · От агентов — 1')
    open_tab(page, 'questions')
    page.locator('.qs').screenshot(path=str(out / 'questions.png'))
    page.wait_for_timeout(500)  # a card that has just come does not take a click meant for the previous one
    deck.locator('.qs-opt-go[data-n="1"]').click()
    expect(deck.locator('.qs-done')).to_contain_text('Показывать')
    expect(deck.locator('.qs-title')).not_to_have_text('Показывать ли образец?')
    deck.get_by_role('button', name='Вернуть', exact=True).click()
    expect(deck.locator('.qs-title')).to_have_text('Показывать ли образец?')
    page.wait_for_timeout(500)
    page.keyboard.press('1')
    expect(deck.locator('.qs-done')).to_contain_text('Показывать')

    page.get_by_role('button', name='Списком', exact=True).click()
    panel = page.locator('.pj-list[data-list="questions"]')
    rows = panel.locator('.pj-row')
    expect(rows).to_have_count(waiting - 1)
    expect(rows.filter(has_text='Выбрать цвет')).to_have_count(1)
    for chip, name in [('issue', 'Исправить отступ'), ('history', 'Прежняя формулировка'),
                       ('later', 'Другая глава')]:
        panel.locator(f'[data-chip="{chip}"]').click()
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text(name)
        rows.click()
        expect(panel.locator('.qs-own')).to_have_count(0 if chip == 'history' else 1)
    panel.locator('[data-chip="answered"]').click()
    expect(rows).to_have_count(3)
    panel.get_by_role('searchbox').fill('бирюзовый')
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text('Прежняя формулировка')
    panel.get_by_role('searchbox').fill('')
    panel.locator('[data-chip="open"]').click()
    rows.filter(has_text='Выбрать цвет').click()
    card = panel.locator('.qs-card')
    card.locator('.qs-own textarea').fill('Синий')
    page.wait_for_timeout(500)
    card.get_by_role('button', name='Ответить', exact=True).click()
    expect(card.locator('.qs-answer-text')).to_have_text('Синий')
    page.reload()
    open_questions()
    # The chosen view and the answers are kept.
    expect(panel.locator('[data-chip="answered"] .pj-chip-n')).to_have_text('4')
    expect(panel.locator('[data-chip="issue"] .pj-chip-n')).to_have_text('1')
    expect(panel.locator('[data-chip="open"] .pj-chip-n')).to_have_text(str(waiting - 2))


def check_timeline_layout(page, panel, out=None):
    original = page.viewport_size
    try:
        for width in (390, 768, 1100, 1440, 1920, 3440):
            page.set_viewport_size({"width": width, "height": 900})
            bounds = panel.evaluate("""async panel => {
                await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
                const feed = panel.querySelector('.timeline-activity');
                const rect = feed.getBoundingClientRect();
                const cards = [...feed.querySelectorAll('.timeline-branch-card, .timeline-center-event, .timeline-route-milestone, .timeline-day')]
                    .map(card => card.getBoundingClientRect()).filter(r => r.width && r.height);
                const overlaps = cards.some((r, i) => cards.slice(i + 1).some(s =>
                    Math.min(r.right, s.right) - Math.max(r.left, s.left) > 1 &&
                    Math.min(r.bottom, s.bottom) - Math.max(r.top, s.top) > 1));
                const outside = cards.some(r => r.x < rect.x - 1 || r.right > rect.right + 1);
                const walker = document.createTreeWalker(feed, NodeFilter.SHOW_TEXT);
                const overflow = [];
                while (walker.nextNode()) {
                    const text = walker.currentNode;
                    const box = text.parentElement.closest('.timeline-event, .timeline-branch-card, .timeline-route-milestone, .timeline-day');
                    if (!box || !text.textContent.trim()) continue;
                    const parent = box.getBoundingClientRect();
                    const range = document.createRange();
                    range.selectNodeContents(text);
                    for (const r of range.getClientRects()) {
                        if (r.width && r.height && (r.left < parent.left - 2 || r.right > parent.right + 2))
                            overflow.push(text.textContent.slice(0, 40));
                    }
                }
                const panelRect = panel.getBoundingClientRect();
                // wide screens: the feed is centred in the panel
                const marginDifference = Math.abs((rect.left - panelRect.left) - (panelRect.right - rect.right));
                const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
                return {cards: cards.length, overlaps, outside, overflow, marginDifference,
                    widestCardRem: Math.max(...[...feed.querySelectorAll('.timeline-branch-card')]
                        .map(card => card.getBoundingClientRect().width / rem))};
            }""")
            assert bounds['cards'] and not any(bounds[k] for k in ('overlaps', 'outside', 'overflow')), (width, bounds)
            if width >= 1920:
                assert bounds['marginDifference'] < 3 and bounds['widestCardRem'] <= 31, (width, bounds)
            if width == 1920 and out:
                page.screenshot(path=str(out / 'timeline-1920.png'))
    finally:
        page.set_viewport_size(original)


def check_timeline(page, companion, out):
    record_agent_event(companion, 'tester', 'result', 'T2', 'Первый эскиз экрана', at='2001-01-01T12:00:00Z')
    # The fixture needs another round of work AFTER owner acceptance. Explicitly
    # return the result and hand it to the tester; an old agent cannot silently
    # reopen an accepted task or manufacture a result under the owner's claim.
    old = claim_state(read_events(companion), 'T1')
    record_owner_event(companion, 'return', 'T1', 'Нужен новый проход', ref=old['result_id'], require_current_result=True)
    checkpoint = save_checkpoint(companion, 'owner', 'T1', old['claim_id'], 'Проверить деталь заново',
                                 'Сохранён ручной результат', 'fixture-review')
    transferred = transition_claim(companion, 'owner', 'T1', old['claim_id'], checkpoint['id'],
                                   successor='agent:tester', reason='Новый проход в тесте')
    for day in range(2, 24):
        record_agent_event(companion, 'tester', 'result', 'T1', 'Проверена деталь',
                           at=f'2001-01-{day:02}T12:00:00Z', claim_id=transferred['id'])
    route = set_route(companion, 'owner', 'Проверить сборку', ['software'])
    stage = route['stages'][0]
    evidence = companion / 'evidence' / 'T2' / 'manual.png'
    evidence.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(out / 'human-workflow.png', evidence)
    subprocess.run([sys.executable, '-m', 'buildbible.cli', 'report', str(companion),
                    '--agent', 'tester', '--task', 'T2', '--stage', stage['id'],
                    '--summary', 'Проверен ручной сценарий в браузере. ' + 'ДлинноеНазваниеБезПробелов' * 8,
                    '--companion-file', 'evidence/T2/manual.png'],
                   cwd=ROOT, env={**os.environ, 'PYTHONPATH': str(ROOT / 'src')}, check=True, capture_output=True)
    open_project(page, 'product', 'timeline')
    panel = page.get_by_role('tabpanel', name='Таймлайн', exact=True)
    report_picture = panel.get_by_role('img', name='manual.png')
    expect(report_picture).to_be_visible()
    check_timeline_layout(page, panel, out)
    report = panel.locator('.timeline-branch-card').filter(has=page.get_by_role('img', name='manual.png'))
    earlier = panel.locator('.timeline-branch-card').filter(has_text='Первый эскиз экрана')
    expect(earlier).to_have_count(0)
    report.get_by_role('button', name=re.compile('↓ Раньше')).click()
    expect(earlier).to_be_focused()
    assert panel.locator('.timeline-branch-card').count() <= 8
    expect(earlier.get_by_role('button', name=re.compile('↓ Раньше'))).to_have_count(0)
    earlier.get_by_role('button', name=re.compile('↑ Позже')).click()
    expect(report).to_be_focused()
    report.locator('.timeline-branch-detail > summary').click()
    expect(report.locator('.timeline-event').filter(has_text='Проверен ручной сценарий')).to_be_visible()
    check_timeline_layout(page, panel, out)
    # Any task is found by its number: its whole history opens in place of the feed.
    search = panel.get_by_role('searchbox', name='Поиск по задачам')
    search.fill('t2')
    expect(report).to_be_hidden()
    task = panel.locator('.timeline-found .timeline-task')
    expect(task).to_have_count(1)
    task.locator('summary').first.click()
    expect(task).to_contain_text('Проверен ручной сценарий в браузере')
    assert sticking_out(panel.locator('.timeline-found')) == []
    picture = task.get_by_role('img', name='manual.png')
    picture.scroll_into_view_if_needed()
    picture.evaluate('(img) => img.decode()')
    assert picture.evaluate('(img) => img.naturalWidth') > 0
    page.screenshot(path=str(out / 'timeline-task-history.png'))
    search.fill('')
    expect(report).to_be_visible()
    expect(task).to_have_count(0)
    return route, report


def sticking_out(node):
    """Texts of the visible parts that leave the box of ``node`` sideways."""
    return node.evaluate("""node => {
        const box = node.getBoundingClientRect();
        return [...node.querySelectorAll('*')].filter(part => {
            const r = part.getBoundingClientRect();
            return r.width && r.height && (r.left < box.left - 1 || r.right > box.right + 1);
        }).map(part => part.textContent.slice(0, 40));
    }""")


def check_path(page, companion, route, report, out):
    """«Путь»: the tasks are on their stages; the owner moves one from the list and from its own page."""
    first, second, third = route['stages'][:3]
    detail = page.locator('#cx-detail')
    # A stage named in the journal opens on «Путь».
    report.get_by_role('button', name=first['title'], exact=True).click()
    path = page.get_by_role('tabpanel', name=re.compile('Путь')).get_by_role('region', name='Путь проекта')

    def stage(item):
        return path.get_by_role('region', name=f"Этап «{item['title']}»")

    def stop(item):
        return path.locator(f'.rt-btn[data-stage="{item["id"]}"]')

    row = re.compile('Проверить экран')
    expect(stage(first).get_by_role('button', name=row)).to_be_visible()
    # T1 got new results after its acceptance and nobody named its stage: it stands on the current one.
    expect(stop(first)).to_contain_text('2\u00a0задачи')
    stage(first).get_by_role('button', name='Разложить по этапам', exact=True).click()
    sheet = path.get_by_role('region', name='Разложить задачи по этапам')
    save = sheet.get_by_role('button', name='Сохранить', exact=True)
    expect(save).to_be_disabled()  # nothing is changed yet
    chosen = sheet.get_by_role('combobox', name=re.compile('Этап задачи .*Проверить экран'))
    expect(chosen).to_have_value(first['id'])
    chosen.select_option(second['id'])
    # What was chosen and not saved is kept while the list is closed.
    sheet.get_by_role('button', name='Закрыть', exact=True).click()
    expect(stage(first).get_by_role('button', name='Разложить по этапам', exact=True)).to_be_focused()
    page.keyboard.press('Enter')
    expect(chosen).to_have_value(second['id'])
    save.click()
    expect(sheet).to_have_count(0)
    expect(stop(first)).to_contain_text('1\u00a0задача')
    expect(stop(second)).to_contain_text('1\u00a0задача')
    stop(second).click()
    original = page.viewport_size
    try:
        for width in (390, 600, 820, 1100, 1440, 1920):
            page.set_viewport_size({'width': width, 'height': 900})
            page.evaluate('new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
            assert sticking_out(path) == [], width
            if width in (390, 1440):
                path.screenshot(path=str(out / f'path-{width}.png'))
    finally:
        page.set_viewport_size(original)
    # A report on a stage is being written while the task is moved on its own page: the text stays.
    stop(first).click()
    stage(first).get_by_role('button', name='Делаю сам', exact=True).click()
    stage(first).get_by_role('button', name='Ручная проверка', exact=True).click()
    report_text = stage(first).locator('textarea').first
    report_text.fill('Цель согласована')
    open_tab(page, 'tasks')
    detail.get_by_role('button', name=row).first.click()
    picker = detail.locator('.cx-task[data-task-id="T2"]').get_by_role('combobox', name='Этап задачи')
    expect(picker).to_have_value(second['id'])
    picker.select_option(third['id'])
    expect(picker).to_be_enabled()
    open_tab(page, 'overview')
    expect(stop(third)).to_contain_text('1\u00a0задача')
    expect(stop(second)).not_to_contain_text('задача')
    expect(report_text).to_have_value('Цель согласована')
    # An agent put T1 on a stage of its own. The owner names a stage for all: T1 stays where the list shows it,
    # and the page of a task that is already open says the new stage.
    place_tasks(companion, 'agent:tester', {'T1': first['id']})
    page.reload()
    open_project(page, 'product')
    open_tab(page, 'tasks')
    detail.get_by_role('button', name=re.compile('Проверить деталь')).first.click()
    first_picker = detail.locator('.cx-task[data-task-id="T1"]').get_by_role('combobox', name='Этап задачи')
    expect(first_picker).to_have_value(first['id'])
    open_tab(page, 'overview')
    stop(first).click()
    stage(first).get_by_role('button', name='Разложить по этапам', exact=True).click()
    sheet.get_by_role('combobox', name=re.compile('Этап раздела')).select_option(second['id'])
    sheet.get_by_role('combobox', name=re.compile('Этап задачи .*Проверить экран')).select_option('')
    save.click()
    expect(sheet).to_have_count(0)
    expect(stop(first)).to_contain_text('1\u00a0задача')
    expect(stop(second)).to_contain_text('1\u00a0задача')
    open_tab(page, 'tasks')
    detail.get_by_role('button', name=row).first.click()
    expect(picker.locator('option').first).to_have_text(f"как все: {second['title']}")
    picker.select_option(third['id'])
    expect(picker).to_be_enabled()
    page.reload()
    open_project(page, 'product')
    open_tab(page, 'overview')
    expect(stop(third)).to_contain_text('1\u00a0задача')
    events = [json.loads(line) for line in (companion / 'events' / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
    placed = [e for e in events if e['kind'] == 'tasks_placed']
    assert [e['by'] for e in placed] == ['owner', 'owner', 'agent:tester', 'owner', 'owner'], placed
    assert placed[3]['tasks'] == {'T1': first['id'], 'T2': None}, placed[3]
    # Real accepted stage can be explicitly reopened through an owner form.
    # No new work or acceptance is invented by selecting the action.
    from buildbible.onboarding.route import route_state
    stop(first).click()
    panel=stage(first)
    panel.get_by_role('button',name='Сдать этап',exact=True).click()
    panel.get_by_placeholder('Что сделано на этапе, где результат, что ещё не проверено?').fill('Stage completed in browser')
    panel.locator('.cx-composer').get_by_role('button',name='Сдать этап',exact=True).click()
    panel.get_by_role('button',name='Принять',exact=True).click()
    panel.get_by_role('button',name='Принять этап',exact=True).click()
    expect(panel.get_by_role('button',name='Вернуть принятый этап',exact=True)).to_be_visible()
    previous=next(s for s in route_state(companion)['stages'] if s['id']==first['id'])
    assert previous['status']=='accepted'
    panel.get_by_role('button',name='Вернуть принятый этап',exact=True).click()
    panel.get_by_placeholder('Почему принятый этап нужно снова доработать').fill('New owner requirement for stage')
    assert next(s for s in route_state(companion)['stages'] if s['id']==first['id'])['status']=='accepted'
    panel.get_by_role('button',name='Подтвердить возврат этапа',exact=True).click()
    expect(panel.get_by_role('button',name='Сдать этап',exact=True)).to_be_visible()
    returned=next(s for s in route_state(companion)['stages'] if s['id']==first['id'])
    assert returned['status']=='in_work' and returned['work']['result']['id']==previous['work']['result']['id']



def check_mobile_navigation(page):
    open_project(page, 'product')
    project = page.locator('.pj')
    tabs, sections = project.locator('.pj-tabs'), project.get_by_role('navigation', name='Разделы проекта')
    selector = project.get_by_role('combobox', name='Раздел проекта')
    expect(sections).to_be_visible()
    expect(tabs.locator('.pj-tab-stub')).not_to_have_count(0)  # the sketches of future tabs have been read
    expected = tabs.locator('.pj-tab').evaluate_all('(buttons) => buttons.map(button => button.dataset.tab)')
    # The list of the phone holds every tab of every section, and nothing else.
    listed = project.locator('.pj-section-picker option').evaluate_all('(all) => all.map(one => one.value)')
    assert sorted(listed) == sorted(expected), (listed, expected)
    expect(selector).to_be_hidden()
    original = page.viewport_size
    try:
        for width in (360, 390):
            page.set_viewport_size({'width': width, 'height': 780})
            expect(selector).to_be_visible()
            expect(tabs).to_be_hidden()
            expect(sections).to_be_hidden()
            for name in expected:
                selector.select_option(name)
                expect(project.locator(f'[data-panel="{name}"]')).to_be_visible()
                expect(project.get_by_role('tabpanel')).to_have_count(1)
            selector.select_option('tasks')
            task = project.locator('.cx-task[data-task-id="T2"]')
            if not task.is_visible():
                project.get_by_role('button', name=re.compile('Проверить экран')).click()
            expect(task).to_be_visible()
            assert selector.bounding_box()['height'] >= 44
            menu = page.locator('#nav-toggle')
            menu.click()
            expect(menu).to_have_attribute('aria-expanded', 'true')
            page.evaluate("""document.dispatchEvent(new CustomEvent('bb:open-project', {detail: 'product'}))""")
            expect(menu).to_have_attribute('aria-expanded', 'true')
            assert page.locator('.nav-legacy > summary').bounding_box()['height'] >= 44
            menu.press('Escape')
            expect(menu).to_be_focused()
            menu.click()
            page.locator('#studio-nav [data-view="catalog"]').click()
            expect(page.locator('#view-catalog')).to_be_visible()
            expect(menu).to_have_attribute('aria-expanded', 'false')
            menu.click()
            open_project(page, 'product')
            expect(selector).to_have_value('tasks')
    finally:
        page.set_viewport_size(original)
    expect(tabs.get_by_role('tab', selected=True)).to_have_attribute('data-tab', 'tasks')


def main() -> int:
    for key in list(os.environ):
        if key.endswith('API_KEY'):
            os.environ.pop(key)
    out = Path(os.environ.get('BB_E2E_OUT', str(ROOT / 'artifacts' / 'manual-mode')))
    out.mkdir(parents=True, exist_ok=True)
    checks, details = {}, {}
    errors, external = [], []
    real_connect = socket.socket.connect

    def local_only(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ('127.0.0.1', '::1'):
            external.append('server:' + str(address))
            raise OSError('External network disabled for human-only scenario')
        return real_connect(sock, address)

    with tempfile.TemporaryDirectory(prefix='bb-human-e2e-') as temp:
        temp = Path(temp)
        # The project page reads agent client settings (the «Инструменты» section): an empty home, not the real one.
        os.environ['BUILDBIBLE_AGENT_HOME'] = str(temp / 'agent-home')
        # No real agent clients either: an empty folder as the only place `claude`/`codex` are looked up.
        (temp / 'no-clients').mkdir()
        os.environ['BUILDBIBLE_CLIENT_BIN_DIR'] = str(temp / 'no-clients')
        os.environ['CODEX_HOME'] = str(temp / 'agent-home' / '.codex')
        product = temp / 'product'
        product.mkdir()
        (product / 'TASKS.md').write_text('- [ ] **T1 Проверить деталь.**\n- [ ] **T2 Проверить экран.**\n',
                                         encoding='utf-8')
        (product / 'AGENTS.md').write_text('Queue: `TASKS.md`.\n', encoding='utf-8')
        (product / 'part.txt').write_text('reference\n', encoding='utf-8')
        questions = [
            {'id': 'now', 'title': 'Выбрать цвет', 'status': 'open'},
            {'id': 'bug', 'title': 'Исправить отступ', 'kind': 'issue', 'status': 'open'},
            {'id': 'past', 'title': 'Прежняя формулировка', 'status': 'open', 'answer': 'Бирюзовый'},
            {'id': 'wait', 'title': 'Другая глава', 'status': 'open'},
            {'id': 'done', 'title': 'Решено', 'status': 'closed', 'answer': 'Да'},
        ]
        (product / 'questions.json').write_text(json.dumps(questions), encoding='utf-8')
        for args in (['init', '-q'], ['add', '-A'], ['commit', '-qm', 'start']):
            subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.invalid', *args],
                           cwd=product, check=True, capture_output=True)
        before = snapshot(product)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        socket.socket.connect = local_only
        server = None
        thread = None
        try:
            app = create_app(temp / 'buildbible.db')  # tools discover this registry in the app state directory
            server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.1)
            if not server.started:
                raise RuntimeError('Test server did not start')
            login = base + '/auth/bootstrap?code=' + app.state.session_mgr.issue_bootstrap_code()
            with sync_playwright() as playwright:
                launch = {'args': ['--disable-background-networking']}
                if os.environ.get('BUILDBIBLE_CHROMIUM'):
                    launch['executable_path'] = os.environ['BUILDBIBLE_CHROMIUM']
                browser = playwright.chromium.launch(**launch)
                context = browser.new_context(service_workers='block', viewport={'width': 1440, 'height': 1100})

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
                page.goto(login)
                open_places(page)
                # «Добавить проекты»: the project folder becomes a place, then it is ticked and connected.
                page.get_by_label('Путь к месту с проектами', exact=True).fill(str(product))
                page.get_by_role('button', name='Добавить', exact=True).click()
                page.locator('#cx-depot .cx-depot-row').filter(has=page.get_by_text(product.name, exact=True)).get_by_role('checkbox').check()
                page.locator('#cx-depot .cx-depot-go').click()
                expect(page.locator('#nav-projects .nav-project')).to_have_count(1)
                # Without a folder of projects the companion lies beside the project.
                companion = Path(context.request.get(base + '/api/connected').json()[0]['companion'])
                check_capabilities(page, out)
                checks["capability_library_owner_workflow"] = True
                check_question_filters(page, companion, out)
                checks['question_filters_and_answer_reload'] = True
                # The project page is in sections; tasks live on their own tab.
                open_tab(page, 'tasks')
                task = page.locator('.cx-task[data-task-id="T1"]')
                expect(task).to_be_visible()
                checks['project_connected_without_agent'] = True
                task.get_by_role('button', name='Делаю сам', exact=True).click()
                expect(task).to_contain_text('делаете вы')
                task.get_by_role('button', name='Записать проверку', exact=True).click()
                task.get_by_label('Описание ручной работы').fill('Размеры проверены человеком; <script>window.__pwned=1</script>')
                task.get_by_label('Ссылка на результат или доказательство').fill('https://example.invalid/manual-photo')
                task.get_by_role('button', name='Сохранить ручную проверку', exact=True).click()
                expect(task).to_contain_text('проверено руками 1')
                checks['manual_evidence_via_ui'] = True
                task.get_by_role('button', name='Сдать с описанием', exact=True).click()
                task.get_by_label('Описание ручной работы').fill('Сделано вручную. Автотесты не запускались.')
                task.get_by_role('button', name='Сдать мой результат', exact=True).click()
                expect(task).to_contain_text('ждёт вашей приёмки')
                # The main page: the result is opened over it and returned from there, and the screen says what was done.
                page.locator('.nav-item[data-view="attention"]').click()
                page.locator('#home .hm-w').filter(has_text='Проверить деталь').locator('.hm-w-title').click()
                decide = page.locator('#attention-body .at-decide')
                expect(decide).to_contain_text('Сделано вручную. Автотесты не запускались.')
                decide.get_by_role('button', name='На доработку', exact=True).click()
                expect(decide).to_contain_text('Напишите, что доделать')
                decide.get_by_label('Замечание').fill('Нужна фотография размеров')
                decide.get_by_role('button', name='На доработку', exact=True).click()
                expect(page.locator('#attention-body .at-done')).to_contain_text('Возвращено на доработку: Проверить деталь')
                expect(page.locator('#attention-body .at-q').filter(has_text='Проверить деталь')).to_have_count(0)
                checks['decision_in_waiting_queue'] = True
                open_project(page, 'product', 'tasks')
                task.get_by_role('button', name='Сдать с описанием', exact=True).click()
                task.get_by_label('Описание ручной работы').fill('Сделано вручную. Автотесты не запускались.')
                task.get_by_role('button', name='Сдать мой результат', exact=True).click()
                # The first screen names what waits for the owner and leads to it.
                open_tab(page, 'now')
                page.locator('.nw-you .nw-row').filter(has_text='Проверить деталь').locator('.nw-go').click()
                expect(task).to_be_visible()
                expect(task).to_contain_text('проверки на этом состоянии кода не запускались')
                checks['human_result_not_fake_automated_success'] = True
                expect(task).to_contain_text('Попытка 2')
                task.get_by_label('Замечание').fill('Принимаю результат личной проверки')
                # The tick «also mark it done in the file» is his choice: without it no file of the project changes.
                task.get_by_role('checkbox', name=re.compile('отметить задачу сделанной')).uncheck()
                task.get_by_role('button', name='Принять', exact=True).click()
                open_task(page, 'T1')
                expect(task).to_contain_text('Вы приняли')
                checks['explicit_owner_acceptance'] = True
                page.reload()
                open_project(page, 'product')
                open_task(page, 'T1')
                expect(task).to_contain_text('Вы приняли')
                checks['browser_reload_preserves_result'] = True
                state = page.evaluate("fetch('/api/connected/product').then(r => r.json())")
                checks['same_journal_and_verdict'] = state['work']['T1']['verdict'] == 'not_checked' and state['work']['T1']['checks_on_result'] == 0
                checks['no_agent_installed'] = state['agents'] == []
                updates = pending(companion, 'resumed')
                checks['returning_agent_gets_human_changes'] = any(e['kind'] == 'result' and e['by'] == 'owner' for e in updates)
                ack(companion, 'resumed', [e['id'] for e in updates], 'acknowledged')
                checks['ack_does_not_repeat_human_changes'] = not pending(companion, 'resumed')
                checks['no_script_from_manual_text'] = page.evaluate('window.__pwned || 0') == 0
                page.screenshot(path=str(out / 'human-workflow.png'), full_page=True)
                check_project_wizard(page, temp, companion, out)
                checks['wizard_new_and_existing_via_ui'] = True
                route, report = check_timeline(page, companion, out)
                checks['timeline_task_history_and_real_preview'] = True
                check_path(page, companion, route, report, out)
                checks['path_shows_and_moves_tasks'] = True
                checks['accepted_stage_explicit_return'] = True
                check_mobile_navigation(page)
                checks['mobile_project_and_studio_navigation'] = True
                checks['project_files_unchanged'] = snapshot(product) == before
                checks['no_browser_errors'] = not errors
                checks['no_external_requests'] = not external
                browser.close()
        except Exception as exc:
            checks['workflow_completed'] = False
            details['error'] = str(exc) or traceback.format_exc()[-600:]
        finally:
            if server:
                server.should_exit = True
            if thread:
                thread.join(timeout=10)
            socket.socket.connect = real_connect
    details.update(browser_errors=errors, external_requests=external)
    report = {'checks': checks, 'details': details}
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if checks and all(checks.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
