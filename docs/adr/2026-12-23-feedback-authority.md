# Курилка — предмет исправления и заявленная уверенность

**Статус:** отдельный проверенный кандидат, не применяет изменения. Направление Retro authority-first: сначала явно назвать объект предложения и сведения, а не править произвольный первый найденный файл.

- Optional correction_target = {kind, reference}; kind = tool | skill | project_rule | harness | workflow | docs | canonical_source. reference — точная однострочная текстовая ссылка/ID до 240 символов. Не команда, не путь для открытия, не вычисление прав. Вне допустимого scope ничего не читается. Поле write_scope остаётся предлагаемым текстом; фактическое право определяется штатной принятой задачей и авторизацией.
- Optional evidence_confidence = unknown | fact | reproduction — **заявленная** уверенность автора, не независимая проверка и не owner acceptance. fact/reproduction требуют confirmed_facts; reproduction дополнительно требует reproduction=reproduced. Неопределённость допустима. Старые proposals показываются с unknown и без цели; defaults добавляются только при чтении, ни нормализованный request digest, ни исходный payload/receipt не переписываются.
- Новая цель/уверенность при новом предложении — новая immutable revision, предыдущая approval становится исторической по штатным CAS. При явном одобрении и создании ordinary task точная цель/уверенность записываются как контекст с пометкой «не разрешение на запись». Резервация сохраняет exact payload для retry, никакого self-apply или автоматического изменения правил/skills/harness.
- Действует на общий UI/HTTP/CLI/MCP proposal payload, описание в tool_help(feedback). UI отдельно показывает тип цели, текст ссылки/неопределённость; ввод обоих полей или ни одного. No arbitrary links or executed commands.

## Проверки

- Red→green: 9 synthetic tests: legacy receipt exact after new revisions, history defaults only on read, changed target same key rejected; malformed kind/extra authorization key/newline/empty ref and overstated confidence rejected; explicit owner approval and normal task append preserve exact target, scope and confidence but not grant new authority. Queue/product unchanged before owner action, create retry returns same task.
- Actual headless BB_FEEDBACK_SMOKE_B=1 BB_FEEDBACK_SMOKE_AUTHORITY=1: manual structured proposal with literal reference, named confidence, owner exact approval, explicit normal task creation and existing link; 14 scenario checks including A lost-response, no external traffic/AI/JS errors/product change.
- Real owner acceptance remains outside this synthetic fixture.
