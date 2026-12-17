# pylint: disable=C0114
# pylint: disable=C0115
# pylint: disable=C0116

import tomllib
from pathlib import Path

import pytest

from commit_format import presets
from commit_format.config import RULES
from commit_format.schema import build_schema, render

ROOT = Path(__file__).resolve().parent.parent
PUBLISHED = ROOT / "schema" / "commit-format.schema.json"


def test_published_schema_is_up_to_date():
    assert PUBLISHED.read_text(encoding="utf-8") == render(), (
        "Regenerate it: python -m commit_format.schema"
        " > schema/commit-format.schema.json"
    )


def test_every_rule_is_in_the_schema():
    rules = build_schema()["properties"]["rules"]["properties"]
    assert list(rules) == list(RULES)


class TestValidation:
    @pytest.fixture
    def validator(self):
        jsonschema = pytest.importorskip("jsonschema")
        schema = build_schema()
        jsonschema.Draft7Validator.check_schema(schema)
        return jsonschema.Draft7Validator(schema)

    @pytest.mark.parametrize("name", sorted(presets.PRESETS))
    def test_presets_are_valid(self, validator, name):
        validator.validate(presets.load(name))

    def test_repository_config_is_valid(self, validator):
        text = (ROOT / ".commit-format.toml").read_text(encoding="utf-8")
        validator.validate(tomllib.loads(text))

    def test_full_config_is_valid(self, validator):
        validator.validate(
            {
                "version": 1,
                "extends": "zephyr",
                "general": {"base": "origin/main"},
                "rules": {
                    "line-max-length": {"max": 100, "severity": "warning"},
                    "spelling": {"dictionary": "words.txt", "ignore_words_list": []},
                    "trailer-pattern": {"patterns": {"Fixes": "^#[0-9]+$"}},
                },
                "exempt": {"fixup": True},
            }
        )

    @pytest.mark.parametrize(
        "config",
        [
            {},
            {"version": 2},
            {"version": 1, "rules": {"subject-patern": {}}},
            {"version": 1, "rules": {"line-max-length": {"max": "72"}}},
            {"version": 1, "rules": {"body-required": {"severity": "fatal"}}},
            {"version": 1, "exempt": {"merges": "yes"}},
            {"version": 1, "general": {"bsae": "main"}},
        ],
    )
    def test_invalid_configs(self, validator, config):
        assert list(validator.iter_errors(config))
