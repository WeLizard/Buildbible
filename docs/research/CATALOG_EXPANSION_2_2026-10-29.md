# Вторая партия каталога BuildBible — 29.10.2026

В [стартовый каталог](../../catalog/starter.json) добавлены **17 кандидатов** для проверок программ, графики, речи, документов, электронных плат и записи демонстраций. Вместе с [первой партией](CATALOG_EXPANSION_2026-10-29.md) в каталоге **48 записей**.

Прежние 31 запись сохранены без изменений. Новых `install` в этой партии нет: остаются **9 рецептов подключения** — 6 MCP и 3 набора skills, содержащие **21 папку skills**. Добавление кандидата не выбирает его за пользователя и не запускает установку.

## Основание отбора и версии

На 29 октября прочитаны README, лицензии, манифесты и значимые участки исходного кода. Выбирались отдельные задачи, которые дополняют существующий каталог: доступность, нагрузка, секреты, UV, маски, речь, публикация и производство плат. Количество звёзд само по себе не служило основанием выбора.

Ссылки на GitHub закреплены полными SHA. Для **WhisperX выбран стабильный 3.8.6**, для **VTracer — стабильный CLI 0.6.4**. У VTracer на том же SHA Python-обёртка объявляет **0.6.10**: версии CLI и Python-пакета нельзя подставлять друг вместо друга. [WhisperX manifest](https://github.com/m-bain/whisperX/blob/3ccc17b8de34f305300f8a3fd3c9f76ba820c0d0/pyproject.toml) · [VTracer CLI](https://github.com/visioncortex/vtracer/blob/725adf536483e4fa19b2f777bf09fcd7b5105aa8/cmdapp/Cargo.toml) · [Python-обёртка](https://github.com/visioncortex/vtracer/blob/725adf536483e4fa19b2f777bf09fcd7b5105aa8/cmdapp/pyproject.toml)

Остальные записи фиксируют прочитанное состояние репозитория, включая давно доступные xatlas и SAM 2. Это не утверждение, что каждый инструмент выпущен недавно или что SHA совпадает с установленным бинарным пакетом. Веса моделей, базы уязвимостей, внешние ресурсы и транзитивные зависимости требуют собственного закрепления.

## Проверки программ и API

| Инструмент / первоисточник | Практическая задача | Ручная подготовка | Лицензия кода |
|---|---|---|---|
| [axe-core][axe-core] | Правила доступности HTML: ARIA, подписи, структура; дополняет функциональные проверки браузера. | Браузер и тестовая обвязка; JSDOM покрывает не все правила. | [MPL-2.0][axe-core-lic] |
| [Grafana k6][k6] | Заданная нагрузка, задержки, ошибки и пороги для HTTP, WebSocket и gRPC. | Отдельная программа и согласованный сценарий; браузерному режиму нужен Chromium. | [AGPL-3.0][k6-lic] |
| [Gitleaks][gitleaks] | Поиск похожих на секреты значений в файлах и истории Git. | Явный корень, Git для истории, скрытие значений в отчётах. | [MIT][gitleaks-lic] |
| [Trivy][trivy] | Известные уязвимости зависимостей и образов, инфраструктурные настройки и SBOM. | Выбранная цель, базы, кэш и настройки сети. | [Apache-2.0][trivy-lic] |
| [Schemathesis][schemathesis] | Граничные запросы и последовательности операций из OpenAPI/GraphQL. | Python 3.11+, тестовый сервер, схема и права. | [MIT][schemathesis-lic] |
| [Bruno][bruno] | Ручное исследование API и коллекции запросов в обычных файлах; повторный запуск через CLI. | GUI или отдельный Node.js CLI, коллекция и окружение. | [MIT открытого кода][bruno-lic] |

Semgrep проверяет конструкции кода; Gitleaks — возможные секреты, Trivy — компоненты и известные проблемы поставки. Bruno помогает человеку составить сценарий, Schemathesis исследует границы контракта, k6 проверяет поведение под нагрузкой. Подключение одного не заменяет остальные задачи.

Отсутствие находок не подтверждает полную безопасность или доступность. У axe-core остаются случаи для ручной проверки; клавиатурные сценарии и смысл интерфейса требуют оценки человеком. Gitleaks работает по правилам, не отзывает найденные ключи; автор объявил набор функций завершённым и оставил дальнейшие выпуски для исправлений безопасности. [axe-core][axe-core] · [Gitleaks][gitleaks]

## Графика, геометрия и речь

| Инструмент / первоисточник | Практическая задача | Ручная подготовка | Лицензия кода |
|---|---|---|---|
| [Material Maker][material-maker] | Процедурные PBR-материалы, кисти, рисование по модели и экспорт карт. | Графическая среда и профиль экспорта; исходный проект использует Godot 4.7. | [MIT][material-maker-lic] |
| [xatlas][xatlas] | UV-развёртка и упаковка островов для запекания и текстур. | Библиотека C++11; viewer и примеры собираются отдельно. | [MIT][xatlas-lic] |
| [Open3D][open3d] | Облака точек, нормали, плоскости, фильтрация и упрощение мешей. | Python-путь: Python 3.10–3.14; также есть самостоятельные C++/viewer-варианты. | [MIT][open3d-lic] |
| [SAM 2 / 2.1][sam2] | Маска по точкам или рамке и перенос выделения по кадрам видео. | Python 3.10+, PyTorch 2.5.1+, torchvision 0.20.1+, выбранные веса. | [Apache-2.0][sam2-lic] кода и официальных весов; сторонние части отдельно |
| [WhisperX 3.8.6][whisperx] | Расшифровка речи, таймкоды слов, субтитры и необязательное разделение говорящих. | Python 3.10–3.13, FFmpeg, модели; CPU доступен, CUDA настраивается отдельно. | [BSD-2-Clause][whisperx-lic]; модели отдельно |
| [VTracer 0.6.4][vtracer] | Цветной или чёрно-белый растр в SVG, настройка контуров и мелких пятен. | Готовый CLI либо сборка Rust; явные вход и выход. | [MIT в LICENSE][vtracer-lic]; Cargo допускает MIT OR Apache-2.0 |

Material Maker добавляет процедурную подготовку материала к работе в Krita/ComfyUI; xatlas — отдельный UV-этап перед запеканием; Open3D — обработку геометрии и сканов. SAM 2 готовит маски, а VTracer — векторные контуры. WhisperX дополняет генерацию и монтаж аудио расшифровкой и таймкодами.

SAM 2 выдаёт сегментационные маски: точность тонких и полупрозрачных границ не гарантируется. VTracer не восстанавливает CAD-параметры и редактируемый текст; в выбранной стабильной версии возможны швы cutout и влияние JPEG-шума. Эти ограничения не исправляются самим наличием записи в каталоге. [SAM 2][sam2] · [VTracer][vtracer]

### UV и сохранение атрибутов

xatlas создаёт дополнительные вершины на UV-швах. Поле `Vertex.xref` сопоставляет выходную вершину входной; поэтому перенос весов, морфов и других атрибутов должен быть частью интеграции и последующей проверки. Это вывод из структуры результата, а не обещание автоматического сохранения рига. UV в API заданы в масштабе атласа, а не нормализованы. [Контракт xatlas](https://github.com/jpcy/xatlas/blob/f700c7790aaa030e794b52ba7791a05c085faf0c/source/xatlas/xatlas.h)

Пример xatlas сохраняет результаты в текущую папку и не переносит материалы OBJ. Развёртку и упрощение Open3D выполнять на разрешённой рабочей копии; при правке только текстуры пересоздавать UV автоматически нельзя. [Пример xatlas](https://github.com/jpcy/xatlas/blob/f700c7790aaa030e794b52ba7791a05c085faf0c/source/examples/example.cpp) · [Операции с мешем Open3D](https://github.com/isl-org/Open3D/blob/b6c5e196384ad71e75b6e6f9c5da22d046221f1d/docs/jupyter/geometry/mesh.ipynb)

## Документы, схемы, электроника и захват

| Инструмент / первоисточник | Практическая задача | Ручная подготовка | Лицензия кода |
|---|---|---|---|
| [Pandoc][pandoc] | Публикация DOCX, HTML, EPUB, PDF и презентаций из структурированного текста; шаблоны и библиография. | Pandoc; для PDF отдельный движок и его зависимости. | [GPL-2.0-or-later][pandoc-lic] |
| [Mermaid CLI][mermaid-cli] | Экспорт текстовых диаграмм и блоков Markdown в SVG, PNG и PDF. | Node.js ≥22.13.0 на pin, Puppeteer и совместимый браузер. | [MIT][mermaid-cli-lic] |
| [KiCad CLI][kicad-cli] | ERC/DRC, BOM, Gerber, сверловка, чертежи и 3D-экспорт платы. | KiCad с `kicad-cli` и библиотеки выбранного проекта. | [GPL-3.0-or-later][kicad-cli-lic], сторонние части отдельно |
| [OBS WebSocket][obs-websocket] | Сцены, запись, источники и снимки OBS Studio через API. | Запущенный OBS, включённый WebSocket-сервер, пароль и клиент протокола. | [GPL-2.0-or-later][obs-websocket-lic] |
| [draw.io MCP][drawio-mcp] | Редактируемые схемы из XML, Mermaid и CSV, фигуры и страницы локального файла. | Node.js 18+, редактор, права на файлы и настройки сети. | [Apache-2.0][drawio-mcp-lic]; libavoid — LGPL-2.1 |

Pandoc оформляет публикацию после извлечения материала Docling/MarkItDown. Mermaid CLI подходит для текстовых исходников схем, draw.io — для графического редактирования. KiCad покрывает электронику, OBS — захват до обработки записи в FFmpeg.

## Почему подключение остаётся ручным

Для обычных CLI, библиотек и GUI-программ нужно выбрать способ установки, окружение, входы, выходы и проверяемый сценарий. Подключение к MCP требуется только инструментам с соответствующим сервером. Наличие `python3` или `node` в проверке требований ещё не подтверждает нужную версию, драйвер, модель или установленный GUI.


Локальный `@drawio/mcp` запускает stdio-сервер, открывает системный браузер и возвращает URL. Диаграмма передаётся браузерному редактору через fragment `#R` или `#create`, который не входит в первоначальный HTTP-запрос. Последующие сетевые действия редактора отдельно не проверялись. Удалённый MCP App — другой способ подключения. `set_page` изменяет локальный файл. [Код tool-server](https://github.com/jgraph/drawio-mcp/blob/1feb159ae0b1d047d2a2a4c874afef10c0072a8d/mcp-tool-server/src/index.js)

draw.io также отправляет поисковую строку сервису иконок и получает дополнительные компоненты с CDN. Routing-код затем исполняется локально; фиксированный npm-пакет не закрепляет этот внешний JavaScript. Самостоятельное размещение редактора не отключает автоматически все такие обращения. [Поиск иконок](https://github.com/jgraph/drawio-mcp/blob/1feb159ae0b1d047d2a2a4c874afef10c0072a8d/shared/icon-search.js) · [CDN-кэш](https://github.com/jgraph/drawio-mcp/blob/1feb159ae0b1d047d2a2a4c874afef10c0072a8d/mcp-tool-server/src/cdn-cache.js) · [Загрузка routing-кода](https://github.com/jgraph/drawio-mcp/blob/1feb159ae0b1d047d2a2a4c874afef10c0072a8d/mcp-tool-server/src/libavoid-pass.js)

## Данные, телеметрия и условия моделей

`data_leaves_machine` читается вместе с `notes`. Значение `false` описывает выбранную локальную обработку, не гарантирует отсутствие загрузок и сети у всех режимов. Значение `true` может обозначать запрос к тестовому API, метрики или выбранный облачный сервис; это не утверждение, что все исходные файлы отправляются наружу. Передача результата AI-клиентом — отдельный канал.

| Кандидат | Подтверждённые условия сети |
|---|---|
| k6 | Статистика использования включена по умолчанию; отключение — `K6_NO_USAGE_REPORT=true` или `--no-usage-report`. Тестовые запросы и Grafana Cloud настраиваются отдельно. [Код конфигурации](https://github.com/grafana/k6/blob/006583cf0feebccbb106a05ef3ea705759b4be00/internal/cmd/config.go) |
| Trivy | Телеметрия отключается `--disable-telemetry`, проверка версии — `--skip-version-check`. `--offline-scan` не выключает загрузку всех баз, правил и удалённых ресурсов. [Условия офлайн-работы](https://github.com/aquasecurity/trivy/blob/4cdb2db63d52cfb5f6c9199e2d08196f2bb9dc77/docs/guide/advanced/air-gap.md) |
| Bruno | Коллекции локальные; GUI имеет счётчик с анонимным ID, ОС и версией при наличии PostHog-ключа в сборке. Это условие исходного кода, а не проверка каждого дистрибутива. [Telemetry hook](https://github.com/usebruno/bruno/blob/03010f11a3274be9117b8f2922442df280a5c674/packages/bruno-app/src/providers/App/useTelemetry.js) |
| WhisperX | В lock выбранного 3.8.6 находится pyannote 4.0.4 с включёнными метриками; отключение — `PYANNOTE_METRICS_ENABLED=0`. Это метаданные использования, не доказательство загрузки исходного аудио. [Lock](https://github.com/m-bain/whisperX/blob/3ccc17b8de34f305300f8a3fd3c9f76ba820c0d0/uv.lock) · [Defaults](https://github.com/pyannote/pyannote-audio/blob/78c0d16a5f558adb1024d112e6857b3204b450b3/src/pyannote/audio/telemetry/config.yaml) · [Обработка настройки](https://github.com/pyannote/pyannote-audio/blob/78c0d16a5f558adb1024d112e6857b3204b450b3/src/pyannote/audio/telemetry/metrics.py) |

У WhisperX диаризация включается отдельно; выбранная модель community-1 требует принятия условий Hugging Face и токена, её лицензия — CC-BY-4.0. Обычная расшифровка не требует включать диаризацию. Лицензии моделей распознавания и выравнивания рассматриваются отдельно от BSD-лицензии обёртки. [Настройка WhisperX][whisperx] · [Карточка community-1](https://huggingface.co/pyannote/speaker-diarization-community-1)

MIT Material Maker не задаёт условия всех материалов онлайн-библиотеки. У draw.io — зависимость libavoid под LGPL. В VTracer файл LICENSE содержит MIT, а Cargo-манифест предлагает MIT OR Apache-2.0. Это сведения первоисточников, без вывода о совместимости любой будущей сборки. [Zotero manifest](https://github.com/54yyyu/zotero-mcp/blob/eb016b1b746d183d19ba746249262cd0395f926c/pyproject.toml) · [Zotero Agent](https://github.com/54yyyu/zotero-mcp/blob/eb016b1b746d183d19ba746249262cd0395f926c/plugin/LICENSE) · [libavoid](https://github.com/jgraph/drawio-mcp/blob/1feb159ae0b1d047d2a2a4c874afef10c0072a8d/mcp-tool-server/vendor/libavoid/LICENSE) · [Материалы](https://github.com/RodZill4/material-maker/blob/7d6daae3c74c09720afe4138ce09699ab3591ce1/material_maker/doc/user_interface_sharing.rst)

У SAM 2 Apache-2.0 кода и официальных весов не отменяет отдельные условия сторонних компонентов: cc_torch указан под BSD-3-Clause. [Уведомление cc_torch](https://github.com/facebookresearch/sam2/blob/2b90b9f5ceec907a1c18123530e92e794ad901a4/LICENSE_cctorch)

Для SAM 2 и WhisperX не установлен универсальный минимум RAM/VRAM: он зависит от модели, длины материала и режима. Загрузка весов и последующая локальная обработка — разные действия; source SHA не закрепляет байты весов.

## Права, исходники и результаты

k6, Schemathesis и Bruno отправляют реальные запросы. До запуска выбираются разрешённый тестовый сервер, авторизация и бюджет нагрузки; сценарии могут создавать, менять и удалять данные. Отчёт Schemathesis может сохранять тела ответов как получены, даже если отдельные чувствительные поля маскируются. [Schemathesis][schemathesis] · [Условия отчёта](https://github.com/schemathesis/schemathesis/blob/4d42b2069b5ec7f66c64fce988534fc425979039/docs/guides/html-report.md)

OBS WebSocket входит в OBS начиная с 28, но сервер нужно включить. В исходном конфиге авторизация включена, сервер выключен; клиент получает широкие команды управления, включая запись и трансляцию. Выбор источников, сетевого доступа, папки и права на начало записи остаётся явным. Это WebSocket API, не MCP. [Defaults OBS](https://github.com/obsproject/obs-websocket/blob/e28f84975984340e84fc4879cfc05741cc0afde1/src/Config.h) · [Протокол](https://github.com/obsproject/obs-websocket/blob/e28f84975984340e84fc4879cfc05741cc0afde1/docs/generated/protocol.md)

У KiCad ERC/DRC для проверки в CI нужен `--exit-code-violations`; отчёт сохраняется отдельно. `--save-board` и команды upgrade могут менять исходники. Для Pandoc `--sandbox` ограничивает основной конвертер, но не фильтры и PDF-движок. [DRC](https://github.com/KiCad/kicad-source-mirror/blob/cfe74e3b057f310fb82763483dbd637679fffff3/kicad/cli/command_pcb_drc.cpp) · [ERC](https://github.com/KiCad/kicad-source-mirror/blob/cfe74e3b057f310fb82763483dbd637679fffff3/kicad/cli/command_sch_erc.cpp) · [Pandoc manual](https://github.com/jgm/pandoc/blob/8605c4aa6eed29e4f9e47b104e9f5d6bbe55c79b/MANUAL.txt)

Отчёты, индексы, кэши, маски, субтитры, экспорт материалов и SVG направляются в служебную область вне подключённых продуктов. Для Gitleaks включается `--redact=100`, затем проверяется сам отчёт перед передачей. Преобразование меша, UV, схемы или библиотеки выполняется только в разрешённой рабочей копии. [Параметры Gitleaks](https://github.com/gitleaks/gitleaks/blob/5f6ec56cfa6f8c67648d863582c7ae2f206d5c1c/cmd/root.go)

## Граница результата

Эта партия расширяет данные каталога и сопровождающее описание. Внешние инструменты, модели и MCP-клиенты не устанавливались и не запускались. Результаты проверок самого BuildBible приводятся в описании PR, а не подменяются проверкой документации.

Реальная совместимость клиента, качество масок и таймкодов, точность экспорта, фактический сетевой трафик, запуск и остановка процессов, переиспользование сессий и работа на разных ОС требуют отдельных проверок. Сведения каталога не заменяют приёмку результата владельцем.

## Закреплённые первоисточники

Название в каждой таблице ведёт к README на выбранном SHA, лицензия — к файлу той же ревизии. Дополнительные ссылки рядом с условиями указывают манифесты и исходники, по которым эти условия проверены.

[axe-core]: https://github.com/dequelabs/axe-core/blob/6b52b841461bd23345970b91ec75fdaff6bad31a/README.md
[axe-core-lic]: https://github.com/dequelabs/axe-core/blob/6b52b841461bd23345970b91ec75fdaff6bad31a/LICENSE
[k6]: https://github.com/grafana/k6/blob/006583cf0feebccbb106a05ef3ea705759b4be00/README.md
[k6-lic]: https://github.com/grafana/k6/blob/006583cf0feebccbb106a05ef3ea705759b4be00/LICENSE.md
[gitleaks]: https://github.com/gitleaks/gitleaks/blob/5f6ec56cfa6f8c67648d863582c7ae2f206d5c1c/README.md
[gitleaks-lic]: https://github.com/gitleaks/gitleaks/blob/5f6ec56cfa6f8c67648d863582c7ae2f206d5c1c/LICENSE
[trivy]: https://github.com/aquasecurity/trivy/blob/4cdb2db63d52cfb5f6c9199e2d08196f2bb9dc77/README.md
[trivy-lic]: https://github.com/aquasecurity/trivy/blob/4cdb2db63d52cfb5f6c9199e2d08196f2bb9dc77/LICENSE
[schemathesis]: https://github.com/schemathesis/schemathesis/blob/4d42b2069b5ec7f66c64fce988534fc425979039/README.md
[schemathesis-lic]: https://github.com/schemathesis/schemathesis/blob/4d42b2069b5ec7f66c64fce988534fc425979039/LICENSE
[bruno]: https://github.com/usebruno/bruno/blob/03010f11a3274be9117b8f2922442df280a5c674/readme.md
[bruno-lic]: https://github.com/usebruno/bruno/blob/03010f11a3274be9117b8f2922442df280a5c674/license.md
[material-maker]: https://github.com/RodZill4/material-maker/blob/7d6daae3c74c09720afe4138ce09699ab3591ce1/README.md
[material-maker-lic]: https://github.com/RodZill4/material-maker/blob/7d6daae3c74c09720afe4138ce09699ab3591ce1/LICENSE.md
[xatlas]: https://github.com/jpcy/xatlas/blob/f700c7790aaa030e794b52ba7791a05c085faf0c/README.md
[xatlas-lic]: https://github.com/jpcy/xatlas/blob/f700c7790aaa030e794b52ba7791a05c085faf0c/LICENSE
[open3d]: https://github.com/isl-org/Open3D/blob/b6c5e196384ad71e75b6e6f9c5da22d046221f1d/README.md
[open3d-lic]: https://github.com/isl-org/Open3D/blob/b6c5e196384ad71e75b6e6f9c5da22d046221f1d/LICENSE
[sam2]: https://github.com/facebookresearch/sam2/blob/2b90b9f5ceec907a1c18123530e92e794ad901a4/README.md
[sam2-lic]: https://github.com/facebookresearch/sam2/blob/2b90b9f5ceec907a1c18123530e92e794ad901a4/LICENSE
[whisperx]: https://github.com/m-bain/whisperX/blob/3ccc17b8de34f305300f8a3fd3c9f76ba820c0d0/README.md
[whisperx-lic]: https://github.com/m-bain/whisperX/blob/3ccc17b8de34f305300f8a3fd3c9f76ba820c0d0/LICENSE
[vtracer]: https://github.com/visioncortex/vtracer/blob/725adf536483e4fa19b2f777bf09fcd7b5105aa8/README.md
[vtracer-lic]: https://github.com/visioncortex/vtracer/blob/725adf536483e4fa19b2f777bf09fcd7b5105aa8/LICENSE
[pandoc]: https://github.com/jgm/pandoc/blob/8605c4aa6eed29e4f9e47b104e9f5d6bbe55c79b/README.md
[pandoc-lic]: https://github.com/jgm/pandoc/blob/8605c4aa6eed29e4f9e47b104e9f5d6bbe55c79b/COPYING.md
[mermaid-cli]: https://github.com/mermaid-js/mermaid-cli/blob/7998e38ef5986e301d7350e323cbc7d0bb2a9460/README.md
[mermaid-cli-lic]: https://github.com/mermaid-js/mermaid-cli/blob/7998e38ef5986e301d7350e323cbc7d0bb2a9460/LICENSE
[kicad-cli]: https://github.com/KiCad/kicad-source-mirror/blob/cfe74e3b057f310fb82763483dbd637679fffff3/README.md
[kicad-cli-lic]: https://github.com/KiCad/kicad-source-mirror/blob/cfe74e3b057f310fb82763483dbd637679fffff3/LICENSE
[obs-websocket]: https://github.com/obsproject/obs-websocket/blob/e28f84975984340e84fc4879cfc05741cc0afde1/README.md
[obs-websocket-lic]: https://github.com/obsproject/obs-websocket/blob/e28f84975984340e84fc4879cfc05741cc0afde1/LICENSE
[drawio-mcp]: https://github.com/jgraph/drawio-mcp/blob/1feb159ae0b1d047d2a2a4c874afef10c0072a8d/README.md
[drawio-mcp-lic]: https://github.com/jgraph/drawio-mcp/blob/1feb159ae0b1d047d2a2a4c874afef10c0072a8d/LICENSE
