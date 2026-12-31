# Курилка — закреплённый план сопоставления до/после

**Статус:** отдельный opt-in кандидат без eval engine, модели, выполнения проверок или автоматического применения улучшений. Направление RELAI/OpsHarness и результаты исследования передачи советов: полезность подсказки проверяется повторяемым предъявлением того же препятствия, не числом жалоб. Дизайн не утверждает причинность.

## Proposal и owner approval

Optional evaluation_plan (immutable proposal payload):
- case_id — точный текстовый ID сценария; conditions_id + conditions — заявленный фиксированный набор условий/входов; measure — что наблюдаем;
- baseline_observation_id — ID одного выбранного исходного observation, проверяется membership/source IDs; baseline_ref — точный текстовый ID исходной проверки/доказательства, не команда и не произвольное чтение;
- baseline_exposure = exercised | not_exercised | unknown; baseline_signal = present | absent | unknown;
- success_target = absent | reduced_or_absent; guard_success_criterion — что обязано продолжать работать (обычная задача, следующий шаг, штатное ограничение прав), отдельно от уменьшения жалобы.
Неизвестный baseline допустим как черновик, но owner approval требует exercised + present и явный criterion сохранения обычного поведения. Иначе нужен новый immutable proposal с установленным исходным проявлением; нет привязки/создания задачи из заведомо незамыкаемого approved плана. Новое создание/связь дополнительно проверяют это условие, существующие durable receipts не меняются. Старые proposals без evaluation_plan читаются с null (default только при чтении, не в сохранённом payload/digest). В штатной новой задаче план только контекст для обычных проверок, не новый инструмент или право.

## Owner comparison после обычной принятой сдачи

Если явное согласованное предложение с планом связано с обычной задачей, verify требует optional in legacy body comparison (для opted-in плана обязательно):
- proposal_id этой immutable принятой ревизии, case_id, conditions_id, baseline_ref точно соответствуют плану;
- after_ref отличается от baseline_ref и находится среди **выбранных** evidence IDs текущей принятой ordinary сдачи или разрешённых workspace refs с проверяемым SHA; native — обычное завершённое stage evidence. Произвольные ссылки не открываются. Baseline ID связывает исходное наблюдение, но его run/ref и сопоставимость условий остаются заявлениями, не системной аттестацией.
- conditions_match = same | changed | unknown; after_exposure = exercised | not_exercised | unknown; after_signal = present | reduced | absent | unknown; after_guard = passed | failed | unknown, guard_ref из выбранных текущих accepted evidence, guard_note (пояснение обязательно); note и существующее owner before/after/reason. При passed/failed нужен явный guard_ref; unknown без доказательства — inconclusive.
- Одно after или guard evidence не может быть повторно использовано как «новое» сравнение той же approved proposal: audit проверяет exact accepted after reference; повтор того же idempotency request возвращает исходный receipt. Новый независимый fixture/check evidence нужен для следующей попытки. Один артефакт может документировать оба признака в одной попытке, но следующая попытка требует свежего evidence; повторно истолковать ранее failed guard как passed нельзя.

Детерминированная классификация:
- guard failed → reported_regression (даже при отсутствии жалобы); guard unknown → inconclusive. Снижение сигнала не доказывает полезность, если обычный следующий шаг/доступ/защита стали хуже.
- explicit ordinary proof.verdict=checks_failed → ordinary_checks_failed (opt-in plan only), даже при ручной ordinary acceptance и заявленных absent+guard passed. Manual not_checked/state_unknown не переименовываются в checks_passed.
- baseline не предъявил препятствие, исходный сигнал не present, условия отличаются/unknown, после не предъявлялся сценарий или сигнал неизвестен → inconclusive;
- после exercised+same, signal present → still_present; reduced → reported_reduced; absent → reported_absent.
- Согласованная цель достигается по заявлению только при passed guard и reported_absent либо passed guard и reported_reduced при заранее принятой reduced_or_absent цели. Это не автоматически выполненная проверка, не причинное доказательство и не метрика времени/стоимости. Для причинного вывода в будущем нужен отдельно зарегистрированный control_case_id/holdout независимых сопоставимых сценариев; здесь его не имитируем.

В любой попытке нужна штатная **текущая** обычная owner acceptance и прежний C guard (journal/native JSON lock, точный proof token, evidence scope/SHA). Если compare inconclusive/still_present/reported_regression/ordinary_checks_failed/недостаточное уменьшение, append compare_result в существующем audit; issue остаётся LINKED или REOPENED, не VERIFIED и не RESOLVED. Видно последнее сопоставление/исходный план, можно оставить связанную проблему открытой, уточнить факты, получить новое обычное доказательство и повторить. Если согласованная цель заявлена достигнутой, только явная owner verify записывает VERIFIED, затем отдельное owner resolve. Никаких изменений обычной задачи, её claim, статуса, order или checkpoint из сравнения. Старый no-plan путь C и его точные receipts сохранены. История попыток и устаревшие доказательства не удаляются.

## Входы и UI

Общий proposal payload через owner Studio/HTTP/CLI/full project MCP; tool_help(feedback) описывает план. UI checkbox «Закрепить воспроизводимый план до/после», отдельные exposure и signal, выбранный source observation, case/conditions/baseline refs и обязательный guard criterion. При unknown baseline виден отказ approval с объяснением. Owner verify при связанном плане показывает exact pinned fields и новую after evidence, conditions/exposure/signal, guard result/ref/note. При inconclusive или reported_regression нет кнопки resolve; историю видно в карточке. HTTP /api/feedback/issues/{id}/verify принимает comparison только при связанном актуальном approved плане. Агент получает план и comparison read-only из feedback_get; новых owner or execution capabilities нет.

## Проверки

- Red→green: core evaluation tests, классификация (непредъявлявшийся сценарий, отсутствие baseline, неизвестный сигнал/условия, остаётся препятствие, допустимое/недопустимое уменьшение, отсутствие после); exact approved case/conditions/baseline, проверяемая accepted evidence, повтор after ref под новой декларацией запрещён, inconclusive receipt не ставит VERIFIED/RESOLVED; fresh after/guard evidence и отдельная owner запись. COLD01-like negative: сценарий предъявлен, жалобы нет, но следующий шаг недоступен → reported_regression, не VERIFIED; прежний failed guard_ref нельзя переобозначить passed даже с новым after_ref. Дополнительно черновой unestablished baseline не approvable, новая revision с established baseline — approvable.
- Реальный synthetic headless B + recurrence + authority + evaluation: manual proposal с планом, owner approval/create ordinary task, независимые manual evidence records, обычная owner acceptance; первая not_exercised попытка inconclusive без кнопки resolve, вторая exercised + signal absent + guard failed → reported_regression без closure, третья fresh evidence с guard passed → отдельные owner verify/resolve; product and ordinary journal unchanged by feedback. No external traffic/AI.
- Native owner manual path uses ordinary completed stage evidence and exact accepted JSON; no agent access native-only project (existing boundary). Old C tests no plan continue to check exact proof, stale/returned acceptance and races. Не проверено применение на реальном проекте и причинный эффект.

- Финальные synthetic регрессии новых срезов: 55/55 (proposal, authority, evaluation, C, recurrence; до узкого additional checks_failed guard), full headless all feature flags 25/25, включая unestablished baseline draft, silent regression negative, native lost response и duty unavailable. Отдельный red→green actual ordinary Git fixture: штатная проверка с ненулевым exit, proof.verdict=checks_failed; owner ручная acceptance и заявленные absent+guard passed не ставят VERIFIED (ordinary_checks_failed).
