"""``settings.json`` of the data folder: several write it at once, and nobody's part is lost."""
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from buildbible.core.auth import LocalSessionManager
from buildbible.onboarding import depot, first_steps
from buildbible.storage import safe_io, studio_settings


def test_who_write_at_once_keep_each_others_part(tmp_path):
    """The page of the first steps says «opened» in the same moment the owner names his folder: the folder was forgotten, and the
    sample project went to another drive."""
    state, homes = tmp_path / "state", [tmp_path / f"home{n}" for n in range(12)]
    state.mkdir()
    for home in homes:
        home.mkdir()
    gate, trouble = threading.Barrier(3), []

    def each(work):
        gate.wait()
        try:
            work()
        except Exception as exc:  # noqa: BLE001 — told by the thread of the test
            trouble.append(exc)
    jobs = [lambda: [first_steps.make_projects_folder(state, str(home)) for home in homes],
            lambda: [first_steps.mark(state, "pass" if n % 2 else "open", "phone" if n % 2 else "") for n in range(30)],
            lambda: [LocalSessionManager(state_dir=state).set_local_signin(True) for _ in range(20)]]
    threads = [threading.Thread(target=each, args=(job,)) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not trouble
    assert [e["path"] for e in depot.places(state)] == [str(home.resolve()) for home in homes]
    kept = json.loads((state / "settings.json").read_text(encoding="utf-8"))
    assert kept["first_steps"]["passed"] == ["phone"] and kept["local_signin"] is True


def test_a_file_that_is_being_replaced_is_not_an_empty_one(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    first_steps.make_projects_folder(tmp_path, str(home))
    whole, left = Path.read_bytes, [3]

    def busy(self):
        if self.name == "settings.json" and left[0]:
            left[0] -= 1
            raise PermissionError(13, "занят")
        return whole(self)
    monkeypatch.setattr(Path, "read_bytes", busy)
    monkeypatch.setattr(safe_io, "os", SimpleNamespace(name="nt"))   # only Windows refuses a reader for that moment
    assert depot.get_depot(tmp_path) == home.resolve()
    assert left == [0]


@pytest.mark.parametrize("body", ["{", "[]"])
def test_a_damaged_file_is_not_written_over(tmp_path, body):
    (tmp_path / "settings.json").write_text(body, encoding="utf-8")
    assert studio_settings.read(tmp_path) == {} and depot.places(tmp_path) == []
    (tmp_path / "home").mkdir()
    with pytest.raises(ValueError, match="повреждён"):
        first_steps.make_projects_folder(tmp_path, str(tmp_path / "home"))
    with pytest.raises(ValueError, match="повреждён"):
        first_steps.mark(tmp_path, "open")
    assert (tmp_path / "settings.json").read_text(encoding="utf-8") == body


def test_a_mark_of_notepad_at_the_beginning_is_no_damage(tmp_path):
    (tmp_path / "settings.json").write_text('{"motion_home": "D:/motion"}', encoding="utf-8-sig")
    first_steps.mark(tmp_path, "open")
    assert studio_settings.read(tmp_path)["motion_home"] == "D:/motion"
