"""The browser checks on GitHub run in parts side by side: a check that names no part, or one that is not there, would never run and nobody would see it."""
import re
from pathlib import Path

CI = Path(__file__).parents[1] / ".github/workflows/ci.yml"


def test_every_browser_check_belongs_to_one_of_the_parts():
    job = CI.read_text(encoding="utf-8").split("\n  studio-security-e2e:\n", 1)[1]
    parts = re.search(r"^ +part: \[(.+)\]$", job, re.M)[1].split(", ")
    steps = re.split(r"(?m)^      - ", job)[1:]
    checks = {re.search(r"tools/e2e/\w+\.py", step)[0]: re.findall(r"matrix\.part == '(\w+)'", step) for step in steps if "tools/e2e/" in step}
    assert len(checks) >= 28
    assert {check: named for check, named in checks.items() if len(named) != 1 or named[0] not in parts} == {}
    assert {named[0] for named in checks.values()} == set(parts), "a part without a check is a machine that does nothing"
    late = [check for step in steps if "tools/e2e/" in step for check in [re.search(r"tools/e2e/\w+\.py", step)[0]] if "!cancelled() && steps.install.outcome == 'success'" not in step]
    assert late == [], "it runs even when a check before it failed"


def test_a_tag_makes_only_a_draft_of_a_release():
    """The installer is ready before the long checks are: a release opened by a machine would be offered to everybody unchecked."""
    made = [line for line in (CI.parent / "installer.yml").read_text(encoding="utf-8").splitlines() if "gh release create" in line]
    assert made and all("--draft" in line for line in made), made
