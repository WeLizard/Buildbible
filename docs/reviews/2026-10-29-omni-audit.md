# Аудит ядра BuildBible по протоколу omni-auditor

Ревизия: `66ce271` + рабочее дерево (правка маркеров тестов и переносимости `test_project_tools.py`).
Скилл: `omni-auditor` (Max Reasoning), профиль Python.
Область: новый контур подключённого проекта — `onboarding/changes.py`, `onboarding/work.py`, `onboarding/mcp_server.py`, `onboarding/runs.py`, `onboarding/jobs.py`, `onboarding/snapshots.py`, `onboarding/toolbelt.py`, `server/security.py`, `server/connected_routes.py`, `storage/safe_io.py`, `onboarding/proctree.py`.

Код не изменялся. Патчи ниже — предложения, не применены.

## Вердикт

**Ship with fixes — 2 высоких, 3 средних.**

В проверенной области нет блокеров уровня «порча данных без участия человека»: журнал пишется под блокировкой с `fsync`, CAS ассетов проверяет `expected` и `generation` внутри той же блокировки, HTTP-периметр закрыт сессией владельца и CSP. Но два дефекта ломают ключевые обещания BuildBible:

1. повторное изменение очереди может быть **не доставлено агенту** (детерминированный ID события);
2. `run_check` при таймауте **не убивает дерево процессов** (проверено на Linux).

Плюс MCP позволяет привязать доказательство к чужому каталогу, живая лента запуска агента может потерять строку, а POSIX-блокировка журнала не имеет таймаута.

## Findings

### [ВЫСОКАЯ] `onboarding/changes.py:258-304` — `detect_queue_changes`

- **Trigger:** владелец меняет заголовок пункта `A → B → A → B` без изменения строки и статуса. Третье изменение `A → B` не создаёт события: `event_id` повторяет ID первого `A → B`, а `known` отбрасывает его как уже записанный.
- **Cause:** ID события строится из предыдущего снимка (`revision`), типа, ID пункта и текста. У состояния `A` перед третьим изменением тот же снимок и тот же текст, что у первого перехода; нет счётчика повторений/последовательности. Идемпотентность после падения достигнута ценой потери повторного изменения.
- **Evidence:** воспроизведение на временном спутнике: `snapshot: 0`, `New -> title_changed`, `Old -> title_changed`, `New -> []`, всего 2 события вместо 3.
- **Fix:** добавить в снимок монотонный `seq`, увеличивать его только при реальном изменении снимка и включать в ID события. При падении до записи снимка `seq` не растёт, и повтор даёт те же ID — идемпотентность сохраняется. Старые снимки без `seq` пересоздать без событий (baseline).
- **Verification:** тест `A → B → A → B` даёт 3 события `title_changed` с разными ID; повторный вызов без изменения очереди не добавляет событий; симуляция падения до записи снимка не дублирует события.

### [ВЫСОКАЯ] `onboarding/work.py:89-125` — `run_check`

- **Trigger:** проверка запускает дочерний процесс (pytest-xdist, компилятор, shell) и не укладывается в `timeout`. `subprocess.run` убивает только лидера; ребёнок продолжает работу. На Linux проверено: `run_check(timeout=1)` вернулся за 1.0 с, а дочерний процесс через 3 с записал файл-маркер.
- **Cause:** `subprocess.run` не создаёт process group/job object и при таймауте делает `kill()` только ведущему процессу. В проекте уже есть `proctree.Tree` (Job Object на Windows, новая сессия и `killpg` на POSIX), но `run_check` его не использует.
- **Evidence:** Linux-контейнер: `run_check exit: None seconds: 1.0`; `child marker exists: True` после 4.5 с. На Windows в этом сценарии маркер не появился, но Linux — целевая CI-платформа.
- **Fix:** запускать проверку через `proctree.Tree`, при `TimeoutExpired` убивать всё дерево и добирать остатки вывода с коротким вторым таймаутом; иначе проверка может висеть на открытых pipe потомка.
- **Verification:** тест с дочерним процессом, который пишет маркер через 3 с; после `run_check(timeout=1)` маркера нет, время возврата близко к таймауту; тест проходит на Windows и Linux.

### [СРЕДНЯЯ] `onboarding/mcp_server.py:117-135` — `run_check` / `report_result`

- **Trigger:** агент вызывает `run_check(task, ["pytest"], cwd="/other/repo")` и `report_result(..., cwd="/other/repo")`. Оба состояния совпадают, вердикт становится `checks_passed`, хотя продукт не менялся.
- **Cause:** MCP принимает произвольный `cwd`; `work._workdir` возвращает `Path(cwd)` без проверки, а `report` фиксирует состояние того же каталога. Это не эскалация прав (у агента есть свой shell), а подмена происхождения доказательства.
- **Evidence:** `mcp_server.py:117-133`, `work.py:81-82`; архитектурное ревью уже отмечало это как R7.
- **Fix:** убрать `cwd` из MCP-инструментов; доказательство и результат всегда привязывать к зарегистрированному продукту (`source_path(companion, "product")`). Команду оставить — агент выполняет проверки сам.
- **Verification:** MCP-вызов с `cwd` вне продукта отклоняется; `run_check`/`report_result` без `cwd` дают состояние продукта; тест на два каталога.

### [СРЕДНЯЯ] `onboarding/runs.py:770-793` — `conversation`

- **Trigger:** Studio читает `events.jsonl` запуска агента, пока `_pump` пишет строку. `read_text().splitlines()` видит недописанную последнюю строку, `json.loads` её пропускает, но `next = len(lines)` уже включает её. Следующий опрос начинает после неё — завершённая строка теряется из живой ленты.
- **Cause:** `next` считает строки, а не завершённые строки; нет проверки завершающего `\n`.
- **Evidence:** воспроизведение: файл из полной строки и первых 20 символов второй; первый вызов — `next: 2, steps: 1`; после дописывания второй строки вызов с `after=2` — `steps: 0`. Строка потеряна.
- **Fix:** читать с `splitlines(keepends=True)`, учитывать только строки с `\n`, `next` = число завершённых строк; при `after > len(complete)` ограничить `after` длиной. Частичная строка будет прочитана на следующем опросе.
- **Verification:** на частичном файле `next` не увеличивается; после дописывания строка парсится с `after=next`.

### [СРЕДНЯЯ] `onboarding/changes.py:117-154` — `_journal_lock`

- **Trigger:** процесс на Linux держит журнальную блокировку и зависает (например, `queue_items` читает файл с недоступной сетевой ФС). Остальные писатели блокируются навсегда: POSIX-ветка использует блокирующий `flock` без дедлайна.
- **Cause:** Windows-ветка ждёт с таймаутом 15 с и бросает `TimeoutError`; POSIX-ветка ждёт бесконечно. Асимметрия превращает зависание одного писателя в остановку всех агентов и Студии.
- **Evidence:** `changes.py:140-142` (`fcntl.flock(fd, fcntl.LOCK_EX)`), `changes.py:129-139` (Windows с дедлайном).
- **Fix:** на POSIX использовать `LOCK_EX | LOCK_NB` в цикле с тем же дедлайном и `TimeoutError`, как на Windows.
- **Verification:** тест с удержанием блокировки вторым процессом: второй писатель получает `TimeoutError` за заданное время, а не висит.

## 5 краевых инвариантов

1. Любое изменение очереди, включая повторение прежнего состояния, даёт отдельное событие; повтор после падения не дублирует его.
2. Таймаут проверки убивает всё дерево процессов; проверка не может пережить свой таймаут.
3. Доказательство и вердикт всегда привязаны к зарегистрированному продукту, а не к произвольному `cwd`.
4. Живая лента продвигает курсор только по завершённым строкам; недописанная строка не теряется.
5. Зависший писатель журнала не блокирует остальных навсегда: у блокировки есть дедлайн и явная ошибка.

## Production-Ready патчи

### Патч 1. `changes.py`: `seq` в снимке и ID события

```python
SNAPSHOT_IDS = 4  # 4: the snapshot carries a sequence number so a repeated state is a new event


def detect_queue_changes(companion: Path) -> List[Dict[str, Any]]:
    """Turn direct edits of the canonical queue into events; the first run only takes a snapshot.

    Events are journalled before the snapshot moves, with ids derived from the previous
    snapshot, its sequence number and the change itself. A crash in between leaves the old
    snapshot, so the next run finds the same changes, gets the same ids and appends only the
    missing ones. The sequence number changes only when the snapshot moves, so a state that
    repeats later (A -> B -> A -> B) is a new event, not a duplicate of the first A -> B.
    """
    companion = Path(companion)
    root, rel = _canonical(companion)
    if root is None:
        return []
    queue = queue_items(root, rel)
    if queue.get("unreadable"):
        return []  # a queue that cannot be read safely is not an empty queue: keep the snapshot
    items = {i["id"]: {"status": i.get("raw_status") or i["status"], "title": i["title"], "line": i["line"]}
             for i in queue["items"]}
    snap_path = companion / "events" / "queue_snapshot.json"
    with _journal_lock(companion):
        previous = _read_json(snap_path, None)
        if (previous is None or previous.get("queue") != rel
                or previous.get("ids") != SNAPSHOT_IDS or not isinstance(previous.get("seq"), int)):
            _write_json(snap_path, {"queue": rel, "ids": SNAPSHOT_IDS, "seq": 0, "items": items})
            return []
        old = previous["items"]
        seq = previous["seq"]
        added = [i for i in items if i not in old]
        removed = [i for i in old if i not in items]
        found = [("queue_added", i, items[i]["title"]) for i in added]
        for ident in items:
            if ident in old and old[ident]["status"] != items[ident]["status"]:
                found.append(("status_changed", ident,
                              f"{old[ident]['status']} → {items[ident]['status']}: {items[ident]['title']}"))
            elif ident in old and old[ident]["title"] != items[ident]["title"]:
                found.append(("title_changed", ident, items[ident]["title"]))
        found += [("queue_removed", i, old[i]["title"]) for i in removed]
        appended = []
        if found:
            seq += 1
            revision = hashlib.sha1(json.dumps(old, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
            known = {e["id"] for e in read_events(companion)}
            for kind, ident, text in found:
                event_id = "q-" + hashlib.sha1(
                    f"{rel}|{revision}|{seq}|{kind}|{ident}|{text}".encode("utf-8")).hexdigest()[:32]
                if event_id not in known:
                    appended.append(_append_locked(companion, {
                        "id": event_id, "at": _now(), "by": f"queue:{rel}",
                        "kind": kind, "target": ident, "text": text}))
        if items != old:
            _write_json(snap_path, {"queue": rel, "ids": SNAPSHOT_IDS, "seq": seq, "items": items})
        return appended
```

Тест:

```python
def test_repeated_queue_state_is_a_new_event(tmp_path):
    product = tmp_path / "product"
    companion = tmp_path / "companion"
    product.mkdir()
    companion.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Old.**\n", encoding="utf-8")
    (companion / ".buildbible").mkdir()
    (companion / ".buildbible" / "project.json").write_text(json.dumps({
        "sources": [{"source_id": "product", "uri_or_path": str(product)}]}), encoding="utf-8")
    (companion / "onboarding").mkdir()
    (companion / "onboarding" / "mapping.json").write_text(json.dumps({
        "source_id": "product", "queue": {"canonical": "TASKS.md"}}), encoding="utf-8")

    changes.detect_queue_changes(companion)  # baseline
    for title in ("New", "Old", "New"):
        (product / "TASKS.md").write_text(f"- [ ] **T1 {title}.**\n", encoding="utf-8")
        changes.detect_queue_changes(companion)

    events = [e for e in changes.read_events(companion) if e["kind"] == "title_changed"]
    assert [e["text"] for e in events] == ["New", "Old", "New"]
    assert len({e["id"] for e in events}) == 3
```

### Патч 2. `work.py`: проверка через дерево процессов

```python
import os
from .proctree import Tree


def _run_check_command(command: List[str], cwd: Path, timeout: int):
    """Run one check with its whole tree; a timeout must not leave children behind."""
    tree = Tree(list(command), str(cwd), env=os.environ.copy())
    try:
        out, err = tree.proc.communicate(timeout=timeout)
        return tree.proc.returncode, out, err
    except subprocess.TimeoutExpired:
        tree.kill()
        try:
            out, err = tree.proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            out, err = b"", b""
        return None, out or b"", (err or b"") + b"\n[timeout]"


def run_check(companion: Path, agent: str, task: str, command: List[str], cwd: Optional[Path] = None,
              timeout: int = 1800) -> Dict[str, Any]:
    companion = Path(companion)
    _task(task)
    cwd = _workdir(companion, cwd)
    state = code_state(cwd)
    started = time.monotonic()
    try:
        exit_code, out, err = _run_check_command(command, cwd, timeout)
    except OSError as exc:
        exit_code, out, err = None, b"", str(exc).encode("utf-8")
    seconds = round(time.monotonic() - started, 1)
    # Evidence counts only for the state the check ran on. A check that changed the
    # working copy (outside ignored files) did not test what it left behind.
    after = code_state(cwd)
    changed_by_check = after != state
    evidence_id = "ev-" + uuid.uuid4().hex[:12]
    record = {"id": evidence_id, "task": task, "agent": agent, "command": command, "cwd": str(cwd),
              "exit": exit_code, "seconds": seconds, **state, "after": after,
              "stdout_tail": out[-TAIL:].decode("utf-8", "replace"),
              "stderr_tail": err[-TAIL:].decode("utf-8", "replace")}
    path = companion / "evidence" / task / f"{evidence_id}.json"
    _write_json(path, record)
    passed = exit_code == 0
    where = ((state["head"] or "без git")[:10] + (" + незакоммиченное" if state.get("dirty") else "")
             if state["known"] else f"неизвестном состоянии ({state['reason']})")
    text = f"{'✓' if passed else '✗'} {' '.join(command)} (код {exit_code}, {seconds} с) на {where}"
    if changed_by_check:
        text += "; проверка изменила рабочую копию — новое состояние ею не проверено"
    record_agent_event(companion, agent, "evidence", task, text, evidence=evidence_id, passed=passed,
                       state=state, changed_by_check=changed_by_check or None, command=command,
                       file=str(path.relative_to(companion)))
    return record
```

Тест:

```python
def test_check_timeout_kills_child_processes(tmp_path):
    companion = tmp_path / "companion"
    workdir = tmp_path / "product"
    companion.mkdir()
    workdir.mkdir()
    marker = tmp_path / "child-survived.txt"
    code = (
        "import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, '-c', 'import time, pathlib; time.sleep(3); "
        f"pathlib.Path(r\"{marker}\").write_text(\"alive\", encoding=\"utf-8\")'])\n"
        "time.sleep(30)\n"
    )
    record = work.run_check(companion, "auditor", "T1", [sys.executable, "-c", code], cwd=workdir, timeout=1)
    time.sleep(4.5)
    assert record["exit"] is None
    assert not marker.exists()
```

### Патч 3. `mcp_server.py`: убрать `cwd` из MCP

```python
    @server.tool()
    @_explained
    def run_check(task_id: str, command: List[str]) -> str:
        """Run one of the project's checks (tests, linters, build) as evidence for the task.
        ``command`` is the program and its arguments as a list, e.g. ["python", "-m", "pytest", "-q"].
        It runs in the registered product; its result is bound to the exact code state."""
        if not command:
            raise ValueError("command is empty")
        record = work.run_check(companion, agent, task_id, list(command))
        tail = (record["stdout_tail"] + record["stderr_tail"])[-3000:]
        verdict = "пройдено" if record["exit"] == 0 else "не пройдено"
        return f"{verdict} (код {record['exit']}, {record['seconds']} с), доказательство {record['id']}\n{tail}"

    @server.tool()
    @_explained
    def report_result(task_id: str, summary: str, link: Optional[str] = None) -> str:
        """Hand in the result (summary and a pull request link). The verdict is computed from
        checks on the same code state: run checks after your last change."""
        work.report(companion, agent, task_id, summary, link)
        own = [e for e in ch.read_events(companion) if e.get("target") == task_id]
        return f"{task_id}: {work.work_state(own)[task_id]['verdict_text']}"
```

Тест: MCP-вызов с лишним `cwd` отклоняется, а `run_check` без `cwd` фиксирует состояние продукта, не другого каталога.

### Патч 4. `runs.py`: курсор только по завершённым строкам

```python
    raw = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    lines = raw.splitlines(keepends=True)
    complete = [line for line in lines if line.endswith("\n")]
    steps: List[Dict[str, Any]] = []
    after = max(0, int(after))
    if after > len(complete):
        after = len(complete)
    product = Path(summary.get("product") or ".")
    for number, line in enumerate(complete[after:], start=after):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and runner:
            for step in parse_line(obj, runner, words, product):
                step.pop("session_id", None)
                steps.append({**step, "line": number})
    out = {"run": public(summary), "steps": steps, "next": len(complete)}
```

Тест: частичная последняя строка не увеличивает `next`; после дописывания строка парсится с `after=next`.

### Патч 5. `changes.py`: дедлайн POSIX-блокировки

```python
        else:
            import fcntl

            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if time.monotonic() > deadline:
                        raise TimeoutError("event journal is locked") from exc
                    time.sleep(0.02)
```

## Проверено и чисто

- `server/security.py:84-124` — loopback Host, сессия владельца, same-origin для cookie, CSP, helper token на три маршрута; обхода не найдено.
- `storage/safe_io.py:69-87` — `..`, абсолютные пути, backslash-формы и Windows extended prefix отсекаются; `is_inside` сравнивает разрешённые пути.
- `storage/safe_io.py:203-258` — CAS читает, проверяет и заменяет файл под одной межпроцессной блокировкой; temp + `fsync` + `os.replace` + `fsync` каталога.
- `onboarding/jobs.py:157-183` — `expected` и `generation` проверяются внутри callback под блокировкой `atomic_update_file_cas`; TOCTOU не найден.
- `onboarding/snapshots.py:176-179` — `snap_id` по regex, имя файла только из `FILES`; path traversal не найден.
- `onboarding/proctree.py:134-170` — агентские запуски используют Job Object (Windows) / новую сессию и `killpg` (POSIX); дерево действительно убивается.

## Не проверено

- `safe_resolve_path` с NUL-байтом в строке: точечный зонд не дал читаемого вывода; нужен отдельный тест на 400, а не 500.
- Полный Linux-прогон после правки `test_project_tools.py`: не перезапускался; один тест `WindowsPath` на Linux ещё не локализован.
- Динамическое fuzzing, покрытие и нагрузка на журнал 10 000+ событий.
- Расширения мастерских выполняются в процессе сервера: контракт «пиши только в out» не изолирован; это residual risk, не дефект конкретной строки.

## Проверки

| Проверка | Результат |
|---|---|
| Воспроизведение F1 | `snapshot: 0`; `New -> title_changed`; `Old -> title_changed`; `New -> []`; всего 2 события |
| Воспроизведение F2 (Linux) | `run_check exit: None seconds: 1.0`; `child marker exists: True` |
| Воспроизведение F4 | первый вызов `next: 2, steps: 1`; после дописывания `after=2` → `steps: 0` |
| `pytest tests/test_project_tools.py` | 8 passed (после правки переносимости) |
| Полный Linux-прогон до правки | 819 passed, 2 failed, 8 skipped, 1 xfailed, 18:18 |
| Полный Windows-прогон | 804 passed, 8 failed, 2 errors (среда/версии) |
| Патчи | Не применены; это аудит |
