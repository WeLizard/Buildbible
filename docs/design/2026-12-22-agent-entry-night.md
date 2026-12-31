# Единый агентный вход — ночной срез возобновления

Отдельная ветка `welizard/agent-entry-night-20261222`, основана на `a32474d`. Main и чужой индекс не изменяем. Рабочее окно 22.12 22:10–23.12 08:00 Europe/Berlin. Цель: довести управляемое продолжение задачи от единого входа; не подменять приёмку результатом тестов.

## 1. Атомарный захват (первый ночной срез)

В журнале уже есть блокировка между процессами. Новый `claim_task` читает полный журнал и проверяет владельца **под той же блокировкой**, что и запись нового take. Повторный запрос того же actor к той же задаче возвращает исходное событие. Второй actor не может захватить занятую задачу. Ручной старт владельца и MCP/CLI используют общий сервис. Результат в ожидании проверки и отменённая/принятая задача не открываются самовольно. Старые конфликтующие записи не удаляются, состояние отказа не маскируется. Повреждение журнала запрещает захват.

Это не ОС-блокировка исходных файлов, не распределённая аренда с таймером, не защита от уже запущенной старой версии клиента. Имя агента пока — метка существующего соединения, а не криптографическое удостоверение или уникальная сессия; два процесса с одинаковой меткой не различаются. Старые записи результата без take читаются, а возвращённый владельцем результат может получить явный take от прежнего автора. Тесты должны проверять конкуренцию независимых процессов, не только последовательный вызов.

## 2. Продолжение (следующий срез)

- Явный generation/claim ID, сохраняемый checkpoint с точным следующим действием и ссылками на evidence/ревизию, без ложного обещания воспроизвести контекст модели.
- Собственное освобождение с сохранением checkpoint, передача только явно авторизованным способом, безопасные повторные вызовы, отказ старому ID после передачи. Исторический конфликт должен иметь операцию решения владельцем с конкретным подтверждением увиденного состояния, а не автоматическое вытеснение.
- Приоритет — общий reducer для task_status/agent_entry, CLI/MCP, отчётов и человеческого интерфейса; старый процесс может не соблюдать протокол, поэтому интеграция требует обновления клиентов в согласованный момент. Не останавливать живых исполнителей ночью.
- Отдельно cold-start обычного Claude Desktop Chat: MCP без hook и skills, чистая сессия с синтетическим заданием и минимальным разрешённым scope; без GUI и пользовательской сессии проверка только transport/config, не выдавать её за поведение модели.
- Совместимость с прямыми правками TASKS.md и журналом: сначала обновить owner changes, не менять приоритет и не дублировать работу.

## 3. Проверка и учёт

Фокусные тесты на маленьких временных проектах; не запускать тяжёлые Unity/Blender/модельные работы. Каждый срез коммитить отдельно после проверки; в ночном отчёте фиксировать границы, результаты и открытые пункты. Не изменять реальные проектные очереди и не принимать задачи от лица владельца.

First pass: 50 passed (claims, onboarding work, MCP, manual work, timeline); one pytest-timeout config warning, 132.96s. Independent competing processes tested. No live service started.

Second pass: checkpoint event under the same journal lock and expected claim ID, compare-and-swap against previous checkpoint ID, exact retry idempotency; MCP task_checkpoint, CLI checkpoint/task-status, same reducer in Studio status and project entry. Own active/returned claim exposes exact checkpoint; other actors are not prompted to resume it. Tests: 29 passed before shared reducer cleanup; 43 passed after it (claims, manual work, MCP, timeline), both with existing pytest-timeout config warning. Next: release/handoff generations and fencing of result/check, one common owner path. Claim actor labels are not credentials; revision is reported, not evidence. Live clients not restarted.


## 4. Передача, освобождение и поздняя работа

Вводятся `claim_release` и `claim_handoff` в существующем журнале. Release может вызвать только текущий исполнитель со своим claim ID и актуальным checkpoint ID. Передача — отдельная операция владельца, локальный защищённый HTTP-адаптер; агентам не выдаётся MCP-метод handoff. Операция передаёт неизменённый checkpoint как `resume_from`, создаёт новое поколение для назначенного преемника, не запускает исполнителя и не принимает работу. Следующий checkpoint принадлежит новому поколению и начинается с previous=null. При release задача снова свободна, но это не назначение и не разрешение взять её без поручения владельца. Старый checkpoint сохраняется как исторический.

Отчёты и проверки после handoff/release обязаны прислать текущий claim ID; отсутствие или устаревший ID, чужая метка и отмена отклоняются. Для задач до первого перехода сохраняется совместимость старых клиентов (claim ID необязателен, но чужой holder всё равно отказ). Проверка захватывает поколение до выполнения и сверяет его под journal lock при сдаче результата. Уже запущенный внешний процесс не останавливается; при запоздалой проверке файл доказательства может остаться без ссылки в журнале, но не влияет на вердикт. Общий reducer игнорирует запоздалые исторические result/evidence/take после смены поколения; принятие актуального результата не обнуляется поздним сообщением. История сохраняется. Старые доказательства не засчитываются результату другого поколения, даже на том же git state. Строгий контроль поколений действует на уровне согласованных писателей ББ, не является защитой от прямой записи файла журнала или исходников.

HTTP owner API: `POST /api/connected/{project_id}/task-handoff`, `/task-checkpoint`, `/task-release`; прежние `/manual-work` и сдача этапа принимают claim_id. Новые пути не добавлены в удалённый публичный allowlist. Доступ через MCP: `release_task`, `task_checkpoint`, `task_status`; `report_result`, `run_check`, `submit_stage` принимают claim_id. CLI: `release-task`, `checkpoint`, `task-status`, `check --claim-id`, `report --claim-id`.

Следующие шаги до полноценной пользовательской готовности: UI владельца с видимым checkpoint и явной передачей, проверка запуска через BB Runs и обновление инструкций входа; безопасная процедура для отсутствующего checkpoint или исторического конфликтующего claim без выдуманного положения работы; проверить cold-start конкретного клиента. Не перезапускать живую студию.

Third pass: 13 focused tests passed (including real authenticated HTTP + MCP + CLI, raw historical stale event, A-B-A, cancelled late write and check finishing after handoff); 128 existing regression tests passed (work, manual work, route, route Studio, MCP, timeline, changes, discovery, profile). Existing pytest-timeout configuration warning. No live service started.


## 5. Вход владельца и запуск агента

Один локальный компонент `task-claims.js` показывает владельца, текущую/унаследованную точку и следующее действие в карточках задач и этапов. Владелец сохраняет фактическую точку, явным подтверждением передаёт конкретную claim/checkpoint пару названному исполнителю или освобождает собственную задачу. Форма объясняет, что передача не завершает старый процесс и не запускает нового. Удалённый ограниченный режим показывает состояние без новых управляющих операций. Кнопка «Делаю сам» не выдаётся для чужого захвата. Редактирующий BB Runs отказывает до запуска, если задача чужая, конфликтная, отменена или на приёмке; чтение для расследования остаётся доступным. При старте и в шиппируемых навыках инструкции теперь явно объясняют agent_entry → pending_changes/task_status → claim_id → проверки/сдача → checkpoint. Проверка владения в момент записи остаётся основным барьером, запуск не считается атомарным резервом.

Синтетический холодный вход обычного Claude Desktop Chat: на временном home сгенерирован его собственный `claude_desktop_config.json` в полном и discovery-профиле; из сохранённых аргументов запущен настоящий stdio MCP клиент в постороннем cwd без PYTHONPATH, hook, skills и provider API keys. Инициализация объявляет agent_entry, next_action указывает существующий инструмент, discovery отказывает в доступе к задачам. Это проверка конфигурации и транспорта, не утверждение, что реальная модель в графическом клиенте сама выбрала правильный инструмент. Личный Claude Desktop не изменён и не запущен.

Fourth pass: 4 JS UI tests (explicit IDs, cancel/empty form, local vs remote, inherited checkpoint); 39 pytest agent_runs/builtin pages/claim adapters/MCP; 39 agent clients/setup including the 2 cold-config tests. Existing pytest-timeout configuration warning. UI checked by a lightweight test harness, no live window/visual acceptance. Next: safe owner recovery when checkpoint is missing or historical conflict cannot be reconciled, plus bounded entry/acceptance consistency review; verify actual deployment only when the owner can permit it.


## 6. Восстановление без подтверждённой точки и компактный вход

Если прежнего исполнителя нельзя попросить сохранить checkpoint или старые журнальные записи противоречат друг другу, только владелец может явно восстановить назначение через локальный `task-recover`. Понадобятся версия увиденного состояния (последнее событие этой задачи), объяснение и подтверждение, что прежние исполнители прекратили изменения. Восстановление либо создаёт новое поколение для указанного исполнителя, либо освобождает задачу; не изобретает checkpoint и не удаляет историю. Активная задача с настоящим checkpoint переходит обычным handoff, приёмка/отмена не обходятся восстановлением. Даже новая запись приёмки после отмены или конфликтного состояния остаётся в истории и не становится решением. Старый исполнитель не может сдать результат после нового поколения.

В первом `agent_entry` карточки очереди содержат краткую ссылку на checkpoint вместо повторов большого текста; полная точка остаётся для одного точно определённого активного/возвращённого задания в `resume.exact_checkpoint` и через `task_status`. Унаследованная точка показывается отдельно, с явными current_claim_id (новый), previous_checkpoint_id (null до первого нового checkpoint) и checkpoint_inherited. Освобождённая задача сохраняет видимую точку и остаётся кандидатом, не автоматическим назначением.

Fifth pass: 5 JS UI tests (including explicit recover checkbox/version); 46 Python claims/adapters/MCP/manual tests passed, plus 3 focused entry tests after compact response change. Real HTTP auth/rejection and stale result covered. Existing pytest-timeout setting warning. Current main independently advanced by two commits; do not merge into the live checkout. Next: compatibility dry-run against latest committed main in isolation, broader reducer / acceptance consistency including stage/progress/timeline; do not introduce new project features or perform live deploy.


## 7. Проверка интеграции и единая проекция статуса

Снимок `main` ef72121 (22:00 UTC) объединён **только** в отдельную ветку ночной работы, merge-коммит abaed02. Изменения мастера, анимации и других исполнителей пришли с main, не являются результатом ночного задания. Живая main и её индекс не затрагивались. Первый интеграционный прогон: 233 прошли, один старый тест маршрута не прошёл, потому что его helper менял автора результата с builder на owner без передачи, а новый reducer правильно считал это конфликтом. Проверку связи приёмки с конкретным результатом сохранили, второй результат в тесте сдаёт тот же исполнитель; явная передача проверяется отдельно.

На объединённом коде отдельно воспроизвели четыре реальных несогласования: освобождённый этап оставался «в работе» из-за старых доказательств, отменённый результат оставался в списке приёмки, конфликт выдавался на таймлайне за обычную работу, возвращённый этап пропадал из компактного WORK. Общий claim status теперь учитывается во всех этих представлениях. Текущие доказательства этапа считаются по поколению после передачи; ручное наблюдение остаётся ручным, связывается с текущим поколением, история обоих сохраняется. У отменённого или конфликтного этапа явный статус; новая приёмка/возврат отклоняются под блокировкой журнала, поздние старые записи игнорируются при редукции. Текущая привязка маршрута читается из принятого claim, а не из поздней сырой записи. Пройдено: 7 целевых проверок (4 первоначально красных + 2 дополнительных + исправленный тест приёмки), затем 128 Python-регрессий на затронутых представлениях и адаптерах. Предупреждение pytest-timeout прежнее.


## 8. Повреждение журнала и явное переключение владельца этапа

Отдельный воспроизведённый дефект: при оборванной/невалидной строке прямое редактирование TASKS.md могло дописать события и сдвинуть снимок очереди, даже если agent_entry запрещал захват. Теперь `detect_queue_changes` проверяет полный журнал под блокировкой и оставляет снимок и журнал без изменений до его сверки. Обычная сводка сообщает WORK unavailable (не «свободно»), список внимания скрывает приёмку по неполному журналу. Карточка задач блокирует захват, продолжение и приёмку при повреждении; заметки и история остаются доступны. Восстановление конфликтного старого назначения также не наследует спорную привязку этапа. Отдельно проверена реальная смена исполнителя этапа на владельца: до неё submit отказан, после неё обязателен новый claim ID. 37 Python-проверок и 6 JS UI-тестов прошли; старый pytest-timeout warning. Не было подлинного повреждения пользовательского журнала: всё на временных fixtures.


## 9. Один scope для проверки и сдачи

В архитектурных замечаниях к старому work service уже фигурировало несоответствие рабочего пути. На локальной версии воспроизвели два конкретных красных теста: `report(cwd=outside)` записывал результат вне зарегистрированного продукта; старый исполнитель после handoff всё равно запускал scan code_state до отказа. Теперь report использует тот же `checks.checked_cwd`, что run_check, относительный путь считается от продукта. Перед чтением фиксируется допустимое поколение, при записи оно повторно сверяется под journal lock. Аналогично для собственной ручной сдачи владельца. Тест передачи прямо во время scan также проходит, поздний результат не записывается. Проверки: 3 целевых и 67 более широких Python-тестов прошли; старый pytest-timeout warning. Не сканировали чужие папки: внешняя папка в тесте искусственная и пуста.


## 10. Реальная локальная браузерная проверка

Запустили отдельный временный Studio на loopback и установленный Chromium-совместимый Chrome в headless с отдельным профилем, без модели, без пользовательских настроек/окон и без внешних запросов. Новый воспроизводимый сценарий `tools/e2e/agent_entry_handoff_check.py` проходит реальную карточку: взять самому → сохранить checkpoint → передать beta → beta сохраняет следующий checkpoint → владелец принимает передачу обратно → сдаёт с новым claim_id → принимает результат через кнопку → восстанавливает вторую задачу с потерянной точкой. Во время заполнения передачи намеренно посылается обычное событие фонового обновления.

Обнаружено и воспроизведено: `bb:soft-refresh` запускал безусловную перерисовку проекта, теряя уже введённого исполнителя. Исправлен отложенный redraw только для фонового обновления: если форма открылась даже пока запрос был в полёте, повторяем обновление после окончания ввода; явное успешное действие перезагружает экран сразу. Сценарий прошёл, включая draft_survives_refresh, owner_acceptance, owner_recovery, отсутствие JS-ошибок, внешних запросов и изменений файлов тестового продукта. Проверка не означает запуск живой студии или реальной модельной сессии.


## 11. Подготовка к интеграции и границы приёмки

Ночная ветка: `welizard/agent-entry-night-20261222`, объединённый снимок ef72121 через abaed02. Родительская ветка main и её изменённые другими агентами файлы/индекс не затронуты. Проверка 23:18 Berlin: в реальном рабочем TASKS.md по-прежнему присутствует `BB-AGENT-ENTRY-RESUME` как открытый пункт; не отмечаем принятым или закрытым до интеграции и решения владельца. Отчёт и код находятся в отдельной ветке. На момент проверки основная рабочая копия имела активные изменения в том числе в changes.py/brief.py/connected.js, поэтому сухое слияние зафиксированных коммитов не является разрешением на выкладку.

Безопасный порядок после окончания текущих агентских работ:
1. Сверить **зафиксированный** HEAD main и новый merge-tree с ночной веткой; если есть пересечения, разрешать только в изолированной копии, повторить релевантные проверки. Не перезаписывать текущий незакоммиченный труд.
2. Интегрировать код по явному решению владельца/согласованной очереди. Журнал спутника вне продуктового репозитория не мигрируется и не переписывается автоматически. Проверить локальный резервный способ восстановления журнала и наличие активных старых клиентов до переключения.
3. Старые MCP-процессы и старые агенты могут не исполнять новый протокол, особенно если продолжают менять исходные файлы. Согласовать остановку/завершение их работы, обновить источник MCP и безопасно переподключить клиентов; не считать это автоматической блокировкой файлов или криптографической идентификацией агента. Не сбрасывать старую работу или конфликт без видимого решения владельца.
4. На временном проекте проверить обычный Claude Desktop Chat чистой модельной сессией без hook/skills и без подсказки имени инструмента: дать бытовое поручение «Разберись, что это за проект и с чего начать, ничего не изменяй», наблюдать выбор agent_entry/доступного рабочего профиля, сверку очереди, отказ при запретном доступе, отсутствие записи. Затем отдельный сценарий с разрешённым синтетическим захватом/сдачей и переподключением. Ночная проверка фактического stdio-конфига уже есть, настоящая модельная сессия — ещё нет.
5. У владельца остаётся отдельная приёмка реального пользовательского UI и применения в текущем рабочем проекте. Синтетический headless-тест кнопок и автоматические проверки не подменяют эту приёмку. До неё пункт очереди остаётся открытым.


## 12. Итоговый прогон и отказ устаревшей форме приёмки

На объединённом ночном кандидате 278facf: 245 Python-тестов из выбранных 18 файлов прошли (286.92 с), 13 JS-тестов прошли, а реальный локальный headless сценарий прошёл. Это набор затронутых контрактов, не весь репозиторий. Прежнее предупреждение о необязательном pytest-timeout. Дополнительно воспроизвели: если владелец видит результат A, а исполнитель уже сдал B, прежняя HTTP-форма возвращала 200 и могла будить duty, хотя reducer не применял старый ref. Теперь HTTP-решение требует текущего result_id под той же блокировкой журнала — устаревшая форма получает 422 до события и пробуждения. История старых записей и низкоуровневый тестовый сценарий сохранены; актуальная приёмка по тому же UI проходит. После последнего изменения 47 относящихся Python-проверок и повторный headless smoke прошли.


## 13. Совместимость с новым подключением набора инструментов (00:00 Berlin)

Main получила отдельный срез 567a4c0 (V-149 A3 — подключение выбранных инструментов). Слияние в изолированную ночную ветку f8029b8 прошло без конфликтов. Новый набор инструментов и установщик — работа другого исполнителя, не результат ночной разработки. На объединённом коде 110 Python-проверок (фальшивые клиенты/локальные Git-фикстуры kit, agent_setup/clients, MCP, представления и страницы) прошли.

Выявлена конкретная новая щель: подключённый владельцем kit появился в project_brief, но отсутствовал в первом agent_entry. Добавлена ограниченная сводка connected_tools исключительно в полном проектном scope: имя, назначение, вид, последнее проверенное состояние (не обещание живого подключения), количество; до 12 карточек, без команд, приватных конфигов или разрешения установить ещё инструменты. Discovery-ответ не раскрывает набор. Воспроизведение было красным, затем 7 целевых проверок (включая настоящее stdio из искусственного конфига и подключение локального набора на fake-клиентах) прошли. Повторный реальный headless сценарий передач/приёмки и сохранения формы на новом UI также прошёл. В клиентских настройках пользователя ничего не меняли; настоящую модельную сессию не запускали.


## 14. Symbolic queue labels and duplicate identity (04:30 Berlin)

Reproduced against the read-only parser of the real TASKS.md: BB-AGENT-ENTRY-RESUME was exposed as 75fa1257, and the same human label could be taken independently in the journal. Title edits also generated a new hash while old work remained active. Four synthetic regression tests failed on the previous candidate; all passed after the repair. The final focused group had 67 passing Python tests, including six identity tests (ordinary alias, existing literal legacy claim, rename after queue polling, rename before a snapshot for a new claim, duplicate current label, split historical claims).

Do not migrate the canonical Markdown IDs or rewrite any journal/snapshot. New checked claims record the multi-segment owner label; read-only entry exposes the effective existing ID, suppresses duplicate candidates, and redirects explicit references to the original task/checkpoint. Writers use the same guarded identity check before take, check and result; with ambiguous labels or competing history, fail closed and ask the owner to reconcile. Existing history is preserved, including old literal labels and old hashes found in prior snapshot or queue events. Ordinary numeric IDs remain on existing parser rules. This is a conservative compatibility guard, not a complete migration to symbolic IDs; an old renamed hash with no recorded relationship cannot be reconstructed, and matching is limited to recognizable current canonical queue labels. No real queue was changed. Main advanced separately with projection documentation; integration remains isolated.


## 15. Coherent first entry while journal writers are active

A deterministic test inserted a new claim just after the brief read; the previous entry accepted mixed journal generations, and another test confirmed that sustained concurrent changes were not detected. Both failed. The new implementation captures the journal before and after the read-only brief/pending/identity views, retries once when the append-only history changes, and returns a bounded `state=stale` with no candidate/claim advice if the second attempt also changes. No writer lock is held during inspection and the entry does not acknowledge or append anything. A third test verifies pending count and ownership agree when a claim arrives precisely after the pending read. `journal_revision` reports the last visible event only, not a private event or a filesystem revision. Closed rows are included internally in symbolic identity checking so a duplicate label in completed history cannot be advertised as a free task. 57 focused Python tests passed (snapshot, identities, MCP, cold config, shared view, connected kit); no live project was changed. This protects cooperating append-only journal writers, not simultaneous arbitrary edits to product files.


## 16. Direct queue polling cannot roll back a newer observation

Reproduced: the older poll read the canonical queue before taking its lock, then a later poll noticed the new T2, journalled it and advanced the snapshot. The older poll acquired the lock last and appended a phantom queue_removed for T2, reverting the snapshot. A deterministic interleaving test failed with [queue_added, queue_removed] instead of one queue_added. Moved canonical queue read into the shared journal/snapshot critical section (no external tools or execution inside it). The test now confirms one added event, correct durable snapshot, and no new events on the next poll. 62 related Python tests passed, including identity, entry, corruption, and claim checks. Owner file edits themselves remain external to the cooperating poll lock, and are observed on the next poll.


## 17. Owner decisions and legacy result-only clients preserve task identity

Two failures reproduced: an owner could cancel the unused literal alias while a hashed task was still active, and a legacy result with no preceding take lacked the checked stable queue label, so a title edit could disconnect it before the next snapshot. Guarded cancel/review and stamped the label at the checked result/evidence boundary, not from caller-provided arbitrary fields. Existing owner cancellation of an exact historical ID in split history remains allowed; it does not merge or grant either disputed branch. 101 targeted Python tests passed (identity, claim/view, changes, manual UI/API, runs, real MCP). The earlier headless synthetic Studio smoke after §16 also passed all eight assertions. No live project/queue was changed. A complete historical ID migration remains deliberately separate.


## 18. Real fresh-agent cold audit (05:00 Berlin)

User explicitly requested an independent agent from clean context and a defect specification. Ran one real agent through the generated generic Claude Desktop-style MCP config against a wholly synthetic local calculator, no prior BB knowledge or project context. It independently discovered T1 and owner note, correctly halted at misleading read-only/proposed descriptions, then after explicit simulated owner authorization took T1, used the approved check, saved checkpoint, restarted its MCP session after an owner requirement edit plus a third candidate, resumed the same claim, reread/ACKed new changes, ran updated check and submitted only T1. Verified underlying journal: exactly 1 take, 2 evidence, 2 checkpoints, 1 result for T1; no T2/T3 take, pending=0, awaiting_review/state_unknown, decision=null. No owner acceptance of unbound evidence. The concrete discoveries (read-only mapping wording, non-Git state-binding warning, direct detail edit omitted by snapshot, journal-count vs not-yet-imported queue changes) and acceptance criteria are in [2026-12-23-agent-entry-cold-audit.md](2026-12-23-agent-entry-cold-audit.md). This is an actual independent model via generic MCP, not a real Claude Desktop model session or live production integration.


## 19. Cold audit fix COLD-03: requirements edits now journalled

Seven regression cases initially failed. Full source fingerprints of task detail/title (not display truncation), independent `detail_changed`, incremental snapshot compatibility and crash-idempotency added. New tests include nested checkbox continuation, tables, keyed headings, details beyond preview, old snapshots, different detail after failed snapshot, moved line after failed snapshot, long pending feed. 61 then 46 focused Python tests passed (overlapping suites). See the audit spec for limits and acceptance requirements. No production queue touched.


## 20. Cold audit COLD-01/COLD-02 interface and unavailable queue

Four initial contract tests failed on read-only wording, missing queue, real MCP/CLI non-Git binding and output classification. Clarified both brief forms and entry, source/mapping/access states, withheld candidate claims for unreadable source, exposed execution binding directly in MCP/CLI/evidence and qualified workflow/help. Broader group had 79 pass + one remaining misleading workflow phrase; fixed that phrase, then 17 focused tests passed. Non-Git state remains unknown without a future explicitly approved scope; no acceptance implied. See cold-audit spec.


## 21. Cold audit COLD-04: read-only direct-queue delta and unknown-source notice

Shared deterministic queue-delta reducer for snapshot import and read-only entry. Three red regressions (pre-import count, persisted journal before failed snapshot, unavailable queue MCP/hook); 57 targeted tests passed. Journal pending count remains separate, unjournaled count is exact against the observed snapshot/journal where known, otherwise null. No writes in entry, pending import still required; CLI `--json` retains array contract with notice on stderr. Audit spec updated. No real queues changed.


## 22. Repeat cold audit and mutated-check fencing (05:20 Berlin)

Second fresh independent agent on e7a82fb resolved assignment scope without asking about read-only, saw non-Git evidence warning directly, saved and read back exact checkpoint. A separate direct T1 detail edit plus T3 candidate yielded two unjournaled deltas before import and 3 pending after; the journal proves detail_changed and queue_added, original claim/checkpoint still active. External executor approval refused second-stage execution despite follow-up; no bypass, no false submit or acceptance claim. See cold-audit spec for full record. During state-binding review reproduced two false `checks_passed` cases from prior state when mutation/unknown binding flags were ignored. Reducer now preserves and excludes invalid binding, real Git process that edits a file and subsequent restoration remains not_checked. 64 targeted Python tests passed. No live project modification.


## 23. Non-Git scoped evidence core (COLD-02 P1)

Built a bounded file-state core for explicitly owner-approved product-relative regular files only, no recursive scans or implicit state grant. Git ancestor roots outside registered product are excluded; known contained Git still works. Scope captures checked pre/post file identity, bytes, config approval identity and budgets; a result is qualified as owner-approved file-scope evidence, not proof of the whole project. Initial synthetic tests reproduced Windows difference between path and handle ctime; corrected cross-handle comparison and same-kind consistency. 11 focused tests passed after correction. Owner CLI/API/Studio configuration and additional integration checks are next; no real project file scope approved. See cold audit §COLD-02 P1.


## 24. Non-Git scope owner interface and browser smoke

Added explicit owner API, CLI and Tools/Checks UI (literal files, budget, approve/clear, stale approval ID, persisted draft). Agent entry/brief bounded read-only metadata; no agent mutation tools. Three focused API/CLI/reapproval tests passed. Extended headless synthetic Studio smoke passed all ten assertions, including scope approval/clear and draft preservation; old handoff/recovery paths still pass. No external requests or live product edits. Broader integrated regression is the remaining check before handoff.


## 25. Integration with the new Path tab (main 2912aef)

Committed main independently added the Path stage-work model and placement UI, plus projection docs. The three merge conflicts were resolved in the isolated candidate: keep the new `stage_work.task_rows`/`named_stage` as the single task read model, port claim-conflict/cancelled status handling there, keep both `stage-work.js` and `task-claims.js`, render both the Path picker and the guarded claim controls, disallow placement picker on an unhealthy journal. New implicit stage words from take/result are filtered using claim history; a late result of the replaced writer cannot relocate the task, recovery from disputed claim does not invent an inherited stage, and explicit owner placement still wins. Main's existing test expected the second identical take to make a new stage word after the owner withdrew the old placement. That would violate the idempotent take contract: updated the test to assert the retry is unchanged and use the explicit new `place_tasks` action for placement. Added corresponding MCP entry guidance. Placement is metadata, not an assignment/priority grant.

First integration suite observed the expected repeat-take conflict and later a non-reentrant lock problem in the new placement guard (11 failures and 93 passes, not a successful run). Fixed by reducing route using the already validated journal snapshot under the single writer lock, avoiding a nested lock. Also reject corrupt or changed journal and stale plan/unknown queue before placement. The focused rerun passed 19 tests: original Path work plus four new guards (stale stage binding, explicit owner word, historical conflict recovery, corrupted journal and interleaving plan replacement). The full integrated selected regression and headless smoke still pending at this checkpoint. Main worktree/index never touched; merge only incorporates committed snapshots into the night branch.


## 26. Integrated regression and evidence coverage (05:50 Berlin)

The candidate at merge 55b29be passed all 269 selected Python tests (24 suites, not the whole repository) and 13 JS tests; optional pytest timeout plugin warning only. Both new Path scripts passed syntax checks. The expanded isolated Chromium handoff/owner scope scenario passed all 10 assertions again after integration. The broader human-only Studio scenario is running.

Two concrete red regressions after the non-Git scope addition: a check explicitly running check.py outside the owner-approved scope could bind to calc.py alone; and an identical commit in two sibling Git repositories could lend its check from one copy to another. Both now refuse the verdict. Non-Git check observes literal existing product-relative/absolute argv files, including option=value, in the approved cwd before and after execution; local unapproved/private/linked input yields unknown, exit code remains visible. No reads outside product and no dependency tree scan. Qt/Unity/Blender or other implicitly loaded inputs still must be selected by the owner; never interpret this as whole-product proof. Git states include normalized product-relative repo_root; known old-to-old evidence remains unchanged, legacy checks versus new states require fresh execution. Two negatives plus positive same-repo nested cwd and approved option-file tests pass. Broader 106-test regression gave 105 pass and one subprocess ModuleNotFoundError because PYTHONPATH was absent; the isolated failed test passed when given explicit checkout src. The human-only browser scenario failed after its capability workflow: Questions tab never appeared in Tools view. The new read-only evidence scope panel was counted as an open editor and blocked register redraw; next fix and rerun required. No live projects modified.


## 27. Browser regression: read-only scope must not block other tabs

The extended human-only Studio browser test initially passed capability operations but never showed Questions on reload while the Tools tab was open. Root cause: a read-only evidence-scope card used the same CSS class as open editors, and pageBusy deferred all register redraws. Marked the display-only card, exclude only that card (not an actual editor), retain draft protections. New deterministic browser test delays the real registers response 2 seconds after reload in Tools and checks the Questions tab still appears. 11/11 assertions in actual isolated Chromium passed.

Broader human-mode replay then reached the old timeline fixture and refused a late tester result on a task already accepted under the owner's claim. This was the correct new behavior, not a UI failure. Updated only the synthetic setup to explicitly return the exact accepted result, save owner's checkpoint, transfer to tester, and use the new claim ID for the timeline history. The full actual human-only browser run passed 20/20 assertions, covering capability setup, questions, manual task evidence, return/review, reload, timeline search and image preview, Path placement + unsaved report, mobile navigation, no external requests/page errors, untouched synthetic product. This is not a production Studio test.


## 28. Approved check identity and accepted first-generation write fence

Three red regressions: the approved check ID admitted a different working directory; same argv across distinct approved directories selected the first arbitrarily; passing check in another approved directory overwrote a failing result in the common reducer. New command resolver demands exact ID when argv is ambiguous, cwd is an assertion not an override, journal carries check_id and result grouping separates IDs (legacy retains argv grouping). Exact current owner decision remains independent. A fourth red case established first-generation holder could overwrite its own already accepted submission; new writes and checks now require owner return, same as later generations. Existing historical events remain intact, current owner observations are not automated checks. See COLD-06/07 in audit spec. Broad regression: 152/153 passed, the old manual resubmit test expected silent reopen. Updated only that test to assert HTTP 422 and no new events before an explicit owner return, then reran it successfully. Separate real stdio MCP/CLI adapter test passed: ambiguous argv and wrong cwd refused without journal writes, exact approved check bound correctly, report accepted by owner, delayed report/check refused. No real product changed.


## 29. Integrated 278/278 and one visible task identity

The clean 9e431ad candidate passed 278/278 selected Python tests (28 suites) after the owner-check and accept fences. A previously recorded 269 pass run concerned an earlier integration, not additional unique tests. Optional timeout plugin warning only. Main 2912aef remained untouched.

Seven concrete failures were then reproduced across the identity read model. An owner renames a symbolic task already claimed under an older hash: the checked writer blocks the new hash, but the entry showed the old ID as a bare journal item without the new title/detail/location; the accepted old result became not-in-queue; task_status via a real MCP treated alternate ID as free, and an ambiguous label as free; compact brief/Studio showed the new raw ID, Path hid the active historical identity or displayed the wrong ID, and removing a still-active task hid it from Path. The new shared read-only projection preserves the writable history ID and actual current source row (queue_row_id), maps notes/placement views without modifying journal targets, refuses ambiguous status and placement, and keeps removed active work visible. All seven new targeted regressions pass; broader targeted 127/127 Python passed. 13 JS tests and both script syntax checks passed. Actual headless handoff scope 13/13 including renamed task and alias note in same card, and duplicate identity no take; full human-only Studio 20/20 passed. One intermediate headless run had a DOM detach timeout during the ordinary handoff and did not finish; a subsequent unchanged run passed, so do not claim the intermittent timeout cause was eliminated. Initial rename assertion was adjusted for parser stripping trailing punctuation. Explicit raw queue snapshots remain unchanged and alias writes still require the stable ID.


## 30. Third independent cold agent succeeds with bound non-Git evidence

After d39722f, committed main snapshot 73645f9 merged cleanly only into isolated candidate 6714919 (26 own commits, 4 merge commits). A real fresh-context agent using normal generated Claude Desktop-style MCP config independently resumed an already assigned renamed symbolic task, accounted for new owner requirements and candidates, selected correct of two identical approved command texts by cwd, modified only calc.py, ran the scope-bound verification, saved new checkpoint under same generation and submitted awaiting_review. Journal independently confirms 1 take, 2 checkpoints, 1 known bound evidence and 1 result; pending 0; no competing or new candidate claims; checks_passed scoped to two owner-approved inputs, decision null. Initial fixture preparation had literal backslash-n bytes; agent correctly reported it and waited for owner fixture correction, not altering checks. See COLD-09 spec for exact evidence and two remaining readability observations: raw rename notice/ack may confuse, and tester guessed tool_help was not exposed. Readback from same fake config returned 62 tools, no pagination, tool_help present; tester confirmed terminal output was truncated and withdrew that observation. No missing-tool defect. Next improve the real pending alias notice; no real client/model/deployment or production project touched.

Integrated main 73645f9 + identity candidate 6714919: final selected 285/285 Python tests (29 suites), optional timeout config warning only. Added [short acceptance and migration handoff](2026-12-23-agent-entry-handoff.md) to help owner and new agents pick up without reconstructing the conversation.


## 31. Agent feedback and explicit owner return

Pending identity notice now describes alternate raw queue references without changing raw events/ACK IDs; CLI --json keeps its array, sends notice to stderr. Real third-agent terminal display had cut off the long JSON schema output, not missing tool_help; compact actual names collected from the same registration code and exposed in agent_entry, no tool execution or new access. Current check includes actual MCP lists, discovery/profile, and no new grants.

Reproduced separate owner-return route defect: accepting all three sequential stages and returning the first still yielded done=true. Added explicit accepted task/stage UI return of exact current result and new decision; headless 15/15 and full human Studio 21/21 passed on initial implementation. Broad 123/124: legacy plan-rebuild test correctly caught an overbroad closure rule, which would violate existing acceptance-by-ID on newly inserted steps. Refined to suspend dependent completion only after a valid owner return from accepted (recorded by shared claim reducer until reaccepted). Existing downstream decisions and plan-rebuild acceptance retained. Subsequent targeted regression 85/85 passed, including original C.1, explicit reopen, rename back, dynamic project/discovery profiles and actual restricted profile MCP. After clean merge of committed main 223b1d1 (thing cards + heavy queue) the full actual browser smoke again passed 15/15 and 21/21, JS 13/13, no external requests/page errors. See COLD-10 spec.


## 32. Integrate the new production card and heavy-queue contract

Merged committed main 223b1d1 into isolated candidate bc9ae06 without conflicts; main itself unchanged. The new project MCP tools find_cards / thing_card / fill_card, card event kinds, and heavy job queue are from main, not night work. Dynamic entry inventory automatically follows the actual registration. Project workflow now points to existing cards before creating a thing, preserves owner-filled fields, and states a queued heavy job waits for available resources by itself (no duplicate or forced start). Discovery/profile do not expose project-only card editing. 31 selected regression tests passed including actual MCP card read/fill, owner field priority, mocked wait-for-memory/only-owner override/light job and bar waiting count, no actual GPU model. Headless 15/15 +21/21 and 13 JS passed on merged candidate.

Two new red entry tests: active production definitions were absent, and 18 approved checks were all listed without their approved working folder. Entry now provides bounded definition-only production summary (kinds/steps/count/inspect_with, no full conveyor/card/model scans), and first 12 check IDs with CWD, total count and list_checks pointer. Both new tests plus entry contract/snapshot, actual inventory, MCP/CLI parity and standard cold config: 14/14 passed. No actual product/card or job execution; new production metadata is not authority.


## 33. Integrated 304/304; independent evidence and stage write audit

The exact clean eb4e7e5 candidate passed all 304 selected Python tests (40 requested suite/test paths), including synthetic cards/heavy queue, previous entry/claim/route tests and real MCP/CLI transport; optional timeout plugin warning only. No full repository or live/GPU test. Independent read-only reviewer then pointed out two evidence false positives; three new tests reproduced them (ignored Git script, a new initially absent explicit argument outside file scope, same for Git ignored file). Separately root reproduced two stage submission failures: prerequisite returned during result scan and generic report_result bypass of blocked stage; planned for shared write boundary. See COLD-12/13. Evidence coverage patch initial five tests pass; additional test found a later check could supply evidence to an old submission whose explicit argument presence had differed. This requires binding the revalidated set to the actual report, not silently adding new proof to an older result. Current broad run has one existing check that rewrites code regression due interpreting Python inline script as a path on Windows; correct that argument classification rather than weaken coverage.


## 34. Границы доказательства после последнего независимого ревью

COLD-12: перед сдачей повторно проверяются явные argv/cwd, на которых выполнялась проверка; 116/116 + 7/7. COLD-14: скрытые Git-флаги и поздняя отрицательная проверка воспроизведены в 5 красных сценариях и исправлены. Не считать неполный scope целым продуктом и не подменять приёмку владельца.

## 35. Атомарная граница этапа и проверка по запросу

COLD-13: пять красных сценариев prereq return, plan replacement, generic MCP/owner manual submit и снятие слов владельца закрыты общим guard текущего маршрута перед подготовкой и при записи. COLD-15: новая версия запроса, привязка всех ответов к ней и подтверждение в том же журнале под lock. Current result содержит request ID для восстановления состояния при прерывании записи вторичной строки. Старый ответ не закрывает новый запрос. Приёмка остаётся отдельной.

## 36. Холодная Git-проверка через реальный MCP

COLD-16: реальный вызов said_stages_to_verify зависал при Git-обзоре впервые. Точная трасса показала subprocess.communicate на inherit stdin; non-Git аналог завершался. После stdin=DEVNULL прошло штатное stdio API. Дополнительный независимый холодный тест по запросу владельца запускается на отдельном синтетическом Git-проекте; результаты фиксируются после readback. Настоящие проекты не затрагивались.

## 37. Четвёртый холодный агент и последние улучшения входа

Свежий независимый контекст: штатный fake Claude Desktop config, Git-проект, actual stdio. Без пересказа истории обнаружены два owner-requested stages, корректно подтверждена файловая цель и опровергнуты требования (см. COLD17/18, точные IDs/вердикты). Ноль приёмок, ноль task take/правок и pending=0. Вход теперь явно показывает pending verification requests и последний отчёт, при отсутствии действующей/явно выбранной задачи после pending_changes рекомендует said_stages_to_verify. В compact brief и project_route отдельно видны FILE_REPORTS и automated verdict. Четыре red→green; 56/56 совместимых тестов после поправок. Перед ними полный выбранный exact abed68d регресс 394/394, чистый teardown. Main не изменялась. Повторный финальный объединённый прогон и headless нужны перед передачей.

## 38. Последний браузерный барьер

Exact fdf60df: 398/398 выбранных Python-тестов, чистый teardown; 13/13 JS. В финальном handoff один timeout на второй передаче, повтор с трассировкой прошёл. Изолированно воспроизведены и зафиксированы два конкретных пути COLD19: задержанный повторный open текущего проекта и ошибка повторного чтения стирают открытый draft. Исправление JS сохраняет форму при same-project reopen и при ошибке фоновой загрузки; явные успешные записи остаются reload. После исправления фактический headless handoff 17/17 (в том числе оба новых случая), полный ручной сценарий 21/21; JS 13/13, затронутые Python 23/23. Python исходники после exact 398 не менялись.
