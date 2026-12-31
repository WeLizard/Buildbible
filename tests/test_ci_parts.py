"""The browser checks on GitHub run in parts side by side: a check that names no part, or one that is not there, would never run and nobody would see it."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
CI = ROOT / ".github/workflows/ci.yml"


def test_every_browser_check_belongs_to_one_of_the_parts():
    job = CI.read_text(encoding="utf-8").split("\n  studio-security-e2e:\n", 1)[1]
    parts = re.search(r"^ +part: \[(.+)\]$", job, re.M)[1].split(", ")
    steps = re.split(r"(?m)^      - ", job)[1:]
    checks = {re.search(r"tools/e2e/\w+\.py", step)[0]: re.findall(r"matrix\.part == '(\w+)'", step) for step in steps if "tools/e2e/" in step}
    assert len(checks) >= 51
    assert {check: named for check, named in checks.items() if len(named) != 1 or named[0] not in parts} == {}
    assert {named[0] for named in checks.values()} == set(parts), "a part without a check is a machine that does nothing"
    late = [check for step in steps if "tools/e2e/" in step for check in [re.search(r"tools/e2e/\w+\.py", step)[0]] if "!cancelled() && steps.install.outcome == 'success'" not in step]
    assert late == [], "it runs even when a check before it failed"


def test_a_browser_check_runs_by_itself_or_says_why_it_does_not():
    """31.12.2026: thirty one of them lay in the folder and ran nowhere; what they had broken was seen by whoever started them by hand."""
    started = "\n".join(path.read_text(encoding="utf-8") for path in CI.parent.glob("*.yml"))
    lost, both = [], []
    for path in sorted((ROOT / "tools/e2e").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if not re.search(r"(?m)^(?:if __name__ ?== ?[\"']__main__|def test_)", text):
            continue   # a part of the others
        by_hand = re.search(r"(?m)^By hand: \w.{15,}", ast.get_docstring(ast.parse(text)) or "")
        runs = f"tools/e2e/{path.name}" in started
        (lost if not runs and not by_hand else both if runs and by_hand else []).append(path.name)
    assert lost == [], "name a part for it in ci.yml, or write «By hand: why» at its beginning"
    assert both == [], "it runs on GitHub: the words «By hand» are old"


def test_a_tag_makes_only_a_draft_of_a_release():
    """The installer is ready before the long checks are: a release opened by a machine would be offered to everybody unchecked."""
    made = [line for line in (CI.parent / "installer.yml").read_text(encoding="utf-8").splitlines() if "gh release create" in line]
    assert made and all("--draft" in line for line in made), made
