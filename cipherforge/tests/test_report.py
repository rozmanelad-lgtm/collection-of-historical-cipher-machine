"""Тест 9 (раздел 22): описания — примеры расшифровываются правильно, строки
не длиннее 78 символов, нет запрещённых слов, файлы на трёх языках создаются."""

import pytest

from app.config.loader import Settings
from app.core.genome import Genome
from app.core.ops_classic import classic
from app.evolve.naming import cipher_name, plain_name
from app.report import describe

LANGS = ("ru", "en", "he")
PHRASES = {"ru": "а не доказательство стойкости", "en": "not a proof of strength", "he": "ולא הוכחה לעמידות"}
EXAMPLE_HEADINGS = {"ru": "Пример 1", "en": "Example 1", "he": "דוגמה 1"}


@pytest.fixture(scope="module")
def settings(tmp_path_factory):
    return Settings.load(tmp_path_factory.mktemp("config"))


def candidate(genome: str) -> dict:
    return {"kind": "finalist", "genome": genome, "name": cipher_name(genome, "ru"),
            "names": {lang: cipher_name(genome, lang) for lang in LANGS}, "file_name": plain_name(genome),
            "strength": 0.9, "strength_by_lang": {l: 0.9 for l in LANGS},
            "strength_by_lang_eff": {l: 0.9 for l in LANGS}, "minutes": 120.0, "error_spread": 0.2,
            "key_chars": 20, "key_bits": 100.0, "accuracy": {"T2|ru": 0.05, "T2|en": 0.06, "T2|he": 0.07},
            "level3": {"ru": {"min_break_length": None, "max_length": 1600},
                       "en": {"min_break_length": 800, "max_length": 1600}}}


def summary_for(c: dict) -> dict:
    return {"run_id": "test", "languages": list(LANGS), "baselines": {"ru": 0.056, "en": 0.065, "he": 0.066},
            "candidates": [c], "finished": "2026-11-27"}


def genome_for(op: str) -> str:
    params = {"A1": "8", "A2": "1,5", "A3": "6", "A4": "7", "A5": "8", "A6": "8", "A7": "2,5,7", "A8": "6",
              "A9": "8", "A10": "9", "A11": "7", "A12": "4", "A13": "8", "A14": "6"}
    stage = f"{op}({params[op]})"
    return "A:A5(6)|" + stage if op == "A8" else "A:" + stage


@pytest.mark.parametrize("op", classic.CLASSIC_OPS)
def test_every_operation_is_described_in_three_languages(op, settings):
    c = candidate(genome_for(op))
    for lang in LANGS:
        text = describe.description_text(c, summary_for(c), settings, lang)   # проверяет примеры расшифровкой
        lines = text.splitlines()
        assert all(len(line) <= 78 for line in lines), (op, lang)
        assert set(lines[0]) == {"-"} and set(lines[2]) == {"-"}             # заголовок между строками дефисов
        flat = " ".join(text.split())                                       # фраза может переноситься
        assert PHRASES[lang] in flat and EXAMPLE_HEADINGS[lang] in text
        assert "**" not in text and "#" not in text.replace("(#)", "").replace("# ", "").replace(" #", "")


def test_forbidden_words_are_caught(settings):
    doc = describe.Doc(78, 4)
    doc.para("Этот шифр невзламываемый.")
    with pytest.raises(ValueError):
        describe.check_doc(doc, 78)


def test_export_writes_txt_pdf_json(settings, tmp_path):
    c = candidate("A:A6(8)|A9(9)|A10(11)|A14(5)")
    for lang in LANGS:
        files = describe.export_candidate(c, summary_for(c), settings, lang, str(tmp_path))
        assert [f.rsplit(".", 1)[1] for f in files] == ["txt", "pdf", "json"]
        with open(files[1], "rb") as f:
            assert f.read(5) == b"%PDF-"
    hebrew = (tmp_path / f"{c['file_name']}_he.txt").read_text(encoding="utf-8")
    assert "נפגש מחר בצהריים" in hebrew                                   # иврит в .txt — в логическом порядке


def test_example_keys_use_real_words(settings):
    genome = Genome.parse("A:A1(8)")
    from app.core.genome import build_pipeline
    ctx = describe.context_for("ru", settings)
    _, materials = describe.example_key(build_pipeline(genome, ctx), "ru", 1)
    word = "".join(ctx.alphabet.symbols[int(c)] for c in materials[0]["keyword"])
    assert word == "ЛЕТОПИСЬ"
