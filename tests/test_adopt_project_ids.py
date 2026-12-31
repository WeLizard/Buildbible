"""Project ids made from folder names: Cyrillic is transliterated and two projects never share an id."""
from buildbible.onboarding.adopt import _slug, adopt_project


def _product(root):
    root.mkdir(parents=True)
    (root / "TASKS.md").write_text("- [ ] one\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    return root


def test_cyrillic_names_are_transliterated():
    assert _slug("Ласточка") == "lastochka"
    assert _slug("Зимняя сказка") == "zimnyaya-skazka"
    assert _slug("???") == "project"


def test_two_folders_with_the_same_name_get_different_ids(tmp_path):
    db = tmp_path / "state" / "bb.db"
    one = adopt_project(_product(tmp_path / "a" / "Концепция"), tmp_path / "ca", db_path=db)
    two = adopt_project(_product(tmp_path / "b" / "Концепция"), tmp_path / "cb", db_path=db)
    assert one["project_id"] == "kontseptsiya"
    assert two["project_id"] == "kontseptsiya-2"


def test_connecting_again_keeps_the_id(tmp_path):
    db = tmp_path / "state" / "bb.db"
    product = _product(tmp_path / "Ласточка")
    first = adopt_project(product, tmp_path / "c", db_path=db)
    _product(tmp_path / "other" / "Ласточка")
    adopt_project(tmp_path / "other" / "Ласточка", tmp_path / "c2", db_path=db)
    again = adopt_project(product, tmp_path / "c", db_path=db)
    assert first["project_id"] == again["project_id"] == "lastochka"


def test_an_old_id_of_a_companion_stays(tmp_path):
    """A companion made before transliteration (id 'project') is read again under the same id."""
    db = tmp_path / "state" / "bb.db"
    product = _product(tmp_path / "Ласточка")
    adopt_project(product, tmp_path / "c", project_id="project", db_path=db)
    assert adopt_project(product, tmp_path / "c", db_path=db)["project_id"] == "project"
