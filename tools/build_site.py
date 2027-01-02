"""The page of future tools for everybody: what BuildBible does not have yet, to look through without installing it.

    python tools/build_site.py --out artifacts/site

It is put together of what the Studio itself uses — the list ``catalog/stubs.json``, its pictures, the sheets of
``web/stubs.js`` and the rules of ``web/studio.css`` they need — so the page looks like the Studio and never says anything
else than it does. ``tools/site`` adds the page around them: search, sections, one's own selection with notes. Nothing
runs behind the page and nothing is sent from it; who makes what it asks GitHub (``web/in-work.js``). ``.github/workflows/pages.yml`` builds and publishes it.

Needs Python alone: no packages, not even BuildBible installed.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "buildbible" / "web"
SITE = ROOT / "tools" / "site"
SCRIPTS = {"controls.js": WEB / "kit" / "controls.js", "words.js": WEB / "words.js", "in-work.js": WEB / "in-work.js", "stubs.js": WEB / "stubs.js",
           "site.js": SITE / "site.js"}
SHOWN = ("id", "title", "kind", "group", "about", "exists", "pictures", "zones", "layout", "steps", "inputs", "outputs", "agent", "links")
# The rules of the Studio the page takes: the palette, buttons, fields and everything of the sheets.
KEEP = re.compile(r"^(:root|\*|html|::-webkit-scrollbar[\w-]*(:\w+)?|:focus-visible|:where\(input.*|select:not\(.*|textarea|button(:[\w-]+)*"
                  r"|button\.(primary|secondary|small)(:[\w-]+)*|(button)?\.(sb|qs-look)\b.*|\.wz-seg\b.*|\.cx-muted)$", re.S)


def blocks(css: str):
    """The top blocks of a style sheet: (what stands before the brace, what is inside)."""
    at = 0
    while (start := css.find("{", at)) >= 0:
        depth, end = 1, start + 1
        while depth:
            brace = re.compile(r"[{}]").search(css, end)
            if not brace:
                raise ValueError(f"A brace is not closed after: {css[at:start].strip()[:80]}")
            depth += 1 if brace.group() == "{" else -1
            end = brace.end()
        yield css[at:start].strip(), css[start + 1:end - 1]
        at = end


def parts(selector: str) -> list[str]:
    """A list of selectors by its commas, but not by the commas inside of brackets."""
    found, depth = [""], 0
    for sign in selector:
        depth += (sign in "([") - (sign in ")]")
        if sign == "," and not depth:
            found.append("")
        else:
            found[-1] += sign
    return [" ".join(part.split()) for part in found]


def taken(css: str) -> str:
    """The rules of ``css`` the page needs, in their order."""
    out = []
    for head, body in blocks(re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        if head.startswith(("@media", "@container", "@supports")):
            inner = taken(body)
            if inner:
                out.append(f"{head} {{\n{inner}\n}}")
        elif not head.startswith("@") and any(KEEP.match(part) for part in parts(head)):
            out.append(f"{', '.join(part for part in parts(head) if KEEP.match(part))} {{{' '.join(body.split())}}}")
    return "\n".join(out)


def catalog() -> dict:
    """The list for the page. What is only for those who make BuildBible (numbers of cards, who asked for it) stays out."""
    data = json.loads((ROOT / "catalog" / "stubs.json").read_text(encoding="utf-8"))
    return {"groups": data["groups"], "stubs": [{key: stub[key] for key in SHOWN if key in stub} for stub in data["stubs"]]}


def counted(n: int) -> str:
    one, few = n % 10 == 1 and n % 100 != 11, n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14)
    return f"{n} {'карточка' if one else 'карточки' if few else 'карточек'}"


def version() -> str:
    return re.search(r'__version__ = "([^"]+)"', (ROOT / "src" / "buildbible" / "__init__.py").read_text(encoding="utf-8")).group(1)


def build(out: Path) -> Path:
    """Makes the page anew in ``out``; a folder that is not a page of ours is left alone."""
    if out.exists() and any(out.iterdir()) and not (out / "stubs.json").is_file():
        raise SystemExit(f"В папке {out} лежит что-то другое. Назовите новую или пустую папку.")
    shutil.rmtree(out, ignore_errors=True)
    (out / "pictures").mkdir(parents=True)
    data, everybody = catalog(), json.loads((ROOT / "catalog" / "community.json").read_text(encoding="utf-8"))
    home, here = everybody["repository"], everybody["future"]
    taken_by = {**everybody["in_work"], "template": next(kind["template"] for kind in everybody["kinds"] if kind["id"] == everybody["in_work"]["kind"]),
                "repository": home, "future": here, "first": everybody["first"]}
    for stub in data["stubs"]:
        for picture in stub.get("pictures", []):
            for name in (picture["file"], f"small/{picture['file']}"):
                (out / "pictures" / name).parent.mkdir(exist_ok=True)
                shutil.copyfile(WEB / "stubs" / name, out / "pictures" / name)
    style = "\n".join(taken((WEB / name).read_text(encoding="utf-8")) for name in ("studio.css", "questions.css"))
    files = {name: path.read_text(encoding="utf-8") for name, path in SCRIPTS.items()}
    files["site.css"] = "\n".join([style, *(path.read_text(encoding="utf-8") for path in (WEB / "in-work.css", SITE / "site.css"))])
    files["stubs.json"] = json.dumps({**data, "repository": home, "in_work": taken_by, "version": version()}, ensure_ascii=False, separators=(",", ":"))
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8", newline="\n")
    for name in ("favicon.svg", "apple-touch-icon.png"):
        shutil.copyfile(WEB / name, out / name)
    shutil.copyfile(ROOT / "docs" / "images" / "future.jpg", out / "preview.jpg")
    page = (SITE / "index.html").read_text(encoding="utf-8")
    known = {"home": home, "here": here, "cards": counted(len(data["stubs"])),
             "stamp": hashlib.sha256("".join(files[name] for name in sorted(files)).encode("utf-8")).hexdigest()[:10]}
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: html.escape(known[m.group(1)]), page)
    (out / "index.html").write_text(page, encoding="utf-8", newline="\n")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Собрать страницу будущих инструментов")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "site")
    out = build(parser.parse_args(argv).out)
    size = sum(path.stat().st_size for path in out.rglob("*") if path.is_file())
    print(f"Страница собрана: {out}, {len(catalog()['stubs'])} карточек, {size / 1e6:.1f} МБ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
