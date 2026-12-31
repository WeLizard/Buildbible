"""The test-suite marker policy: explicit environment needs, not hidden skips."""
from types import SimpleNamespace

import pytest

import conftest as policy


class Item:
    nodeid = "test_marker_policy.py::synthetic"

    def __init__(self, *marks):
        self.marks = {m.name: m for m in marks}
        self.added = []

    def get_closest_marker(self, name):
        return self.marks.get(name)

    def add_marker(self, mark):
        self.added.append(mark.mark)


@pytest.mark.parametrize(("platform", "skipped"), [("posix", True), ("nt", False)])
def test_windows_requirement_enforces_its_platform(monkeypatch, platform, skipped):
    # Replace only the policy module's platform view, never os.name globally.
    monkeypatch.setattr(policy, "os", SimpleNamespace(name=platform))
    marked = Item(pytest.mark.requires_windows.mark)
    plain = Item()
    policy.pytest_collection_modifyitems(None, [marked, plain])
    assert any(m.name == "skip" for m in marked.added) is skipped
    assert plain.added == []


@pytest.mark.parametrize("requirement", ["requires_local_data", "requires_ffmpeg", "requires_symlinks", "requires_windows", None])
def test_only_explicit_requirements_allow_a_skip(requirement):
    item = Item(*([getattr(pytest.mark, requirement).mark] if requirement else []))
    report = SimpleNamespace(skipped=True, outcome="skipped", longrepr="dependency absent")
    hook = policy.pytest_runtest_makereport(item, None)
    next(hook)
    with pytest.raises(StopIteration):
        hook.send(SimpleNamespace(get_result=lambda: report))
    assert report.outcome == ("skipped" if requirement else "failed")


def test_a_known_defect_requires_a_reason_and_does_not_skip():
    marked = Item(pytest.mark.known_defect(reason="tracked issue BB-09").mark)
    policy.pytest_collection_modifyitems(None, [marked])
    assert [m.name for m in marked.added] == ["xfail"]
    assert "BB-09" in marked.added[0].kwargs["reason"]
    with pytest.raises(pytest.UsageError, match="needs a reason"):
        policy.pytest_collection_modifyitems(None, [Item(pytest.mark.known_defect.mark)])
