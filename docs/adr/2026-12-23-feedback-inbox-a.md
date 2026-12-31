# Курилка агентов — реализация этапа A

См. утверждённое [ТЗ BB-AGENT-FEEDBACK](../design/2026-12-22-agent-feedback.md). Эта записка уточняет фактический контракт. Не означает приёмку владельцем и не отменяет этапы B/C.

## ADR: локальная область и одна операция

- Native проекты уже индексируются локальным ProjectStore, подключённые продукты представлены отдельным проектом-спутником. Внутри их метаданных находится `.buildbible/feedback.sqlite3`; студийная область без проекта использует `feedback.sqlite3` в state-dir. Глобальный экран читает доступные зарегистрированные области на этом ПК, без переноса проектных журналов на сервер; недоступные области явно помечены. Native product и connected companion имеют разные корни; подключённый product не меняется.
- FeedbackStore — единственный путь к данным из owner HTTP, CLI и project MCP. Логика не добавляет событий в рабочий журнал задач, не запускает процессы, не утверждает результат и не меняет порядок. Идентификаторы observation/issue независимы от ID работы. Контекст задачи/запуска/операции в A — справочно, со слов автора. Неисполняемые текстовые данные.
- SQLite v1 инициализируется только при первой записи (пустой read не создаёт БД). `BEGIN IMMEDIATE` объединяет запись факта, членство, ревизию, audit и receipt; key scoped по actor+операции+области, совпадающий payload возвращает тот же результат, отличающийся даёт конфликт. Read snapshot согласовывает страницы/счётчики. Status/file corruption не изображает успех.
- Fingerprint по нормализованному типу/симптому и совместимости (scope, component, operation, version, harness, adapter). Он только предлагает похожие карточки; каждое независимое сообщение имеет отдельные observation/issue. Merge/split — ручные решения с точной expected_revision (merge обеих карточек), обязательной причиной и фактическим журналом. Observation неизменен, отдельное членство меняется; уточнения добавляются.
- Owner HTTP под действующим SecurityGate, без добавления в внешнюю политику и mobile-only сервер. MCP связан с конкретным companion и именем агента при запуске. Только полный project profile получает feedback_*; discovery/profile не получают. Локальный CLI — сотрудничающий процесс того же пользователя, не OS sandbox; в discovery CLI feedback запрещён. Область и роль не передаются в payload агента.
- Доказательство — только уже существующий workspace resource ID `res:…` или `asset:…`, который разрешается штатным lookup внутри product/companion; дополнительные/частные источники, произвольные пути и URL в A отклоняются. Отдельно проверяется существование ресурса до записи. Ссылка не фиксирует байты на всю историю; открытие показывает текущую ревизию. Текст экранируется, очевидные credential patterns отвергаются, не собираются сырые логи/переменные среды.
- Browser хранит локально только подпись payload и idempotency key (до подтверждённого ответа, максимум 100 записей). После потерянного ответа повтор той же формы даже после reload возвращает исходный ID. Если изменили текст и предыдущая отправка неопределённа, второй ключ не создаётся: сначала восстановите прежний текст и повторите, или проверьте наличие записи и квитанцию. Очистка browser storage сбрасывает этот механизм.
- Обычная студия без LLM: один «Курилка» на верхнем уровне; кнопка в проекте открывает тот же экран с фильтром; из результата задания инструмента подставляются job/operation (всё можно удалить). Фильтры, отдельные счётчики наблюдений и карточек, bounded detail (25 observations / 50 history / 20 clarifications по умолчанию), пагинация и экспорт показанной страницы. История и уточнения читаются отдельно.
- A намеренно не поддерживает принятие предложения как задачу, автоматический разбор, ссылку на задачу как жизненный цикл, доказательства до/после и RESOLVED. До B/C не показывать эти состояния как выполненные. Для A работают ручные report, clarify, merge, split, triage, needs_info, defer, reject, external, reopen.

## Интерфейс

HTTP (только owner, локально):
- GET /api/feedback/scopes
- GET /api/feedback/issues?scope=all|studio|project:<id>&status=…&category=…&component=…&version=…&actor=…&confidence=…&since=YYYY-MM-DD&until=YYYY-MM-DD&query=…&limit=…&offset=…
- GET /api/feedback/summary?scope=…
- GET /api/feedback/issues/<issue-id>?scope=…&observation_offset=…&history_offset=…&clarification_offset=… (также limits)
- POST /api/feedback/observations
- POST /api/feedback/observations/<observation-id>/clarifications
- POST /api/feedback/issues/<issue-id>/decisions
- тело write: `{"scope":"project:<id>","key":"stable-client-key","payload":{…}}`. Конфликт key/revision — 409; запись не подтверждена при недоступности (503).

MCP (фиксированный agent/project): feedback_report(key,payload), feedback_list(filters…), feedback_get(issue_id, offsets…), feedback_clarify(observation_id,key,text). Не сообщать на каждый нормальный вызов. Коротко описать «что ожидалось / получилось», контекст и точные шаги; затем продолжить текущее задание. Реальный блокер фиксируется обычным checkpoint, а не Курилкой.

CLI:
```
buildbible feedback add <companion> --agent alpha --key stable-123 --category bug --component bridge --title "Lost result" --actual "No preview"
buildbible feedback list <companion> --agent alpha --query "результат"
buildbible feedback show <companion> <issue-id> --agent alpha
buildbible feedback clarify <companion> <observation-id> --agent alpha --key another-key --text "Observed on restart"
```
Для расширенных полей add --payload JSON вместо простых флагов.

## Приёмка и ограничения

Проверять через `tests/test_agent_feedback.py` (включая реальное stdio/CLI/HTTP и scope), `tools/e2e/feedback_smoke.py` (headless, синтетические проект/профиль, запрещена внешняя сеть, ручные действия без AI). Лёгкий нагрузочный тест и более широкий compatibility gate отдельно. Фактические результаты прилагаются к отчёту, не выдумывать показатели.

Миграция add-only: старая версия не читает новый store, существующие product/queue/claims/accepted decisions не меняются. Для rollback выключить новые маршруты/экран через возврат версии кода, не удалять локальную БД: при следующей версии история доступна. Не объединять БД двух scope вручную. Внешняя доставка и автономный дежурный до отдельного решения выключены.
