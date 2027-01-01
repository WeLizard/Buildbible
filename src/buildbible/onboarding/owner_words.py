"""What a refusal of the services says to the owner.

The services speak to agents and answer in English: the text goes back into the agent's work as it is, over MCP and the
CLI. The Studio is read by a person, so on the HTTP border (``server/app.py``) the same refusal becomes a plain Russian
sentence that says what to do next; so does the reason a check could not be tied to the files, in the history of a task.
A text without a rule goes through unchanged; ``tests/test_owner_words.py`` keeps the services that have rules covered.
"""
from __future__ import annotations

import re
from typing import Any, Callable, List, Tuple, Union

CHANGED = "Пока страница была открыта, это изменилось. Посмотрите заново и повторите."
OWNER_ONLY = "Это решает только владелец проекта."
JOURNAL = "Журнал проекта повреждён, поэтому ничего не записано. Попросите агента его проверить."
NO_ACTION = "Такого действия здесь нет. Обновите страницу."

STATUS = {"cancelled": "Задача отменена. Сначала верните её в список.",
          "accepted": "Работа по этой задаче уже принята. Чтобы продолжить, верните её на доработку.",
          "conflict": "За эту задачу взялись двое. Сначала решите, кто её делает.",
          "awaiting_review": "Работа сдана и ждёт вашего решения. Сначала примите её или верните.",
          "free": "Эту задачу сейчас никто не делает. Обновите страницу.",
          "active": "Эту задачу уже делают. Обновите страницу.",
          "returned": "Работу вернули на доработку. Обновите страницу."}
FIELDS = {"next_step": "Что делать дальше", "summary": "Что сделано", "revision": "Где лежит сделанное", "reason": "Почему",
          "claim_id": "номер работы", "title": "Заголовок", "actual": "Что получилось", "expected": "Как должно быть",
          "steps": "Как повторить", "workaround": "Как обошли", "component_id": "Где это", "version": "Версия",
          "text": "Текст", "task_id": "Задача", "solution_version": "Версия", "instruction": "Что запомнить исполнителям",
          "confirmed_facts": "Что известно точно", "hypotheses": "Догадки", "proposed_change": "Что изменить",
          "write_scope": "Что можно менять", "acceptance_criteria": "Как понять, что исправлено",
          "alternatives": "Другие способы", "risks": "Что может пойти не так", "estimated_effort": "Сколько работы",
          "before": "Как было", "after": "Как стало", "note": "Примечание", "guard_note": "Что проверили",
          "successor": "Кто продолжит"}


def _who(actor: str) -> str:
    return "вы" if actor == "owner" else "агент " + actor.removeprefix("agent:")


def _held(m: re.Match) -> str:
    who = _who(m[1])
    return ("Эту задачу делаете вы сами." if who == "вы" else f"Эту задачу уже делает {who}.") + " Передать её другому можно в карточке задачи."


def _field(m: re.Match) -> str:
    name = FIELDS.get(m["name"], m["name"].replace("_", " "))
    return f"Заполните «{name}», не длиннее {m['limit']} знаков."


Said = Union[str, Callable[[re.Match], str]]
# In this order; the first that fits speaks.
RULES: List[Tuple[re.Pattern, Said]] = [(re.compile(p), said) for p, said in [
    # who does the task
    (r"claim refused; task is (\w+)", lambda m: STATUS.get(m[1], CHANGED)),
    (r"already held by (\S+?);", _held),
    (r"result awaits owner review", STATUS["awaiting_review"]),
    (r"owner accepted this result", STATUS["accepted"]),
    (r"^Task is (\w+); reload", lambda m: STATUS.get(m[1], CHANGED)),
    (r": (cancelled|accepted|conflict|awaiting_review|free); reload", lambda m: STATUS[m[1]]),
    (r"active claim has a different stage", "Эту задачу уже делают на другом этапе маршрута."),
    (r"only its current holder can release", "Отпустить задачу может только тот, кто её делает."),
    (r"successor is already the holder", "Этот исполнитель и так делает задачу. Выберите другого."),
    (r"checkpoint refused", "Запись не сохранена: эту задачу сейчас делает кто-то другой. Обновите страницу."),
    (r"Confirm that prior writers stopped", "Отметьте, что прежние исполнители остановлены."),
    (r"recovery is only for a conflict", "Здесь это не нужно: задачу можно просто передать другому."),
    (r"accept and return must name the result", "Не указано, какую работу вы принимаете или возвращаете. Обновите страницу."),
    (r"ambiguous queue identity (\S+?);", lambda m: f"В списке задач несколько записей с кодом {m[1]}. Оставьте одну, и работу можно будет продолжить."),
    (r"alternate queue identity for \S+; inspect task_status for (\S+?),", lambda m: f"Эта задача уже идёт под кодом {m[1]}. Откройте её."),
    (r"Alternate or disputed queue identity", "У этой задачи в списке несколько кодов. Оставьте один и повторите."),
    # the journal and the list
    (r"(damaged( or changing)?( event)? journal|journal( is)? damaged|journal unavailable|journal is not a regular file|Malformed event envelope)", JOURNAL),
    (r"(queue unreadable|queue unavailable)", "Файл задач проекта не читается. Проверьте его и повторите."),
    (r"is locked$", "Журнал проекта занят другой записью. Повторите через несколько секунд."),
    (r"journal changed during", "Журнал менялся, пока его читали. Повторите."),
    # files that prove work without git
    (r"Select one to (\d+) explicit files", lambda m: f"Выберите от одного до {m[1]} файлов проекта."),
    (r"(explicit relative file path|literal product-relative files)", "Пишите путь к файлу от папки проекта, без звёздочек и «..»."),
    (r"Duplicate evidence input", "Один и тот же файл указан дважды."),
    (r"Evidence budget must be", "Укажите допустимый объём файлов: от 1 байта до 512 МБ."),
    (r"(No registered product|Registered product is not a directory)", "Папка проекта не найдена."),
    (r"Linked or reparse evidence input refused: (.+)", lambda m: f"«{m[1]}» — ссылка на другое место. Укажите сам файл."),
    (r"lies outside the allowed non-private product: (.+)", lambda m: f"«{m[1]}» лежит вне проекта или закрыт для показа."),
    (r"Evidence input is not a regular file: (.+)", lambda m: f"«{m[1]}» — не файл."),
    (r"(vidence-scope configuration|no valid owner approval)", "Список файлов для проверки повреждён. Составьте его заново."),
    (r"Evidence input missing or unreadable", "Какого-то из этих файлов нет, или он не читается."),
    (r"(exceed the approved byte budget|exceeded the byte budget)", "Файлы больше разрешённого объёма. Уберите часть файлов или увеличьте объём."),
    (r"(needs reapproval after a product move|Registered product moved)", "Папка проекта сменилась. Подтвердите список файлов заново."),
    (r"exceeded the time budget", "Файлы читались слишком долго. Выберите меньше файлов."),
    (r"(Evidence input changed|evidence scope changed during capture|Evidence changed|Comparison evidence changed)", "Файлы изменились, пока их читали. Повторите."),
    (r"Confirm the exact evidence scope", "Подтвердите список файлов."),
    (r"(check input|scope changed before check|evidence root|Git root|evidence state|check coverage|Check coverage|evidence scope is invalid|Evidence scope cannot be read|evidence input is missing|matching checks)", "файлы, с которыми работала проверка, не удалось точно определить"),
    (r"(No Git state|state unavailable)", "у проекта нет истории Git, и список файлов для проверки не задан"),
    (r"Recorded check has no exact identity", "Прежняя запись о проверке неполная. Запустите проверку ещё раз."),
    # the smoking room: who may do what
    (r"(Only the owner|Only owner|Expected owner or agent)", OWNER_ONLY),
    (r"(remove credentials or binary)", "Похоже, в тексте есть пароль, ключ или кусок файла. Уберите их и отправьте снова."),
    (r"^(?P<name>\w+)(:| must be) .*?(?:up to|at most) (?P<limit>\d+) char", _field),
    (r"(Link needs exact|Create needs exact|Verification requires exact|Reopening requires exact|Resolution needs current)", "Заполните все поля формы. Если они заполнены, обновите карточку: она могла измениться."),
    (r"(revision changed|revision is stale|Proposal revision|changed; reload|changed since|reload before|reload task_status|assignment changed|checkpoint changed|Stage result guard)", CHANGED),
    (r"(Creation key already used|Idempotency key already used|already reserved; use the original|Task creation is reserved)", "Такая запись уже начата. Обновите карточку и закончите начатое."),
    (r"Merged issue is historical", "Эту жалобу объединили с другой. Откройте ту."),
    (r"already links to (ordinary|another) task", "У этой жалобы уже есть задача."),
    (r"(not found in authorized|Observation not found|Proposal not found|issue ID|observation ID)", "Этой записи больше нет. Обновите список."),
    (r"(No current owner approval)", "Сначала одобрите это предложение."),
    (r"(Evaluation baseline not established|Approved evaluation baseline needs)", "В плане проверки не записано, что помеха была и что должно работать дальше. Сохраните предложение заново с этими сведениями."),
    (r"(immutable approved plan has no|requires a matched comparison|No explicitly approved evaluation plan)", "План проверки в одобренном предложении неполный. Нужно новое предложение с планом."),
    (r"(Comparison must use the exact|Comparison requires exact|Unknown comparison)", "Сравнивать можно только тот же случай в тех же условиях. Проверьте поля сравнения."),
    (r"(distinct after reference|already been compared|Guard reference must|guard outcome needs)", "Нужна новая запись о проверке из принятой работы, а не та, с которой сравниваете."),
    (r"(Approved evaluation needs a matched)", "Проверка не показала, что помеха ушла. Закрывать жалобу рано."),
    (r"(Evidence is not part of|Select result evidence|distinct bounded evidence|Native evidence uses|no bounded content hash|Evidence resource revision changed)", "Выберите проверку из принятой работы или файл проекта, который можно прочитать."),
    (r"(acceptance changed|acceptance unavailable|Verification is historical|needs a new ordinary accepted)", "Приёмка задачи изменилась. Посмотрите задачу и проверьте исправление заново."),
    (r"(Reopen a resolved issue|Only verified/resolved)", "Сначала откройте жалобу снова."),
    (r"Owner closed the issue", "Жалоба закрыта вами. Чтобы предлагать дальше, откройте её снова."),
    (r"Link an ordinary task first", "Сначала свяжите жалобу с задачей."),
    (r"(merge an issue into itself)", "Нельзя объединить жалобу с ней самой."),
    (r"(observations to split|Split must leave)", "Отметьте часть сообщений: хотя бы одно должно остаться в этой жалобе."),
    (r"(distinct source observations|belongs to another or historical issue)", "Выберите сообщения этой жалобы, на которых основано предложение."),
    (r"(correction target|Correction target)", "Укажите, что именно менять, одной строкой."),
    (r"(State the confirmed facts|State facts or explicitly)", "Напишите, что известно точно, или отметьте, что это догадка."),
    (r"(Separate reproduced|Reproduction confidence|Evidence confidence|Unknown confidence)", "Отметьте, удалось ли повторить помеху."),
    (r"(Evaluation plan needs|Evaluation identifiers|Evaluation baseline observation|Unknown evaluation)", "Заполните план проверки целиком: случай, условия, как было и что считать успехом."),
    (r"(shorten proposal|exceeds supported length)", "Предложение слишком длинное для задачи. Сократите его и одобрите снова."),
    (r"(registered destination|destination project|cannot link across scopes|does not exist in this destination|registered owner task service|native task creation is not supported)", "В этом проекте так нельзя. Выберите другой проект или уже существующую задачу."),
    (r"(authorized feedback scope|Choose an authorized|Workspace resources require|requires an available registered|requires a connected companion|project metadata|Project unavailable|Project registry mismatch|scope unavailable)", "Проект сейчас недоступен. Обновите страницу."),
    (r"(Narrow the)", "Записей слишком много. Выберите один проект."),
    (r"(Clarification requires text)", "Напишите, что добавить."),
    (r"(eight authorized resource|scoped workspace resource)", "Прикладывать можно не больше восьми файлов проекта."),
    (r"(storage unavailable|store schema|Feedback path unavailable|Feedback store)", "Хранилище жалоб не отвечает, ничего не записано. Повторите чуть позже."),
    (r"(lease|analysis batch|owning analysis agent|Batch up to|review token|review revision|launcher returned)", "Этот разбор уже ведёт или закончил другой агент."),
    (r"(feedback-only adapter)", "Сам по расписанию разбор пока не работает: безопасного запуска для него ещё нет. Ничего не включено."),
    # a finished run looked through for trouble
    (r"(Run not found|Invalid run ID|[Rr]un metadata|Run trace)", "Запись этого запуска не читается, поэтому разбирать нечего."),
    # tasks written into a project
    (r"([Nn]ative (task|queue|project|create)|Reserved|reserved|Create-once|creation receipt|Creation re|Requested task is not|Linked (task|native|ordinary|proposal)|linked destination|Ordinary task changed|project root changed|Registered project moved)", "Список задач проекта изменился, пока создавалась задача. Второй раз ничего не создано: посмотрите список задач и повторите."),
    # the route
    (r"(oute plan|oute storage|oute journal|oute/rails|Route)", "Сохранённый маршрут проекта не читается. Составьте его заново в мастере."),
    (r"(qualified stage ID|Stage ID is too long)", "Такого этапа в маршруте нет. Обновите страницу."),
    (r"explicit project goal", "Напишите цель проекта."),
    (r"Verification request is missing", "Просьбы проверить этот этап уже нет. Обновите страницу."),
    (r"must be an http", "Ссылка должна начинаться с http:// или https://."),
    (r"is not registered in", "Такой папки у проекта нет."),
    # what a file or a name is wrong in: the word of the service about it stays
    (r"^Invalid track manifest '([^']+)': (.+)", lambda m: f"Файл направления «{m[1]}» не подходит: {m[2]}"),
    (r"^Invalid agent: '(.*)'$", lambda m: f"Имя исполнителя «{m[1]}» не подходит: нужны буквы одного алфавита, русского или латинского, цифры, точка, дефис или подчёркивание, без пробелов."),
    (r"^Invalid [\w ]+(: .{0,90})?$", NO_ACTION),
    (r"^(Unknown|Invalid) (or |work|task|queue|feedback|confidence|impact|filter|owner|agent event|event|evaluation|comparison|proposal|decision|detail|recurrence|pagination|observation|bound|project|issue|run)", NO_ACTION),
    (r"(must be an object|dedicated task operation|Status must be|does not need an agent)", NO_ACTION),
]]


def _russian(text: str) -> bool:
    """Whether the sentence itself is Russian: a name or a file in it may be written in the other letters, and what stands in quotes is not counted."""
    words = [w.strip(".,:;!?()«»\"'") for w in re.sub(r"(?<!\w)'[^']*'(?!\w)", "", text).split()]
    own = sum(bool(re.fullmatch("[А-Яа-яЁё-]+", w)) for w in words)
    return own > 0 and own >= sum(bool(re.fullmatch("[A-Za-z]+", w)) for w in words)


def said(detail: Any) -> Any:
    """``detail`` of an HTTP refusal as the owner reads it; what is not an English text of a known service stays."""
    if not isinstance(detail, str) or _russian(detail):
        return detail
    for pattern, words in RULES:
        if m := pattern.search(detail):
            return words(m) if callable(words) else words
    return detail
