"""docs/PROGRAMS.md: every outside program, model and service BuildBible knows, whose it is and under what license.

The page is made of what the Studio itself reads: the catalog of tools, the programs it opens and the engines of its tools.

    python tools/programs_doc.py            write the page
    python tools/programs_doc.py --check    fail when it is not what the catalogs say
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "PROGRAMS.md"
HEAD = """# Чужие программы, модели и службы

BuildBible не включает их в себя и ничего не ставит молча. Студия рассказывает, что есть под задачу, показывает источник и лицензию и помогает подключить то, что выбрали вы. Установка начинается только с вашего нажатия.

- **У каждой программы свой автор и своя лицензия.** Прочитайте её до установки и до продажи результата: часть моделей разрешена только для некоммерческой работы.
- **За выбор, установку и соблюдение условий отвечаете вы.** Авторы BuildBible не дают на чужие программы никаких гарантий и не отвечают за их работу, изменения и цену.
- **Названия и товарные знаки принадлежат их владельцам.** Упоминание не означает партнёрства или одобрения.
- **Платное отмечено.** Без него Студия работает: задачи, досье, просмотр, правка, свои редакторы и эффекты не требуют ни ключей, ни сети.

Код, который действительно входит в поставку, и его лицензии перечислены в [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

Страница собрана из каталогов программы командой `python tools/programs_doc.py`; лицензии сверены {checked}. Условия могли измениться, верьте странице автора.
"""


def _read(name: str) -> Dict[str, Any]:
    return json.loads((ROOT / "catalog" / name).read_text(encoding="utf-8"))


def engine_ids() -> List[str]:
    return sorted(json.loads(p.read_text(encoding="utf-8"))["id"] for p in (ROOT / "src/buildbible/extensions").glob("*/pack/engines/*.json"))


def _cell(text: Any) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def _table(head: List[str], rows: List[List[Any]]) -> str:
    return "\n".join(["| " + " | ".join(r) + " |" for r in [head, ["---"] * len(head), *[[_cell(c) for c in row] for row in rows]]])


def page() -> str:
    tools, programs, engines = _read("starter.json"), _read("programs.json")["programs"], _read("engine_sources.json")
    by_id = {c["id"]: c for c in tools["candidates"]}
    rows = []
    for one in engines["sources"]:
        known = by_id[one["catalog"]] if "catalog" in one else one
        rows.append([f"[{one['title']}]({known['source']})", one["gives"], known["license"], one["cost"]])
    parts = [HEAD.format(checked=engines["checked_at"]), "## Модели и службы внутри инструментов\n",
             "Их подключают в настройках инструмента: путь к своей установке или свой ключ.\n", _table(["Что", "Что даёт", "Лицензия", "Цена"], rows), "\n## Программы, которые Студия узнаёт и открывает\n",
             "Если они уже стоят на компьютере, файл проекта открывается в них одним нажатием.\n",
             _table(["Программа", "Что даёт"], [[f"[{p['title']}]({p['site']})" if p.get("site") else p["title"], p["gives"]] for p in programs if p.get("site")]),
             "\n## Каталог: skills, MCP-серверы и открытые программы\n", f"Записей в каталоге: {len(tools['candidates'])}. Источник каждой закреплён на проверенной версии. Студия советует из них под ваш проект.\n"]
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for c in tools["candidates"]:
        groups.setdefault(c["group"], []).append(c)
    for title, items in sorted(groups.items(), key=lambda g: (-len(g[1]), g[0])):
        parts += [f"### {title}\n", _table(["Что", "Что даёт", "Лицензия"], [[f"[{c['name']}]({c['source']})", c["gives"], c["license"]] for c in items]), ""]
    return "\n".join(parts).rstrip() + "\n"


def main() -> int:
    ask = argparse.ArgumentParser(description=__doc__)
    ask.add_argument("--check", action="store_true")
    made = page()
    if ask.parse_args().check:
        if not PAGE.is_file() or PAGE.read_text(encoding="utf-8") != made:
            print("docs/PROGRAMS.md расходится с каталогом: python tools/programs_doc.py", file=sys.stderr)
            return 1
        return 0
    PAGE.write_text(made, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
