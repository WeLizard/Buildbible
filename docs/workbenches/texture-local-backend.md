# BB-51: локальная текстурная операция и сменяемые модели

Кодовый участок GPT-6 по разделению с Claude в PR #24. **Реальный PNG-backend и реальные HTTP-адаптеры, не готовая 3D-мастерская.** UI/кисть, asset resolver, общий job journal, idempotency и apply/CAS/undo — участок Claude. Здесь нет своего job-store и записи мастера. Полные BB-50/51 этим срезом не закрываются; музыка, VFX, персонаж и комплектация сохраняются.

## Общий шов для сервиса мастерских

```python
from buildbible.extensions.texture_workbench import render_preview, render_model_preview

preview = render_preview(source_snapshot, mask_snapshot,
    operation="fill", parameters={"color": [40, 140, 190], "opacity": 255},
    expected_source_sha256=job_source_sha)

# Только после проверки прав и выбора доверенного backend_id:
preview = render_model_preview(source_snapshot, mask_snapshot,
    config=owner_backend_binding, prompt="Исправь выделенную область",
    expected_source_sha256=job_source_sha,
    allow_model_request=True, allow_remote=False,
    on_prepared=persist_intent, on_submitted=persist_comfy_ticket)
# preview.png + preview.receipt сохраняются общим job-сервисом.
```

В транспорт поступают asset IDs и ревизии, не произвольные пути. Сервер разрешает их и передаёт bytes. Ожидаемый SHA проверяет переданный snapshot, **не заменяет CAS при apply**: мастер мог измениться позже. Проверять current revision/generation и права необходимо в jobs.py в момент применения. После undo A→B→A одного content SHA недостаточно, чтобы отличить старую попытку.

## Обычная локальная обработка

`source`: статический PNG 8-bit RGB/RGBA; `mask`: PNG 8-bit L того же размера. `fill` принимает RGB, `patch` — PNG той же площади, `blur` — конечный радиус 0..64 px. У всех `opacity` целое 0..255. Неизвестные поля, silent resize, палитровые/16-bit/APNG входы и EXIF-поворот не поддерживаются.

Белое в маске = редактировать; мягкая маска задаёт степень смешивания. Alpha патча умножает mask, но **не заменяет alpha исходника**. Blur читает соседние пиксели, изменяет только выбранные; использует premultiplied alpha, чтобы скрытый RGB не загрязнял край. Нулевой радиус, пустая маска и нулевая opacity возвращают исходные байты без новой ревизии.

Все пиксели вне effective mask сохраняются после декодирования; source alpha — во всём изображении. Receipt считает changed/outside-mask pixels по всем каналам и содержит input/output SHA, Pillow version и параметры. PNG-контейнер/сжатие могут измениться; это не побайтовая идентичность целого файла. RGB смешивается в stored-channel encoding, **не linear-light и не специальная normal-map математика**. HDR/CICP требует явной конверсии.

Source ICC/sRGB/gAMA/cHRM сохраняются при обычной правке. Текст/EXIF и неизвестные ancillary chunks удаляются до обработки; значения приватных полей в receipt не копируются. No-op возвращает исходный файл с прежними metadata: очистка приватного — другая операция.

До декодирования: PNG signature, CRC/bounds/IHDR/IEND; ≤64 MiB на input, ≤16 777 216 pixels, сторона ≤8192, ≤4096 chunks. Распакованный ICC ≤1 MiB; compressed text не передаётся декодеру. Это ограничение ресурсов, **не OS sandbox**; общий планировщик ограничивает CPU/RAM и конкурентность.

## Локальные и API-модели подключаются сразу

### ComfyUI

Только loopback: `GET /object_info` → два `POST /upload/image` → `POST /prompt` → `GET /history/{prompt_id}` → `GET /view`. Workflow берётся из явно разрешённой конфигурации, source/mask/prompt/output_node связаны конкретными ID. Маска L: белое означает edit, `LoadImageMask` должен читать канал `red`, не alpha. Шаблон в `examples/texture-workbench/comfy-owner-template.json` требует **замены checkpoint на реально установленный совместимый файл**. Это не загруженные веса и не проверка качества generation.

### Images-edit API

Реальный multipart `POST /images/edits`: конкретный `model`, `image`, `mask`, `prompt`, `n=1`, `output_format=png`. Локальный совместимый сервер поддерживается; внешний требует HTTPS и отдельного `allow_remote=True`. Ответ — ровно один `data[0].b64_json`; URL ответа не скачивается, redirect не выполняется. Совместимость с `/chat/completions` сама по себе **не** означает поддержку изображений. Другой протокол требует адаптера, не фиктивного fallback.

В API-маске прозрачное = edit; адаптер преобразует нашу L-mask сам. На финальном PNG **локальный композитор** вновь применяет исходную мягкую маску и alpha, даже если модель перерисовала всё. Alpha генерации отбрасывается. Размер кандидата обязан совпасть — без тихого масштабирования. Это не 3D/UV projection.

Для model path v1 допустимы untagged/sRGB RGB/RGBA входы; ICC/gamma/HDR требуют явной конверсии. Приватные text/EXIF исходного PNG модели не отправляются. Но **вся картинка** передаётся разрешённому исполнителю: маска ограничивает запись, а не доступ модели к input. Loopback не гарантирует отсутствие сетевых действий внутри сторонних custom nodes.

## Доверие, секреты и повторы

Endpoint, model, workflow, API-key environment reference и разрешения — серверная конфигурация владельца. Пользовательская операция выбирает только `backend_id`, prompt и разрешённые параметры, а не URL/key/код. Python-флаги `allow_*` — не auth-система: их выставляет доверенный сервис после проверки прав. Ключи, server error body, приватный prompt и URL не выводятся в receipt. TLS проверяется, env-proxy и `.netrc` отключены. Шаблоны не активируются автоматически.

`probe_model_backend` проверяет доступность/metadata. `ready` означает лишь отсутствие найденного blocker; `generation_verified=false` явно сохраняется. Наличие узла/названия модели не означает реальную успешную генерацию.

`on_prepared(ticket)` вызывается до POST: общий сервис сохраняет intent. `on_submitted(ticket)` сохраняет принятый Comfy prompt ID перед ожиданием. Обрыв отправки = `submission_unknown`, **никакого автоматического POST retry**. Исключение содержит ticket и `remote_may_be_running`; их нужно сохранить в общем журнале, не превращать в ложную «отмену».

`resume_ticket` возобновляет только GET ранее принятого Comfy job; ticket привязан к binding/source/mask/prompt/opacity. Если после crash remote ID неизвестен — сверка с сервером, не новая отправка. Таймаут/`cancelled()` прекращают ожидание, **не вычисление сервера**; глобальный `/interrupt` не используется. In-flight images-edit без API восстановления тоже может остаться неопределённым. Конкурентные вызовы/общий job ID/сроки полномочий/применение — ответственность сервиса Claude.

## Воспроизведение

Необязательная зависимость: заранее разрешённая установка `pip install -e ".[test,workbench]"`. Без Pillow ядро и импорт расширения работают; вызов обработки сообщает о missing extra. Модели не скачиваются, облачный API в CI не вызывается.

```text
python -m pytest -q -p no:cacheprovider workbench_tests tests/test_texture_optional_import.py
python tools/workbench/texture_preview_demo.py --out artifacts/texture
python tools/workbench/model_preview.py --binding owner.json --probe
python tools/workbench/model_preview.py --binding owner.json --source source.png --mask mask.png --prompt "Исправь выделенное" --out NEW_FOLDER
```

Последняя команда без `--execute` — **только план**, без сети и файлов. Для внешнего API также нужен `--allow-remote` (может быть платный запрос). Генерация сохраняет preview/receipt/tickets только в новый каталог, не применяет мастер и не подменяет общий job-store. Шаблон API требует выбранный владельцем model ID и ключ в environment. Для типового Comfy latent workflow размеры должны поддерживаться моделью (обычно кратность 8); несовпавший output отвергается.

`workbench_tests/` отдельно от default testpaths: обычная установка BB не обязана иметь optional editor. Отдельный workflow **обязательно** запускает suite с extra на Ubuntu/Python3.10, Ubuntu/Python3.12 и Windows/Python3.12, без importorskip. Проверки используют настоящие HTTP multipart/JSON к loopback fixture server, не inference модели. Проверяются polarity, alpha, размер, resume без повторной отправки, callbacks, ошибки/секреты, no-op и CLI plan/execute. Синтетическая демонстрация выдаёт реальные fill/patch/blur PNG и receipts; никакие private assets не используются.

## Что ещё не выполнено

UI/кисть и общий jobs.py, idempotency/CAS/undo через них, 3D-проекция, roundtrip в движок, GPU smoke конкретных моделей и независимая приёмка. Отсутствие этих шагов не скрыто зелёными unit tests. Полная BB-51 остаётся открытой.

Официальные источники API, просмотренные 18.10.2026:
- https://docs.comfy.org/development/comfyui-server/comms_routes
- https://developers.openai.com/api/reference/resources/images/methods/edit
- https://pillow.readthedocs.io/en/stable/reference/Image.html
