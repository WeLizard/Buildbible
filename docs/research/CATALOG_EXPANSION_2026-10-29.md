# Расширение каталога BuildBible — 29.10.2026

В [стартовый каталог](../../catalog/starter.json) добавлены **19 инструментов** для разработки, документов, CAD, графики и звука. Всего — **31 запись**, **9 рецептов подключения**: 6 MCP и 3 набора skills. Рецепты skills содержат **21 папку**: 4 Anthropic, 15 Superpowers и 2 Vercel.

Изменение расширяет данные существующего каталога. Выбор инструмента, настройка клиента и разрешение на изменение файлов остаются отдельными действиями. Ядро BuildBible не получает сведений о конкретных продуктах или новую систему управления агентами.

## Что проверено

На 29 октября прочитаны README, лицензии и необходимые манифесты первоисточников. Новые записи закреплены полными SHA; прежние 12 записей перепроверены на существующих SHA. Ссылки на GitHub ниже ведут к этим версиям, а не к изменяемой ветке.

Для трёх новых MCP-рецептов отдельно подтверждена публикация точных версий: [Chrome DevTools 1.12.0 в npm](https://registry.npmjs.org/chrome-devtools-mcp/1.12.0), [Semgrep 1.182.0 в PyPI](https://pypi.org/pypi/semgrep/1.182.0/json), [FreeCAD MCP 0.1.28 в PyPI](https://pypi.org/pypi/freecad-mcp/0.1.28/json). Это проверка метаданных реестра, без установки пакетов.

SHA фиксирует прочитанный исходный код. Версия пакета фиксирует выбранную публикацию; их соответствие на уровне собранного артефакта не доказывалось. Веса моделей и транзитивные зависимости этими SHA не закрепляются.

## Разработка и браузер

| Инструмент / первоисточник | Практическая задача и отличие | Подключение | Лицензия кода |
|---|---|---|---|
| [Chrome DevTools MCP][chrome] | Профили производительности, сеть, консоль, память и доступность; дополняет сценарии Playwright диагностикой браузера. | Рецепт MCP; отдельно нужен Chrome. | [Apache-2.0][chrome-lic] |
| [Repomix][repomix] | Собирает выбранный код в компактный контекст, считает токены; подходит для обзора и передачи явно выбранного среза. | Ручной выбор корня и режима CLI/MCP. | [MIT][repomix-lic] |
| [Vercel React Skills][vercel] | Правила производительности React/Next.js и составных компонентов; помогают ревью интерфейсов. | Рецепт из двух папок skills. | [MIT в SKILL.md][vercel-lic] |
| [Semgrep CE / MCP][semgrep] | Проверяет код по правилам ошибок и уязвимостей; результаты требуют оценки в контексте программы. | Рецепт MCP; локальный CE доступен отдельно. | [LGPL-2.1-or-later][semgrep-lic] |
| [Ruff][ruff] | Линтер, форматтер и сортировка импортов Python для обычного цикла разработки. | Ручная установка программы. | [MIT][ruff-lic] |
| [ast-grep][ast] | Ищет синтаксические конструкции и выполняет заданные преобразования; полезен для миграций API. | Ручная установка программы. | [MIT][ast-lic] |

Repomix готовит переносимый срез кода; Graphify строит связи между символами; QMD ищет по выбранным документам. Это разные способы чтения материалов. Ни один индекс не заменяет канонический журнал решений BuildBible.

## Документы, поиск, данные и макеты

| Инструмент / первоисточник | Практическая задача и отличие | Подключение | Лицензия кода |
|---|---|---|---|
| [Docling][docling] | Разбирает документы с OCR, порядком чтения и таблицами; подходит для структурного извлечения PDF. | Вручную выбрать pipeline и модели. | [MIT][docling-lic] |
| [MarkItDown][mark] | Преобразует распространённые файлы в Markdown; базовая локальная конвертация обходится без LLM. | Ручная установка; MCP — отдельный пакет. | [MIT][mark-lic] |
| [QMD][qmd] | Поиск по локальным коллекциям: ключевые слова, при необходимости embeddings и rerank. | Вручную выбрать коллекции, индекс и режим запуска. | [MIT][qmd-lic] |
| [DuckDB][duckdb] | SQL-анализ CSV, JSON и Parquet без отдельного сервера БД; пригоден для отчётов и проверки данных. | CLI или библиотека, без MCP-рецепта. | [MIT][duckdb-lic] |
| [Graphify][graphify] | Граф структуры кода и связей для навигации и оценки затронутых частей. | Вручную выбрать входы, backend и каталог вывода. | [Apache-2.0][graphify-lic], [сохранены MIT-части](https://github.com/Graphify-Labs/graphify/blob/0a8cd4e1e342235fe53e881fb5d591bf0460071f/NOTICE) |
| [Penpot MCP][penpot] | Читает и изменяет слои, компоненты и токены макета; дополняет проверку уже работающей страницы. | HTTP-сервер и плагин в открытом файле Penpot. | [MPL-2.0][penpot-lic] |

Docling и MarkItDown покрывают разную глубину извлечения; QMD использует подготовленные материалы для поиска, DuckDB — для запросов к таблицам. Установка каждого инструмента не означает автоматическое создание такой цепочки.

## CAD, графика, видео и звук

| Инструмент / первоисточник | Практическая задача и отличие | Подключение | Лицензия кода |
|---|---|---|---|
| [FreeCAD MCP][freecad] | Управление документами FreeCAD, геометрией, снимками и FEM через агента. | Рецепт MCP плюс ручная установка дополнения в FreeCAD. | [MIT][freecad-lic] |
| [CadQuery][cadquery] | Повторяемое параметрическое CAD-моделирование из Python и экспорт инженерных форматов. | Отдельное окружение с OCP и зависимостями. | [Apache-2.0][cadquery-lic] |
| [Krita AI Diffusion][krita] | Дорисовка выделений и правка по референсам непосредственно на холсте Krita. | Krita 5.2+, плагин и локальный либо удалённый backend. | [GPL-3.0][krita-lic] |
| [ACE-Step 1.5][ace] | Генерация музыки и вокала, варианты и изменение участка аудио. | Ручной выбор модели, весов и окружения. | [MIT][ace-lic] |
| [glTF Transform][gltf] | Проверка и оптимизация GLB/glTF, геометрии, текстур и анимаций перед использованием ассета. | CLI или библиотека; Node.js 20+ для выбранного CLI. | [MIT][gltf-lic] |
| [Audio Separator][audio] | Разделяет существующую запись на голос, инструментал и другие дорожки. | Python, FFmpeg и выбранные веса. | [MIT][audio-lic] |
| [FFmpeg Skill][ffmpeg] | 42 операции монтажа и обработки, включая нарезку, субтитры и громкость. | Ручная установка; нужны FFmpeg/ffprobe. | [MIT набора][ffmpeg-lic] |

FreeCAD MCP управляет открытым CAD-приложением, CadQuery описывает модель скриптом, glTF Transform готовит экспортированный ассет. ACE-Step создаёт аудио, Audio Separator разбирает готовую запись, FFmpeg выполняет монтаж. Условия весов, кодеков и зависимостей проверяются отдельно от лицензии обёртки.

## Четыре новых рецепта

| Запись | Содержимое рецепта | Что остаётся настроить |
|---|---|---|
| Chrome DevTools | `npx -y chrome-devtools-mcp@1.12.0 --no-usage-statistics --no-performance-crux --isolated` | Совместимый Node и Chrome; область доступа браузера. |
| Vercel | `skills/react-best-practices`, `skills/composition-patterns` на SHA каталога | Совместимость правил со стеком; часть рассчитана на React 19. |
| Semgrep | `uvx semgrep@1.182.0 mcp` | Python ≥3.10, набор правил и режим передачи данных. |
| FreeCAD | `uvx freecad-mcp@0.1.28` | Python ≥3.12, FreeCAD, дополнение `addon/FreeCADMCP` и его RPC-сервер. |

Пять прежних рецептов сохранены: Anthropic Skills, Superpowers, Playwright MCP, Context7 и Blender MCP. Наличие рецепта означает данные для существующего механизма подключения; эта работа не устанавливала инструменты и не включала их в клиентах.

Состав Vercel ограничен двумя папками. [Composition Patterns](https://github.com/vercel-labs/agent-skills/blob/1a2c79d4e6c4a2283dc2c614b6538cbe1ed5ca62/skills/composition-patterns/SKILL.md) также помечен MIT. Навыки деплоя и загрузка изменяемых web-design-guidelines в рецепт не входят.

### Почему остальные записи требуют ручной настройки

- Repomix требует явного корня и `--sandbox`; это ограничение приложения, не изоляция ОС. Текущая схема рецептов не задаёт `cwd`. QMD сначала нужны выбранные коллекции и отдельный индекс.
- Graphify требует выбора данных и backend; пакет называется `graphifyy`. Полностью локальный разбор кода задаётся `--code-only` и `GRAPHIFY_BACKEND=none`. Для смешанных документов существующие API-ключи могут автоматически выбрать облачный backend. [Источник][graphify]
- Penpot использует Streamable HTTP и браузерный плагин; текущий рецепт MCP описывает запуск stdio. MCP-пакет MarkItDown имеет отдельную предварительную версию `0.0.1a8`, несовместимую с текущим ограничением версий рецепта. [Penpot][penpot] · [MarkItDown MCP](https://github.com/microsoft/markitdown/blob/7482c092d9c0074a89803c9fdb63a969e7fe17fc/packages/markitdown-mcp/src/markitdown_mcp/__about__.py)
- У FFmpeg Skill `SKILL.md` находится в корне, а схема допускает папки `skills/…`. Его npx-команда — установщик; подставлять её как запуск MCP нельзя. [Код установщика](https://github.com/kajisho5/ffmpeg-skill/blob/1ae1bdf1ca0adbb1606fbca493948b1bbb2f83ff/bin/install.js)

## Передача данных, ресурсы и файлы

`data_leaves_machine` читается вместе с `notes`: `false` относится к описанному локальному режиму обработки, а не обещает отсутствие загрузок или сети у всех расширений. Передача результата облачному AI-клиенту — отдельный канал.

Рецепт Chrome отключает статистику MCP и CrUX-запросы, но страницы продолжают обращаться к сайтам; настройки Chrome отдельные. Semgrep может отправлять метрики при загрузке Registry-правил или входе в AppSec; отключение — `SEMGREP_SEND_METRICS=off`. Pro/AppSec и их условия отделены от CE. [Chrome][chrome] · [Semgrep: метрики](https://docs.semgrep.dev/metrics)

В Docling удалённые сервисы требуют `enable_remote_services=True`; MarkItDown может использовать Azure/LLM Vision. Krita поддерживает облачный backend, Penpot — облачное и собственное размещение. Ключи, аккаунты и оплата нужны согласно выбранному режиму. [Docling](https://github.com/docling-project/docling/blob/9051777f9e420fa3a37df77425b08f22d0bf5981/docs/usage/advanced_options.md) · [MarkItDown][mark] · [Krita][krita] · [Penpot][penpot]

У ACE-Step интерфейс Gradio не отключает базовую аналитику; для отключения задают `GRADIO_ANALYTICS_ENABLED=False`. Публикация share-ссылки — отдельное открытие доступа. [Интерфейс на pin](https://github.com/ace-step/ACE-Step-1.5/blob/ca1e85fe9430179831e6bc6be790c332190a3866/acestep/ui/gradio/interfaces/__init__.py) · [Дефолт Gradio 6.2.0](https://github.com/gradio-app/gradio/blob/94ae32f3dd1c7710eed8a84f5a6d2a77f627139c/gradio/analytics.py)

Для Docling, QMD, Krita, ACE-Step и Audio Separator выбор весов проверяется отдельно. Размер файла модели не равен требованию RAM/VRAM; рекомендации для конкретного режима не превращены в универсальный аппаратный минимум.

Индексы, журналы инструментов, конвертации и выгрузки следует хранить в служебной области вне подключённых продуктов. Исходные продукты читаются; форматирование, rewrite, CAD/дизайн-правки и оптимизация ассетов выполняются в явно разрешённой рабочей копии или документе.

Каталог не управляет временем жизни процессов. У QMD возможны разные режимы запуска; переиспользование сессии, отсутствие лишних экземпляров и освобождение памяти здесь не проверялись. Подключение требует отдельной проверки запуска, остановки и области доступа.

## Уточнения прежних записей

| Запись | Изменение по повторной проверке того же SHA |
|---|---|
| [Anthropic Skills](https://github.com/anthropics/skills/blob/dbd4588f9e1033efb41dad4bef2f7947c8993d44/README.md) | Уточнено: 19 skills и шаблон. Четыре выбранные папки имеют Apache-2.0; условия документных skills отдельные. |
| [Superpowers](https://github.com/obra/superpowers/blob/bb92a77741419a4ab5f06e711a283343f1ada0c3/README.md#visual-companion-telemetry) | Визуальный помощник загружает логотип и передаёт версию; `SUPERPOWERS_DISABLE_TELEMETRY=1` отключает это. |
| [Everything Claude Code](https://github.com/affaan-m/ECC/blob/b92f181b3b748d1abbc2afd94af6aa7d8c8fca29/README.md) | Канонический URL — affaan-m/ECC. Отдельные scripts/hooks/интеграции выполняют команды и используют сеть; автоматическая отправка диагностики не заявляется. |
| [Playwright MCP](https://github.com/microsoft/playwright-mcp/blob/b8b4183e099f136cbec0388a6088d4aa2f6b9685/README.md) | Локальный сервер управляет браузером, который отправляет запросы сайтам. Node 18+; правила профиля и доступа задаются отдельно. |
| [GitHub MCP](https://github.com/github/github-mcp-server/blob/c59e8c199efbf14467211861de44afaeeb6873e3/README.md) | Docker требуется только контейнерному режиму. Для авторизации подходят OAuth или PAT. |
| [MCP Reference Servers](https://github.com/modelcontextprotocol/servers/blob/bbb701e7ac1e57f3edd1c2836b94c5457eaf7b9c/LICENSE) | Уточнены Apache-2.0/MIT и CC-BY-4.0 документации; [Fetch](https://github.com/modelcontextprotocol/servers/blob/bbb701e7ac1e57f3edd1c2836b94c5457eaf7b9c/src/fetch/README.md) использует сеть, состав серверов выбирается отдельно. |
| [Unity MCP](https://github.com/CoplayDev/unity-mcp/blob/142ea0af4890337f0ff6658df61db23982313717/website/docs/architecture/telemetry.md) | По умолчанию отправляет телеметрию в Coplay; `UNITY_MCP_DISABLE_TELEMETRY=true` задаётся для Unity и MCP-сервера. |
| [Kimodo](https://github.com/nv-tlabs/kimodo/blob/58e781898b3d7e328a676a75d3e338c45dce3ad9/README.md) | Разделены лицензии SOMA/G1 и SMPLX; NVIDIA GPU оставлена рекомендацией, CPU-режим не исключён жёстким фильтром. |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI/blob/ba994879b88d0ebd9950b1e5c1e923d928f216ba/README.md) | Канонический URL — Comfy-Org/ComfyUI; отделены локальные модели и внешние API nodes, уточнён `--offline`. |
| [InvokeAI](https://github.com/invoke-ai/InvokeAI/blob/41cb1ffbfc5b52bca8024d6b969be1e1c0752549/README.md) | Указаны [Python 3.12](https://github.com/invoke-ai/InvokeAI/blob/41cb1ffbfc5b52bca8024d6b969be1e1c0752549/pyproject.toml) и необязательные API-модели: ключи, передача входных материалов и оплата зависят от провайдера. |

Context7 и Blender MCP перепроверены без новых правок. Повторная проверка лицензий и документации поддерживает дату `checked_at`; она не означает обновление всех версий до latest.

## Граница результата

Проверены источники, точные версии трёх публикаций и совместимость описаний с форматом каталога. Внешние инструменты, веса и MCP-клиенты не устанавливались и не запускались; фактическая работа на Linux, Windows, macOS и с конкретным AI-клиентом этой проверкой не подтверждена.

Перед использованием остаются выбор режима, прав и места хранения, проверка конкретного клиента и результата на подходящем примере. Добавление записи в каталог само по себе не меняет подключённый продукт.

## Закреплённые первоисточники

Название инструмента в таблицах ведёт к его README, лицензия — к файлу на том же SHA. Дополнительные ссылки рядом с утверждениями уточняют настройки и ограничения.

[chrome]: https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/63170b11a2fa74d5ceea757194d7b25f3e145f68/README.md
[chrome-lic]: https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/63170b11a2fa74d5ceea757194d7b25f3e145f68/LICENSE
[repomix]: https://github.com/yamadashy/repomix/blob/7d7b28bf3e651e2f34a284ca9c91074edfe1b88d/README.md
[repomix-lic]: https://github.com/yamadashy/repomix/blob/7d7b28bf3e651e2f34a284ca9c91074edfe1b88d/LICENSE
[vercel]: https://github.com/vercel-labs/agent-skills/blob/1a2c79d4e6c4a2283dc2c614b6538cbe1ed5ca62/README.md
[vercel-lic]: https://github.com/vercel-labs/agent-skills/blob/1a2c79d4e6c4a2283dc2c614b6538cbe1ed5ca62/skills/react-best-practices/SKILL.md
[semgrep]: https://github.com/semgrep/semgrep/blob/f472beb2b5dee3b8803e07d56eefae01f0ee28b8/README.md
[semgrep-lic]: https://github.com/semgrep/semgrep/blob/f472beb2b5dee3b8803e07d56eefae01f0ee28b8/LICENSE
[ruff]: https://github.com/astral-sh/ruff/blob/fde7c6debc8ab1507d1e2bd74e5d8d8c394acef1/README.md
[ruff-lic]: https://github.com/astral-sh/ruff/blob/fde7c6debc8ab1507d1e2bd74e5d8d8c394acef1/LICENSE
[ast]: https://github.com/ast-grep/ast-grep/blob/9e40959714f366bf44f7a024e3b5652f07a53b54/README.md
[ast-lic]: https://github.com/ast-grep/ast-grep/blob/9e40959714f366bf44f7a024e3b5652f07a53b54/LICENSE
[docling]: https://github.com/docling-project/docling/blob/9051777f9e420fa3a37df77425b08f22d0bf5981/README.md
[docling-lic]: https://github.com/docling-project/docling/blob/9051777f9e420fa3a37df77425b08f22d0bf5981/LICENSE
[mark]: https://github.com/microsoft/markitdown/blob/7482c092d9c0074a89803c9fdb63a969e7fe17fc/README.md
[mark-lic]: https://github.com/microsoft/markitdown/blob/7482c092d9c0074a89803c9fdb63a969e7fe17fc/LICENSE
[qmd]: https://github.com/tobi/qmd/blob/86d2365d17fc682e491c2c53d1e4a884aee8682a/README.md
[qmd-lic]: https://github.com/tobi/qmd/blob/86d2365d17fc682e491c2c53d1e4a884aee8682a/LICENSE
[duckdb]: https://github.com/duckdb/duckdb/blob/6287a4e595d1c6c07d4241676385cbffbd232f07/README.md
[duckdb-lic]: https://github.com/duckdb/duckdb/blob/6287a4e595d1c6c07d4241676385cbffbd232f07/LICENSE
[graphify]: https://github.com/Graphify-Labs/graphify/blob/0a8cd4e1e342235fe53e881fb5d591bf0460071f/README.md
[graphify-lic]: https://github.com/Graphify-Labs/graphify/blob/0a8cd4e1e342235fe53e881fb5d591bf0460071f/LICENSE
[penpot]: https://github.com/penpot/penpot/blob/e20a0d748eb9ae431c27a4a201ee9f7067d955e8/mcp/README.md
[penpot-lic]: https://github.com/penpot/penpot/blob/e20a0d748eb9ae431c27a4a201ee9f7067d955e8/LICENSE
[freecad]: https://github.com/neka-nat/freecad-mcp/blob/8babe9927ce8e6e8fe7dd6ae2ffa2c93776e845a/README.md
[freecad-lic]: https://github.com/neka-nat/freecad-mcp/blob/8babe9927ce8e6e8fe7dd6ae2ffa2c93776e845a/LICENSE
[cadquery]: https://github.com/CadQuery/cadquery/blob/8178185a24a035c9af7f4679033be14267f6a6ef/README.md
[cadquery-lic]: https://github.com/CadQuery/cadquery/blob/8178185a24a035c9af7f4679033be14267f6a6ef/LICENSE
[krita]: https://github.com/Acly/krita-ai-diffusion/blob/828b70c33c5c97f326e03170cd693beef798231e/README.md
[krita-lic]: https://github.com/Acly/krita-ai-diffusion/blob/828b70c33c5c97f326e03170cd693beef798231e/LICENSE
[ace]: https://github.com/ace-step/ACE-Step-1.5/blob/ca1e85fe9430179831e6bc6be790c332190a3866/README.md
[ace-lic]: https://github.com/ace-step/ACE-Step-1.5/blob/ca1e85fe9430179831e6bc6be790c332190a3866/LICENSE
[gltf]: https://github.com/donmccurdy/glTF-Transform/blob/8e2a94a2616d293c4b503d0fb6a4b42e6ec7c62f/README.md
[gltf-lic]: https://github.com/donmccurdy/glTF-Transform/blob/8e2a94a2616d293c4b503d0fb6a4b42e6ec7c62f/LICENSE.md
[audio]: https://github.com/nomadkaraoke/python-audio-separator/blob/465b60f0271e880a7289a2c9aaeb13817c3b2bed/README.md
[audio-lic]: https://github.com/nomadkaraoke/python-audio-separator/blob/465b60f0271e880a7289a2c9aaeb13817c3b2bed/LICENSE
[ffmpeg]: https://github.com/kajisho5/ffmpeg-skill/blob/1ae1bdf1ca0adbb1606fbca493948b1bbb2f83ff/README.md
[ffmpeg-lic]: https://github.com/kajisho5/ffmpeg-skill/blob/1ae1bdf1ca0adbb1606fbca493948b1bbb2f83ff/LICENSE
