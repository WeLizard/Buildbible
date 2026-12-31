"""The page of outside programs says what the catalogs say, and no engine is left without its author and license."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import programs_doc  # noqa: E402


def test_every_engine_has_its_author_and_license():
    named = [e for one in json.loads((ROOT / "catalog/engine_sources.json").read_text(encoding="utf-8"))["sources"] for e in one["engines"]]
    assert sorted(named) == programs_doc.engine_ids(), "a new engine: name its author and license in catalog/engine_sources.json"


def test_the_page_is_made_of_the_catalogs_as_they_are():
    assert programs_doc.PAGE.read_text(encoding="utf-8") == programs_doc.page(), "python tools/programs_doc.py"
