"""A fake agent client for tests of agent runs (A.2): speaks the stream-json shape of a headless CLI.

It reads the brief from stdin, logs its argv, cwd and environment markers, and behaves by
``FAKE_AGENT_MODE``:

* ``talk`` (default): init -> a message -> a Read call and its result -> a real MCP call of
  BuildBible's ``ask_owner`` through the config from ``--mcp-config`` -> result.
* ``slow``: starts a grandchild that sleeps (its pid goes to ``FAKE_AGENT_PIDS``), then streams
  a line every 0.2 s until it is killed.
* ``fail``: writes to stderr and exits with code 3.
* ``signedout``: fails the way a client without its own sign-in does.
* ``secret``: prints the value of ``FAKE_SECRET_TOKEN`` (the run must store it redacted).
* ``plain``: like ``talk`` without the MCP call (faster).
* ``edit``: reads README.md and a file outside the project, changes TASKS.md, writes notes/new.md and a
  file beside the project, and has an Edit of README.md refused (the stream names files the way a real
  client does: absolute and relative paths).
* ``demo``: a paced, realistic session for screenshots: reads, searches, asks three questions
  through the real MCP server, sums up.

``talk`` and ``plain`` report the context the way the real client does: every answer carries its
``usage`` (``FAKE_CONTEXT_USED`` tokens of cache, 1200 by default), an answer of a helper agent carries a
larger one of its own, and the result names each model's ``contextWindow``. Asked for a handoff, the
agent answers with one.
"""
import asyncio
import json
import os
import subprocess
import sys
import time


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def arg(name):
    argv = sys.argv[1:]
    return argv[argv.index(name) + 1] if name in argv else None


async def ask_owner(config_path, question):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    server = json.load(open(config_path, encoding="utf-8"))["mcpServers"]["buildbible"]
    params = StdioServerParameters(command=server["command"], args=server["args"],
                                   env={**os.environ, **server.get("env", {})})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            out = await session.call_tool("ask_owner", {"question": question})
            return "".join(getattr(c, "text", "") for c in out.content)


def main():
    # A real client speaks UTF-8 on its pipes whatever the console code page is.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    prompt = sys.stdin.read()
    mode = os.environ.get("FAKE_AGENT_MODE", "talk")
    log = os.environ.get("FAKE_AGENT_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "prompt": prompt,
                                "run_env": os.environ.get("BUILDBIBLE_RUN_ID"),
                                "claudecode": os.environ.get("CLAUDECODE"),
                                "temp": os.environ.get("TEMP")}, ensure_ascii=False) + "\n")
    session = "fake-session-" + ("resumed" if arg("--resume") else "0001")
    emit({"type": "system", "subtype": "init", "session_id": session, "model": "fake-model",
          "mcp_servers": [{"name": "buildbible", "status": "connected"}], "tools": ["Read"]})
    if mode == "fail":
        sys.stderr.write("fake failure\n")
        sys.exit(3)
    if mode == "signedout":  # the words of a real client whose own sign-in has expired
        sys.stderr.write("Failed to authenticate: OAuth session expired and could not be refreshed\n")
        sys.exit(1)
    if mode == "secret":
        emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "token " + os.environ.get("FAKE_SECRET_TOKEN", "")}]}})
    if mode == "slow":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        with open(os.environ["FAKE_AGENT_PIDS"], "w", encoding="utf-8") as f:
            f.write(f"{os.getpid()} {child.pid}")
        while True:
            emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "работаю"}]}})
            time.sleep(0.2)
    if mode == "demo":
        return demo(session)
    if mode == "edit":
        return edit(session)
    used = int(os.environ.get("FAKE_CONTEXT_USED", "1200"))
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Читаю **README**."}],
                                           "usage": {"input_tokens": 3, "cache_read_input_tokens": used - 100,
                                                     "cache_creation_input_tokens": 50, "output_tokens": 47}}})
    emit({"type": "assistant", "parent_tool_use_id": "helper-1",
          "message": {"content": [{"type": "text", "text": "помощник читает"}],
                      "usage": {"input_tokens": 900000, "output_tokens": 10}}})
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Read",
                                                        "input": {"file_path": os.path.join(os.getcwd(), "README.md")}}]}})
    emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "# Demo"}]}})
    answer = ""
    if mode == "talk" and arg("--mcp-config"):  # "plain" skips the MCP call
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t2", "name": "mcp__buildbible__ask_owner",
                                                            "input": {"question": "Для кого этот проект?"}}]}})
        answer = asyncio.run(ask_owner(arg("--mcp-config"), "Для кого этот проект?"))
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "content": answer}]}})
    handoff = "Владелец просит подвести итог" in prompt
    emit({"type": "result", "subtype": "success", "is_error": False,
          "result": "Передача дел: README прочитан, осталось ответить владельцу." if handoff else "Итог: задал вопрос владельцу.",
          "num_turns": 3, "total_cost_usd": 0.0123, "duration_ms": 900, "session_id": session,
          "modelUsage": {"fake-helper": {"inputTokens": 10, "contextWindow": 1000000},
                         "fake-model": {"inputTokens": 3, "cacheReadInputTokens": used, "contextWindow": 200000}}})


def edit(session):
    cwd = os.getcwd()

    def tool(tid, name, args, refused=False):
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": args}]}})
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "is_error": refused,
                                                       "content": "Permission denied" if refused else "ok"}]}})

    tool("e1", "Read", {"file_path": os.path.join(cwd, "README.md")})
    tool("e2", "Read", {"file_path": os.path.join(os.path.dirname(cwd), "outside.txt")})
    with open(os.path.join(cwd, "TASKS.md"), "a", encoding="utf-8") as f:
        f.write("- [ ] **T2 Вторая задача.**\n")
    tool("e3", "Edit", {"file_path": os.path.join(cwd, "TASKS.md"), "old_string": "", "new_string": "T2"})
    tool("e4", "Read", {"file_path": os.path.join(cwd, "TASKS.md")})
    os.makedirs(os.path.join(cwd, "notes"), exist_ok=True)
    with open(os.path.join(cwd, "notes", "new.md"), "w", encoding="utf-8") as f:
        f.write("Заметка агента\n")
    tool("e5", "Write", {"file_path": "notes/new.md", "content": "Заметка агента"})
    tool("e6", "Edit", {"file_path": os.path.join(cwd, "README.md"), "old_string": "#", "new_string": "##"}, refused=True)
    with open(os.path.join(os.path.dirname(cwd), "beside.txt"), "w", encoding="utf-8") as f:
        f.write("рядом с проектом\n")
    tool("e7", "Write", {"file_path": "../beside.txt", "content": "рядом с проектом"})
    emit({"type": "result", "subtype": "success", "is_error": False, "result": "Итог: поправил очередь.",
          "num_turns": 5, "total_cost_usd": 0.01, "duration_ms": 500, "session_id": session})


def demo(session):
    pace = float(os.environ.get("FAKE_AGENT_PACE", "1.2"))
    cwd = os.getcwd()
    n = [0]

    def tool(name, args, result, ok=True):
        n[0] += 1
        tid = f"d{n[0]}"
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": args}]}})
        time.sleep(pace)
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": result, "is_error": not ok}]}})
        time.sleep(pace / 2)

    def say(text):
        emit({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})
        time.sleep(pace)

    if arg("--resume"):  # the owner answered: go on from where it stopped
        say("Вы ответили: приложение для себя и семьи. Значит, магазин приложений и учётные записи не нужны — "
            "проверю, что из задач от этого упрощается.")
        tool("mcp__buildbible__pending_changes", {}, "1 изменение от владельца: ответ на вопрос агента")
        tool("Read", {"file_path": os.path.join(cwd, "TASKS.md")}, open(os.path.join(cwd, "TASKS.md"), encoding="utf-8").read()[:300])
        emit({"type": "result", "subtype": "success", "is_error": False, "num_turns": 3, "total_cost_usd": 0.0105,
              "duration_ms": int(pace * 5000), "session_id": session,
              "result": "## План с учётом ответа\n1. **T1** — сорта в `localStorage`, без учётных записей.\n"
                        "2. **T2** — звук по первому касанию (iOS), без фоновой службы.\n3. **T3** — история там же, 20 записей.\n\n"
                        "Файлы не менял. Для правок поставьте галочку «можно менять файлы проекта»."})
        return
    say("Начну со сводки проекта в BuildBible, потом прочитаю README и очередь задач.")
    tool("mcp__buildbible__project_brief", {}, "P demo-product | product (read-only)\nQUEUE TASKS.md ...")
    tool("Read", {"file_path": os.path.join(cwd, "README.md")}, open(os.path.join(cwd, "README.md"), encoding="utf-8").read()[:300])
    tool("Read", {"file_path": os.path.join(cwd, "TASKS.md")}, open(os.path.join(cwd, "TASKS.md"), encoding="utf-8").read()[:300])
    say("Очередь из трёх задач, **T3** уже в работе. Проверю, где таймер хранит состояние и есть ли звук.")
    tool("Grep", {"pattern": "localStorage|Audio", "path": cwd}, "No matches found")
    tool("Glob", {"pattern": "**/*.js"}, "timer.js")
    tool("Read", {"file_path": os.path.join(cwd, "timer.js")}, "function start(sec){ ... alert(...) }")
    say("Звука нет вовсе — только `alert`. Хранения нет. Задам владельцу три вопроса, без них план не составить:\n"
        "- для кого приложение\n- нужна ли работа без сети\n- где хранить сорта")
    for q in ("Для кого приложение: для себя или для публикации в магазине приложений?",
              "Нужна ли работа без интернета (PWA с кешем) уже в первой версии?",
              "Сорта чая хранить только в браузере (localStorage) или нужен экспорт и синхронизация?"):
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "q" + str(len(q)), "name": "mcp__buildbible__ask_owner",
                                                            "input": {"question": q}}]}})
        answer = asyncio.run(ask_owner(arg("--mcp-config"), q))
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "q" + str(len(q)), "content": answer}]}})
        time.sleep(pace / 2)
    emit({"type": "result", "subtype": "success", "is_error": False, "num_turns": 9, "total_cost_usd": 0.0412,
          "duration_ms": int(pace * 14000), "session_id": session,
          "result": "## Итог\n- Прочитал README, TASKS.md и timer.js; файлы не менял.\n- Звука нет (только `alert`), хранения настроек нет.\n"
                    "- Задал вам 3 вопроса: аудитория, работа без сети, хранение сортов.\n\nПосле ответов составлю план для T1–T3."})


if __name__ == "__main__":
    main()
