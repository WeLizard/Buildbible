"""A report about BuildBible itself: nothing personal in it, nothing sent, and the link fits the forms of the repository."""
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from buildbible import cli
from buildbible.onboarding import reporting
from buildbible.onboarding.reporting import Private, draft, scrub
from buildbible.server.app import create_app

ROOT = Path(__file__).resolve().parents[1]
KNOWN = Private(("D:/work/My Secret Game",), ("My Secret Game", "secret-game"), ("DESKTOP-VASYA", "vasya"))


@pytest.mark.parametrize("said, left", [
    (r"Открыл D:\work\My Secret Game\art\hero one.png и всё упало", "Открыл <путь>.png и всё упало"),
    ("Открыл d:/work/my secret game и всё упало", "Открыл <путь> и всё упало"),
    (r"C:" r"\Users\vasya\Documents\отчёт за май.docx, потом закрыл", "<путь>.docx, потом закрыл"),
    ("папка /home/vasya/thing/file.txt не открылась", "папка <путь>.txt не открылась"),
    (r"\\nas\share\film\cut.mp4 не читается", "<путь>.mp4 не читается"),
    (r"%LOCALAPPDATA%\BuildBible\buildbible.db", "<путь>.db"),
    ("проект «My Secret Game» у vasya на DESKTOP-VASYA", "проект «<проект>» у <имя> на <имя>"),
    ("token=abcd1234efgh и пароль: котик99", "token=<ключ> и пароль: <ключ>"),
    ("Authorization: Bearer abc.def.ghi", "Authorization: Bearer <ключ>"),
    ("ghp_abcdefghijklmnopqrstuvwxyz012345", "<ключ>"),
    ("пишите на a.b@example.com или https://example.com/x?y=1", "пишите на <почта> или <адрес>"),
    ("сервер 192.168.0.12", "сервер <адрес>"),
    ('![снимок](C:/a/b.png) <img src="x">', "<картинка> <картинка>"),
])
def test_what_is_personal_leaves_the_text(said, left):
    text, counts = scrub(said, KNOWN)
    assert text == left
    assert sum(counts.values()) >= 1


@pytest.mark.parametrize("said", [
    "Нажал «Сделать файл», потом ещё раз: 50/50, и/или не вышло",
    "http://127.0.0.1:8790/?tab=tools не открылась",
    f"то же, что {reporting.community()['repository']}/issues/1",
    "Ключ не подошёл к замку, версия 1.2.3 и 10.0.19045",
])
def test_ordinary_words_stay(said):
    assert scrub(said, KNOWN) == (said, {})


def test_the_place_in_our_own_code_stays_without_the_folder_around_it():
    line = r'File "C:\Apps\venv\Lib\site-packages\buildbible\server\app.py", line 12, in x'
    assert scrub(line)[0] == 'File "buildbible/server/app.py", line 12, in x'


def test_a_draft_is_whole_clean_and_opens_the_right_form():
    told = draft("bug", {"what": "Упало в My Secret Game\nдважды", "steps": "Открыл D:/work/My Secret Game/a.txt"}, known=KNOWN)
    link = urlsplit(told["url"])
    query = {k: v[0] for k, v in parse_qs(link.query).items()}
    assert link.path.endswith("/issues/new") and query["template"] == "bug.yml"
    assert told["title"] == query["title"] == "Упало в <проект>"
    assert query["steps"] == "Открыл <путь>.txt" and "BuildBible" in query["system"]
    assert "Secret" not in json.dumps(told, ensure_ascii=False)
    assert all(part["text"] in told["body"] for part in told["parts"])
    assert not told["missing"] and not told["by_hand"]


def test_a_long_text_does_not_go_into_the_address():
    told = draft("bug", {"what": "очень длинно " * 400}, known=KNOWN)
    assert told["by_hand"] and len(told["url"]) < reporting.URL_LIMIT and "what" not in parse_qs(urlsplit(told["url"]).query)
    assert "очень длинно" in told["body"]


@pytest.mark.parametrize("said, left", [
    ("https://github.com/vasya/secret-game-skills/tree/1a2b3c4d5e6f7a8b9c0d1a2b3c4d5e6f7a8b9c0d", "https://github.com/vasya/secret-game-skills/tree/1a2b3c4d5e6f7a8b9c0d1a2b3c4d5e6f7a8b9c0d"),
    ("https://example.com/a.zip?token=abcd1234efgh#x, это моё", "https://example.com/a.zip это моё"),
    ("https://vasya:котик99@example.com/a.zip", "<адрес>"),
    ("https://nas.local/share и https://192.168.0.12/x", "<адрес> и <адрес>"),
    ("http://example.com/x", "<адрес>"),
    (r"лежит в D:\work\My Secret Game\skill.md у vasya", "лежит в <путь>.md у <имя>"),
])
def test_a_link_to_share_stays_and_the_rest_is_cleaned(said, left):
    told = draft("share", {"what": "Навык, описание на https://example.com/about", "where": said, "license": "моё, MIT"}, known=KNOWN)
    assert told["parts"][1]["text"] == left
    assert told["parts"][0]["text"] == "Навык, описание на <адрес>", "только там, где ссылку и спрашивают"
    assert not told["missing"] and "template=share.yml" in told["url"]


def test_what_is_missing_or_unknown_is_named():
    assert draft("tool", {"files": "ролик"}, known=KNOWN)["missing"] == ["Что он делает для человека"]
    with pytest.raises(ValueError, match="Нет такого вида"):
        draft("letter", {}, known=KNOWN)
    with pytest.raises(ValueError, match="нет полей: colour"):
        draft("bug", {"colour": "red"}, known=KNOWN)


def test_projects_of_the_studio_are_known_as_private(tmp_path):
    product = tmp_path / "Лесной Дозор"
    product.mkdir()
    app = create_app(tmp_path / "state" / "buildbible.db")
    client = TestClient(app, base_url="http://127.0.0.1")
    client.get("/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
    made = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "companion")}, headers={"Origin": "http://127.0.0.1"})
    assert made.status_code in (200, 201), made.text
    about = client.get("/api/about").json()
    assert about["facts"] and str(tmp_path) not in json.dumps(about) and about["guides"]["tool"].endswith("/docs/MAKE_A_TOOL.md")
    told = client.post("/api/about/draft", json={"kind": "bug", "fields": {"what": f"В «лесной дозор» нет {product / 'сцена 1.fbx'}"}}, headers={"Origin": "http://127.0.0.1"})
    assert told.status_code == 200, told.text
    assert told.json()["parts"][0]["text"] == "В «<проект>» нет <путь>.fbx"
    refused = client.post("/api/about/draft", json={"kind": "letter"}, headers={"Origin": "http://127.0.0.1"})
    assert refused.status_code == 422 and "Нет такого вида" in refused.json()["detail"]


def test_an_agent_may_offer_to_share_until_the_person_turns_it_off(tmp_path, monkeypatch):
    from buildbible.cli import main
    from buildbible.onboarding.agent_entry import project_entry
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    product, companion = tmp_path / "product", tmp_path / "companion"
    product.mkdir()
    (product / "README.md").write_text("# A project", encoding="utf-8")
    assert main(["adopt", str(product), "--companion", str(companion)]) in (0, None)
    steps = lambda: [s["step"] for s in project_entry(companion, "codex")["workflow"]]
    assert steps().count("share") == 1
    assert main(["sharing", "off"]) == 0 and "share" not in steps()
    app = create_app(tmp_path / "state" / "buildbible.db")
    client = TestClient(app, base_url="http://127.0.0.1")
    client.get("/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
    assert client.get("/api/about").json()["offer"] is False
    assert client.post("/api/about/sharing", json={"offer": True}, headers={"Origin": "http://127.0.0.1"}).json() == {"offer": True}
    assert "share" in steps()


def test_an_agent_gets_the_same_draft_from_the_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    said = tmp_path / "said.json"
    said.write_text(json.dumps({"what": "Кнопка серая", "steps": r"C:\work\film\a.srt"}), encoding="utf-8")
    assert cli.main(["issue-draft", "--kind", "bug", "--file", str(said)]) == 0
    out = capsys.readouterr().out
    assert "# Кнопка серая" in out and "<путь>.srt" in out and "Ничего не отправлено" in out and "film" not in out
    assert not (tmp_path / "state").exists()   # a look at the draft leaves nothing behind
    said.write_text("{}", encoding="utf-8")
    assert cli.main(["issue-draft", "--file", str(said)]) == 1


def test_the_text_that_is_sent_can_be_kept_in_a_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    said, body = tmp_path / "said.txt", tmp_path / "body.md"
    said.write_text("Не открывается список\nключ: sk-abcdefghijklmnop1234", encoding="utf-8")
    assert cli.main(["issue-draft", "--file", str(said), "--title", "Список не открывается", "--body", str(body)]) in (0, 1)
    out, kept = capsys.readouterr().out, body.read_text(encoding="utf-8")
    assert kept.startswith("### ") and "Не открывается список" in kept and "Версия и система" in kept
    assert "Ничего не отправлено" not in kept and "https://" not in kept, "только сам текст заявки"
    assert "sk-abc" not in kept + out and reporting.KEY_SEEN in out, "засветившийся ключ меняют, а не только прячут"
    assert reporting.draft("bug", {"what": "Кнопка серая"})["key"] == ""


# ---- the same words in three places: the data, the forms and the guides ----------------------------------------------------

FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"


@pytest.mark.parametrize("kind", reporting.community()["kinds"], ids=lambda k: k["id"])
def test_the_form_has_the_fields_the_link_fills(kind):
    form = (FORMS / kind["template"]).read_text(encoding="utf-8")
    ids = re.findall(r"^    id: (\w+)$", form, re.M)
    assert ids == [f["id"] for f in kind["fields"]] + ([] if kind.get("short") else [reporting.FACTS, "clean"])
    for field in kind["fields"]:
        block = form.split(f"id: {field['id']}\n")[1].split("  - type:")[0]
        assert ("required: true" in block) == bool(field.get("required")), field["id"]


def test_the_guides_exist_and_the_forms_lead_to_the_same_place():
    known = reporting.community()
    for path in known["guides"].values():
        assert (ROOT / path).is_file(), path
    links = re.findall(r"https://github\.com/[^\s)\"]+", "".join(p.read_text(encoding="utf-8") for p in FORMS.glob("*.yml")))
    assert links and all(link.startswith(known["repository"] + "/") for link in links)
    pages = {link for link in links if "/blob/HEAD/" not in link}
    assert pages == {known["repository"] + "/discussions/categories/ideas"}, "the rest are documents, and each one exists"
    for link in set(links) - pages:
        assert (ROOT / link.split("/blob/HEAD/")[1]).is_file(), link


def test_a_find_is_studied_together_in_the_discussions():
    known = reporting.community()["repository"]
    form = (ROOT / ".github" / "DISCUSSION_TEMPLATE" / "ideas.yml").read_text(encoding="utf-8")  # the file is named after the category
    assert re.findall(r"^    id: (\w+)$", form, re.M) == ["what", "where", "helps", "known", "ask", "clean"]
    for link in re.findall(r"https://github\.com/[^\s)\"]+", form):
        assert link.startswith(known + "/") and (ROOT / link.split("/blob/HEAD/")[1]).is_file(), link
    for place in ("CONTRIBUTING.md", "README.md", ".github/ISSUE_TEMPLATE/config.yml"):
        assert f"{known}/discussions/categories/ideas" in (ROOT / place).read_text(encoding="utf-8"), place


def test_the_guides_and_the_skill_name_the_same_repository():
    """The address is data, but a text has it in words: when the data changes, the texts are found here."""
    known = reporting.community()["repository"]
    owner_and_name = known.removeprefix("https://github.com/")
    for place in ("CONTRIBUTING.md", "docs/MAKE_A_TOOL.md", "skills/buildbible-contribute/SKILL.md"):
        said = (ROOT / place).read_text(encoding="utf-8")
        assert known in said, place
        assert set(re.findall(r"--repo ([\w-]+/[\w-]+)", said)) <= {owner_and_name}, place


def test_a_pull_request_carries_the_line_of_the_agreement():
    line = "I have read and agree to the BuildBible CLA (CLA.md)."
    for place in (".github/pull_request_template.md", "CLA.md", "CONTRIBUTING.md"):
        assert line in (ROOT / place).read_text(encoding="utf-8"), place
