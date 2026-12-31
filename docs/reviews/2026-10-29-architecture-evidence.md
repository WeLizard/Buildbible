# Доказательства архитектурного ревью BuildBible — 29.10.2026

Индекс источников для [2026-10-29-architecture-review.md](2026-10-29-architecture-review.md). Уверенность: высокая — код/конфиг/запуск; средняя — несколько сигналов без прямого подтверждения; низкая — вывод по именам/структуре.

## 1. Что проверено и как

| ID | Проверка | Результат | Дата/ревизия |
|---|---|---|---|
| E1 | `python -m pytest -q -p no:cacheprovider` (Windows, Python 3.13.1) | 804 passed, 8 failed, 1 skipped, 1 xpassed, 2 errors, 9:05 | 29.10.2026, `66ce271` |
| E2 | `gh run list --limit 30` | с 29.10.2026 все 5 workflow на `main` — `failure` за 3–5 с; job'ы без шагов и runner'а, то есть старт не состоялся | 29.10.2026 |
| E3 | `python -m pytest --collect-only -q` | 815 тестов собрано | 29.10.2026 |
| E4 | окружение прогона | fastapi 0.115.6, starlette 0.41.3, httpx 0.28.1, pydantic 2.11.10; `pytest_timeout` не установлен; пакет `buildbible` не установлен в editable-режиме | 29.10.2026 |
| E27 | `gh api .../runs/40754947311/jobs` + `gh run view --log-failed` | Linux-джоба: **525 passed, 1 xfailed, 7 errors**; Windows-джоба и browser security e2e — `success`. 7 ошибок — пропуски Windows-only тестов без маркера (`test_path_prefix.py:35,46,74,81,95,113`; `test_route.py:228`), тесты внесены `8207cda`. Исправлено 29.10 (E28) | 28.10.2026, `27db6b96` |
| E28 | Правка маркеров + точечный прогон | 9 passed (`test_path_prefix.py` + `test_route.py::test_extended_length_resolve_result_is_not_an_escape`); смоделированный `requires_windows`-skip — 1 skipped, не error; сторож ядра 3 passed, 1 skipped | 29.10.2026, рабочее дерево |

Вывод по E1–E4, E27 и E28: **два независимых отказа.** 28.10 Linux-джоба была красной из-за 7 ошибок тестовой политики (не из-за продукта); 29.10 они исправлены маркером `requires_windows`. С 29.10 CI не стартует — по решению владельца, не из-за оплаты. Локальный прогон **не является доверенным сигналом**. 5 падений — среда (`No module named 'buildbible'` в подпроцессах), 1 — несовпадение API MCP (`is_error` против `isError`), 2 — `TestClient(..., client=...)` в starlette 0.41.3. Две ошибки в `tests/test_depot.py` относятся к параметризации с бинарным ID; причина отдельно не разбиралась. Логи запусков 29.10 недоступны (`log not found`); логи 28.10 доступны (E27).

## 2. Границы и компоненты

| ID | Утверждение | Источник | Уверенность |
|---|---|---|---|
| E5 | Studio API содержит два поколения маршрутов: 75 в `app.py`, 48 в `connected_routes.py` | `src/buildbible/server/app.py`, `src/buildbible/server/connected_routes.py` | высокая |
| E6 | Подключённый проект регистрируется в общем SQLite-реестре как обычный `Project` с `metadata.layout="companion"` | `src/buildbible/services/project_service.py:103-142` | высокая |
| E7 | `/api/projects` возвращает все строки реестра без фильтра по `layout` | `src/buildbible/storage/project_store.py:122-136` | высокая |
| E8 | Старый интерфейс загружается всегда и перечисляет проекты через `/api/projects`; «Прежние экраны» — раскрывающийся раздел | `src/buildbible/web/index.html:41-42,970`, `src/buildbible/web/studio.js:308` | высокая |
| E9 | Старые задачи пишутся в `TASKS.md` по `project.root_path` (у спутника — сам спутник) | `src/buildbible/services/task_service.py:19`, `src/buildbible/storage/tasks_store.py:221-240` | высокая |
| E10 | Второй журнал событий — `EventBus` в SQLite, используется старыми маршрутами | `src/buildbible/server/app.py:359,655,934,1014,1207` | высокая |
| E11 | Снимок экрана — отдельный Windows-инструмент внутри пакета `buildbible` (`snip/`: winapi, hotkey, tkinter) | `src/buildbible/snip/` | высокая |

## 3. Проверяемость и вердикт

| ID | Утверждение | Источник | Уверенность |
|---|---|---|---|
| E12 | Вердикт вычисляется по проверкам на том же состоянии git; ручное свидетельство не даёт `checks_passed` | `src/buildbible/onboarding/work.py:38-78,150-199,212-259` | высокая |
| E13 | Журнал защищён межпроцессной блокировкой и `fsync`; правки очереди превращаются в события идемпотентно | `src/buildbible/onboarding/changes.py:117-170,258-304` | высокая |
| E14 | `read_events` читает весь `events.jsonl`; `pending`, `ack`, `work_state`, обзор проекта вызывают его целиком | `src/buildbible/onboarding/changes.py:173-196,311-332`; `src/buildbible/server/connected_routes.py:332-350` | высокая |
| E15 | MCP принимает `command` и `cwd` для `run_check` и `cwd` для `report_result`; `cwd` не ограничен зарегистрированными источниками | `src/buildbible/onboarding/mcp_server.py:117-135`; `src/buildbible/onboarding/work.py:81-82` | высокая |
| E16 | Границы сетевой безопасности: loopback Host, сессия владельца, same-origin для cookie, CSP, helper token на три маршрута | `src/buildbible/server/security.py:29-124`; `src/buildbible/server/app.py:413-423` | высокая |

## 4. Ядро без предметки

| ID | Утверждение | Источник | Уверенность |
|---|---|---|---|
| E17 | Сторож проверяет служебную лексику, пути, приватные имена из внешнего файла и отсутствие импорта расширений; названия продуктов он не проверяет | `tests/test_core_has_no_product_knowledge.py:34,58-68,134-164` | высокая |
| E18 | В ядре есть названия продуктов и платформ: Blender/Unity/Mixar, ветка `blender` в графе, каталог инструментов Blender | `src/buildbible/core/kits.py:104`; `src/buildbible/server/app.py:1158-1160`; `src/buildbible/services/character_service.py:50-55`; `src/buildbible/services/tool_discovery_service.py:42-53` | высокая |
| E19 | В CI переменная `BUILDBIBLE_PRIVATE_TERMS` не задана → проверка приватных данных всегда пропускается с маркером | `.github/workflows/ci.yml`; `tests/test_core_has_no_product_knowledge.py:134-138` | высокая |

## 5. Документы и процесс

| ID | Утверждение | Источник | Уверенность |
|---|---|---|---|
| E20 | README называет `PLAN.md` актуальным планом, `PLAN_V2.md` — предложением; сам `PLAN.md` объявляет себя историческим планом v1; START_HERE ведёт к `docs/plan/README.md` | `README.md:10-11`; `PLAN.md:3`; `docs/START_HERE.md:59` | высокая |
| E21 | `STATUS_P0.md` — снимок на 14.10; часть дефектов (BB-09, BB-06, BB-17) отмечена как неисправленная/частичная, сверки после 14.10 нет | `docs/STATUS_P0.md` | средняя (не сверялся построчно с текущим кодом) |
| E22 | Очередь `TASKS.md` — 56 КБ, 99 чекбоксов, смешаны живая очередь и история; есть `[~]` карточки, ждущие ревью по старому PR-процессу | `TASKS.md:3,80,103,136-140` | высокая |
| E23 | CI на `main` не стартует с 29.10. Владелец 29.10: блокировки оплаты нет, лимитов достаточно; причина — нежелание использовать GitHub Actions. Запись `TASKS.md:64` от 28.10 устарела | слово владельца 29.10; `TASKS.md:64`; E2 | высокая (слово владельца + факт E2) |
| E24 | Контрольные суммы покрывают 10 файлов, включая `PLAN.md`, который объявлен историческим | `CHECKSUMS.sha256` | высокая |
| E25 | `LICENSE` отсутствует при `license = MIT` в метаданных пакета | корень репозитория; `pyproject.toml:11` | высокая |
| E26 | `inbox/` не отслеживается Git и не исключён `.gitignore` | `git status --short`; `.gitignore` | высокая |

## 6. Что не проверялось

| Пробел | Почему | Чем закрыть |
|---|---|---|
| Причина стартового отказа CI 29.10 | Логи недоступны; блокировки оплаты нет (подтверждено владельцем 29.10); причина — решение не использовать GitHub Actions | Техническую причину не искать, пока CI не нужен; при возврате открыть Run и настройки Actions. Ошибки тестов 28.10 разобраны (E27) |
| Браузерные сценарии `tools/e2e/*` | Нужен Chromium/Playwright и запуск сервера | `python tools/e2e/studio_manual_work_check.py`, `studio_security_check.py`, `studio_depot_check.py` на чистом окружении |
| Реальное использование «Прежних экранов» владельцем | Нет телеметрии, вопрос владельцу | Ответ владельца; журнал обращений |
| Поведение журнала на 10 000+ событий | Нет нагрузочного теста | Fixture + замер `pending`/обзора |
| Безопасность `snip/` (захват экрана, буфер, hotkey) | Вне рамок этого ревью | Отдельный аудит Windows-инструмента |
| Установщик D.2 на чистой Windows | Не запускался | Живая посадка D.3 владельцем |
| Соответствие `STATUS_P0` текущему коду | Документ от 14.10 | Построчная сверка по каждому BB-ID |
