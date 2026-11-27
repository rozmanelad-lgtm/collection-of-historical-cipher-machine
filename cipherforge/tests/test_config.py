"""Настройки: схема, значения по умолчанию из SPEC.md, профили, проверка, сохранение."""

import json
import math

import pytest

from app import paths, resources
from app.config import derived
from app.config.loader import BUILTIN_PROFILES, Schema, Settings, SettingsError, flatten, unflatten
from app.i18n import strings

SCHEMA = resources.resource_json("config/schema.json")
DEFAULTS = flatten(resources.resource_json("config/defaults.json"))


@pytest.fixture
def settings(tmp_path):
    """Настройки с отдельной папкой пользователя (settings.json, свои профили) во временной папке."""
    return Settings.load(user_dir=tmp_path)


# ------------------------------------------------------------------ схема и подписи

def test_defaults_and_schema_describe_the_same_settings():
    assert set(SCHEMA) == set(DEFAULTS)


def test_every_default_passes_its_own_check(settings):
    for key, value in DEFAULTS.items():
        assert settings.schema.validate(key, value) == value, key


def test_every_setting_has_label_tip_and_choice_names():
    ru = strings()
    for key, spec in SCHEMA.items():
        assert ru["settings"][key]["label"].strip(), key
        assert len(ru["settings"][key]["tip"]) > 20, key
        if spec["type"] in ("choice", "multichoice"):
            assert set(ru["choices"][key]) == set(spec["choices"]), key
    for group in {spec["group"] for spec in SCHEMA.values()}:
        assert group in ru["groups"], group


def test_basic_settings_are_few_and_the_rest_are_advanced():
    basic = [k for k, s in SCHEMA.items() if s["level"] == "basic"]
    advanced = [k for k, s in SCHEMA.items() if s["level"] == "advanced"]
    assert 5 <= len(basic) <= 25
    assert len(advanced) > 4 * len(basic)
    assert {"ga.population", "ga.generations", "perf.processes", "run.languages"} <= set(basic)


def test_keys_for_tab_hides_advanced_when_asked(settings):
    every = settings.schema.keys_for("genetics")
    basic = settings.schema.keys_for("genetics", show_advanced=False)
    assert basic and set(basic) < set(every)
    assert all(SCHEMA[k]["level"] == "basic" for k in basic)


def test_broken_schema_entry_is_reported():
    with pytest.raises(ValueError):
        Schema({"x": {"type": "непонятный", "level": "basic", "tab": "start", "group": "g"}})


def test_flatten_and_unflatten_are_inverse():
    tree = resources.resource_json("config/defaults.json")
    assert unflatten(flatten(tree)) == tree


def test_program_files_are_found_by_resources():
    for name in ("config/defaults.json", "config/schema.json", "config/profiles/fast.json",
                 "i18n/ru.json", "gui/icon.png"):
        assert resources.resource_exists(name), name
    assert resources.resource_bytes("gui/icon.png").startswith(b"\x89PNG")


def test_user_files_live_next_to_program():
    """В обычном варианте настройки пользователя лежат в app/config, как в SPEC.md."""
    assert paths.USER_CONFIG_DIR == paths.APP_DIR / "config"
    assert paths.LOGS_DIR.parent == paths.APP_DIR.parent


# ------------------------------------------------------------------ числа из SPEC.md

SPEC_NUMBERS = {
    # раздел 6, 8, 11
    "mode_a.max_stages": 4, "mode_b.max_stages": 6, "genome.allow_digit_ciphertext": True,
    "text.ru_keep_yo": False, "text.ru_hard_to_soft": False, "text.space_as_symbol": False,
    "grids.polybius_max_side": 9, "grids.fractionation_max_side": 4,
    "keys.max_material_chars": 40, "keys.min_keyspace_bits": 80, "keys.keyspace_mode": "hard",
    # раздел 7
    "corpus.min_letters": 2_000_000, "corpus.recommended_letters": 10_000_000,
    "corpus.heldout_fraction": 0.10, "lm.attack_ngram": 4, "lm.smoothing_k": 0.5,
    # раздел 10
    "mode_b.simplify_tolerance": 0.02,
    # раздел 12
    "checks.C1.weight": 0.20, "checks.C2.weight": 0.20, "checks.C3.weight": 0.15,
    "checks.C4.weight": 0.30, "checks.C5.weight": 0.05, "checks.C6.weight": 0.10,
    "checks.C2.max_period": 30, "checks.C2.z_threshold": 3.0, "checks.C4.steps": [1, 2, 4],
    "checks.C6.full_bits": 128, "checks.C3.ngram": 3,
    # раздел 13
    "attacks.T4.known_length": 20, "attacks.T5.messages": 3, "attacks.T7.max_keyspace_bits": 22,
    "attacks.broken_threshold": 0.8, "attacks.sa_initial_accept": 0.8,
    "ladder.l1.sa_iterations": 10_000, "ladder.l1.sa_restarts": 2,
    "ladder.l2.sa_iterations": 30_000, "ladder.l2.sa_restarts": 3,
    "ladder.l3.sa_iterations": 100_000, "ladder.l3.sa_restarts": 5,
    "attacks.T3.role": "reserve", "attacks.T1.role": "training", "attacks.T7.role": "training",
    "attacks.reserve_boost.attacks": ["T2", "T4"], "attacks.reserve_boost.multiplier": 5.0,
    "calibration.text_length": 300, "calibration.min_accuracy": 0.9,
    "calibration.vigenere_period": 5, "calibration.max_columnar_width": 10,
    # раздел 14
    "fitness.objectives": "two", "fitness.w_att": 0.8, "fitness.w_chk": 0.2,
    "fitness.language_aggregate": "min", "fitness.attack_aggregate": "mean",
    "fitness.kappa": 0.1, "cost.seconds_per_op": 4.0, "cost.reference_length": 200,
    "cost.error_trials": 20, "cost.lambda": 1.0, "constraints.max_ops_per_letter": 20.0,
    "constraints.max_prep_ops": 400, "constraints.max_length_growth": 3.0,
    "fitness.single.alpha": 0.3, "fitness.single.beta": 0.2,
    # раздел 15
    "ladder.l1.attacks_per_run": 3, "ladder.l1.text_length": 300,
    "ladder.l1.min_attack_share": 0.05, "ladder.l2.top_fraction": 0.10,
    "ladder.l2.extra_attacks": 3, "ladder.l2.text_lengths": [300, 600],
    "ladder.l3.max_finalists": 20, "ladder.l3.text_lengths": [100, 200, 400, 800, 1600],
    "ladder.l3.repeats": 5, "run.warn_hours": 24.0,
    # раздел 16
    "ga.population": 100, "ga.generations": 300, "ga.crossover_prob": 0.7,
    "ga.mutation_prob": 0.3, "ga.mutation_weights.change_param": 0.35,
    "ga.mutation_weights.replace_stage": 0.20, "ga.mutation_weights.insert_stage": 0.15,
    "ga.mutation_weights.delete_stage": 0.15, "ga.mutation_weights.swap_stages": 0.10,
    "ga.mutation_weights.keyword_length": 0.05, "ga.stagnation_generations": 30,
    "ga.restarts": 1, "mode_a.seed_with_benchmarks": True,
    # раздел 18, 20
    "perf.processes": 0, "perf.checkpoint_every": 5, "report.language": "ru",
    "report.line_width": 78, "report.example_indent": 4, "report.time_lengths": [100, 200, 500],
    "run.languages": ["en", "ru", "he"], "run.profile": "medium",
}


@pytest.mark.parametrize("key,expected", sorted(SPEC_NUMBERS.items()))
def test_default_matches_spec(key, expected):
    assert DEFAULTS[key] == expected


def test_weights_add_up_to_one():
    assert math.isclose(sum(DEFAULTS[f"checks.C{n}.weight"] for n in range(1, 7)), 1.0)
    assert math.isclose(sum(v for k, v in DEFAULTS.items() if k.startswith("ga.mutation_weights.")), 1.0)
    assert math.isclose(DEFAULTS["fitness.w_att"] + DEFAULTS["fitness.w_chk"], 1.0)


def test_extra_ga_settings_default_to_spec_behaviour():
    """Расширенные настройки ГА по умолчанию не меняют поведение из раздела 16."""
    expected = {"ga.selection": "nsga2", "ga.parent_selection": "tournament_dcd",
                "ga.replacement": "mu_plus_lambda", "ga.offspring_ratio": 1.0,
                "ga.crossover_type": "one_point", "ga.mutations_per_individual": 1,
                "ga.adaptive_mutation": False, "ga.immigrants_fraction": 0.0,
                "ga.dedupe_population": False, "ga.islands": 1, "ga.max_hours": 0.0,
                "ga.init_min_stages": 1, "ga.init_max_stages": 0, "ga.seed": None}
    for key, value in expected.items():
        assert DEFAULTS[key] == value, key
        assert SCHEMA[key]["level"] == "advanced", key


# ------------------------------------------------------------------ профили (раздел 17)

SPEC_PROFILES = {
    "fast": dict(pop=40, gens=60, runs=2_400, apr=2, top=0.10, extra=2, fin=10,
                 lens=[150, 300, 600], rep=3, it=5_000, rs=1, attacks=18_000),
    "medium": dict(pop=100, gens=300, runs=30_000, apr=3, top=0.10, extra=3, fin=20,
                   lens=[100, 200, 400, 800, 1600], rep=5, it=10_000, rs=2, attacks=310_000),
    "thorough": dict(pop=200, gens=1000, runs=200_000, apr=3, top=0.15, extra=5, fin=30,
                     lens=[100, 200, 400, 800, 1600, 3200], rep=10, it=20_000, rs=3,
                     attacks=2_300_000),
}


@pytest.mark.parametrize("name", BUILTIN_PROFILES)
def test_builtin_profile_matches_spec_table(settings, name):
    p = SPEC_PROFILES[name]
    settings.apply_profile(name)
    assert settings["run.profile"] == name
    assert settings["ga.population"] == p["pop"]
    assert settings["ga.generations"] == p["gens"]
    assert derived.total_runs(settings) == p["runs"]
    assert settings["ladder.l1.attacks_per_run"] == p["apr"]
    assert settings["ladder.l2.top_fraction"] == p["top"]
    assert settings["ladder.l2.extra_attacks"] == p["extra"]
    assert settings["ladder.l3.max_finalists"] == p["fin"]
    assert settings["ladder.l3.text_lengths"] == p["lens"]
    assert settings["ladder.l3.repeats"] == p["rep"]
    assert settings["ladder.l1.sa_iterations"] == p["it"]
    assert settings["ladder.l1.sa_restarts"] == p["rs"]
    assert settings["ga.population"] % 4 == 0


@pytest.mark.parametrize("name", BUILTIN_PROFILES)
def test_attack_estimate_matches_spec_table(settings, name):
    """«Всего атак при трёх языках (ориентир)»: ≈18 тыс., ≈310 тыс., ≈2,3 млн."""
    settings.apply_profile(name)
    target = SPEC_PROFILES[name]["attacks"]
    estimate = derived.estimate_attacks(settings, ["en", "ru", "he"])
    assert abs(estimate - target) / target < 0.03, estimate


def test_medium_profile_equals_defaults():
    values = resources.resource_json("config/profiles/medium.json")["values"]
    for key, value in values.items():
        assert DEFAULTS[key] == value, key


def test_builtin_profile_keeps_other_settings(settings):
    settings.set("run.languages", ["ru"])
    settings.apply_profile("fast")
    assert settings["run.languages"] == ["ru"]
    assert settings["ga.population"] == 40


def test_custom_profile_roundtrip(tmp_path):
    s = Settings.load(user_dir=tmp_path)
    s.set("ga.population", 64)
    s.set("ga.islands", 4)
    s.set("run.languages", ["he"])
    s.save_custom_profile("Мой профиль", "для теста")
    s.reset_to_defaults()
    s.set("cost.seconds_per_op", 9.0)          # должно сброситься при загрузке своего профиля
    s.apply_profile("Мой профиль")
    assert (s["ga.population"], s["ga.islands"], s["run.languages"]) == (64, 4, ["he"])
    assert s["cost.seconds_per_op"] == DEFAULTS["cost.seconds_per_op"]
    assert s["run.profile"] == "Мой профиль"
    assert (tmp_path / "profiles" / "custom" / "Мой профиль.json").is_file()
    names = {p["name"]: p for p in s.list_profiles()}
    assert names["Мой профиль"]["builtin"] is False
    assert set(BUILTIN_PROFILES) <= set(names)


@pytest.mark.parametrize("bad_name", ["", "   ", "a/b", "что?", "CON", "fast", ".скрытый", "x" * 65])
def test_custom_profile_name_rules(tmp_path, bad_name):
    s = Settings.load(user_dir=tmp_path)
    with pytest.raises(SettingsError):
        s.save_custom_profile(bad_name)


def test_missing_profile_is_reported(settings):
    with pytest.raises(SettingsError):
        settings.apply_profile("нет такого")


# ------------------------------------------------------------------ проверка значений

BAD_VALUES = [
    ("ga.population", 102),             # не делится на 4
    ("ga.population", 0),
    ("ga.population", "сто"),
    ("ga.population", True),
    ("ga.crossover_prob", 1.5),
    ("ga.crossover_prob", float("nan")),
    ("run.mode", "C"),
    ("run.languages", []),
    ("run.languages", ["ru", "ru"]),
    ("run.languages", ["de"]),
    ("ladder.l3.text_lengths", [100, 50]),
    ("ladder.l3.text_lengths", []),
    ("grids.override.ru.polybius", [4]),
    ("grids.override.ru.polybius", [4, 11]),
    ("ga.seed", -1),
    ("ui.show_advanced", "да"),
    ("run.profile", ""),
    ("corpus.sources", [{"url": "http://example.org", "lang": "ru", "license": "CC0", "title": "x"}]),
    ("corpus.sources", [{"url": "https://example.org", "lang": "de", "license": "CC0", "title": "x"}]),
]


@pytest.mark.parametrize("key,value", BAD_VALUES)
def test_bad_values_are_rejected_and_nothing_changes(settings, key, value):
    before = settings[key]
    with pytest.raises(SettingsError) as info:
        settings.set(key, value)
    assert settings[key] == before
    assert "«" in str(info.value)        # сообщение называет настройку по-русски


def test_unknown_setting_is_rejected(settings):
    with pytest.raises(SettingsError):
        settings.set("нет.такой", 1)


def test_values_are_normalized(settings):
    assert settings.set("ga.crossover_prob", 1) == 1.0 and isinstance(settings["ga.crossover_prob"], float)
    assert settings.set("ga.generations", 50.0) == 50 and isinstance(settings["ga.generations"], int)
    assert settings.set("grids.override.en.polybius", [3, 9]) == [3, 9]
    assert settings.set("ga.seed", 12345) == 12345
    sources = [{"url": "https://example.org/a.txt", "lang": "en", "license": "CC0", "title": " A "}]
    assert settings.set("corpus.sources", sources)[0]["title"] == "A"


def test_update_applies_all_or_nothing(settings):
    with pytest.raises(SettingsError):
        settings.update({"ga.generations": 10, "ga.population": 3})
    assert settings["ga.generations"] == DEFAULTS["ga.generations"]
    settings.update({"ga.generations": 10, "ga.population": 8})
    assert (settings["ga.generations"], settings["ga.population"]) == (10, 8)


# ------------------------------------------------------------------ сохранение

def test_save_and_reload_keeps_only_changes(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings.load(user_dir=tmp_path)
    s.set("ga.population", 48)
    s.set("run.languages", ["ru", "he"])
    s.save()
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["values"] == {"ga.population": 48, "run.languages": ["ru", "he"]}
    again = Settings.load(user_dir=tmp_path)
    assert again.as_flat() == s.as_flat()
    assert not again.warnings


def test_broken_settings_file_is_set_aside_not_deleted(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{испорчено", encoding="utf-8")
    s = Settings.load(user_dir=tmp_path)
    assert s.as_flat() == DEFAULTS
    assert s.warnings
    backups = list(tmp_path.glob("settings.broken-*.json"))
    assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == "{испорчено"


def test_bad_entries_in_settings_file_are_skipped_with_warning(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"version": 1, "values": {
        "ga.population": 52, "ga.generations": -5, "нет.такой": 1}}), encoding="utf-8")
    s = Settings.load(user_dir=tmp_path)
    assert s["ga.population"] == 52
    assert s["ga.generations"] == DEFAULTS["ga.generations"]
    assert len(s.warnings) == 2


def test_nothing_is_written_until_save(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings.load(user_dir=tmp_path)
    s.set("ga.population", 44)
    assert not path.exists()
