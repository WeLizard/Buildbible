"""An English report of an agent becomes Russian on the owner's screen: on this computer, once, and honestly refused."""
import pytest

from buildbible.extensions import lmstudio_host
from buildbible.extensions.motion_studio import translator
from buildbible.onboarding import translation


@pytest.fixture()
def model(monkeypatch):
    asked = []

    def answer(state_dir, text):
        asked.append(text)
        return "По-русски: " + str(len(text))

    monkeypatch.setattr(lmstudio_host, "translate_en_ru", answer)
    monkeypatch.setattr(translation.machine_lock, "holder", lambda name: None)
    return asked


def test_a_report_is_translated_once_and_kept(tmp_path, model):
    first = translation.to_russian(tmp_path, "Added a check.\n")
    assert first == "По-русски: 14" and translation.to_russian(tmp_path, "Added a check.") == first
    assert model == ["Added a check."]


def test_a_long_report_goes_in_pieces_and_no_word_is_lost(tmp_path, model):
    text = "\n".join(f"Paragraph {n}: " + "the door closes and the light goes on. " * 20 for n in range(12))
    translation.to_russian(tmp_path, text)
    assert len(model) > 1 and all(len(p) <= translator._PIECE for p in model)
    assert " ".join(" ".join(model).split()) == " ".join(text.split())


def test_the_card_that_is_busy_is_left_alone(tmp_path, model, monkeypatch):
    monkeypatch.setattr(translation.machine_lock, "holder", lambda name: {"pid": 1})
    with pytest.raises(ValueError, match="Видеокарта занята"):
        translation.to_russian(tmp_path, "Added a check.")
    assert not model and not (tmp_path / translation.FILE).exists()


def test_an_answer_that_is_not_russian_is_not_shown_as_a_translation(tmp_path, monkeypatch):
    monkeypatch.setattr(translation.machine_lock, "holder", lambda name: None)
    monkeypatch.setattr(lmstudio_host, "translate_en_ru", lambda *a, **k: "Added a check.")
    monkeypatch.setattr(translator, "_argos", lambda *a, **k: (_ for _ in ()).throw(ValueError("нет")))
    with pytest.raises(ValueError, match="Перевести не вышло"):
        translation.to_russian(tmp_path, "Added a check.")
    assert not (tmp_path / translation.FILE).exists()


def test_a_line_longer_than_one_answer_is_cut_into_pieces_not_cut_off(tmp_path, model):
    text = "word " * 1200 + "end"
    translation.to_russian(tmp_path, text)
    assert len(model) > 1 and all(len(p) <= translator._PIECE for p in model)
    assert " ".join(" ".join(model).split()) == " ".join(text.split())


def test_a_heading_underlined_in_the_report_is_not_taken_for_the_line_before_it(tmp_path, monkeypatch):
    monkeypatch.setattr(lmstudio_host, "translation_model", lambda *_a: "m")
    monkeypatch.setattr(lmstudio_host, "chat", lambda _s, _m, prompt: "Начало отчёта\n=====\n\nХвост")
    assert lmstudio_host.translate_en_ru(tmp_path, "Report\n=====\n\nTail") == "Начало отчёта\n=====\n\nХвост"
    monkeypatch.setattr(lmstudio_host, "chat", lambda _s, _m, prompt: "Переведи\n\n" + prompt.split("\n\n")[1] + "\n\nНачало\n=====\n\nХвост")
    assert lmstudio_host.translate_en_ru(tmp_path, "Report\n=====\n\nTail") == "Начало\n=====\n\nХвост"
