# pylint: disable=C0114
# pylint: disable=C0115
# pylint: disable=C0116
# pylint: disable=R0903

import re

import pytest

from commit_format import presets
from commit_format.config import (
    RULES,
    ConfigError,
    default_config,
    is_exempt,
    legacy_to_v1,
    normalize,
    resolve_extends,
    validate,
)


class TestDefaults:
    def test_default_rules(self):
        config = default_config()
        enabled = sorted(rule for rule in RULES if config.enabled(rule))
        assert enabled == [
            "blank-line-after-subject",
            "line-max-length",
            "spelling",
            "url-format",
        ]
        assert config.option("line-max-length", "max") == 72

    def test_section_enables_a_rule(self):
        config = normalize({"version": 1, "rules": {"body-required": {}}})
        assert config.severity("body-required") == "error"

    def test_severity(self):
        config = normalize(
            {"version": 1, "rules": {"spelling": {"severity": "warning"}}}
        )
        assert config.severity("spelling") == "warning"

    def test_options_override_defaults(self):
        config = normalize({"version": 1, "rules": {"line-max-length": {"max": 80}}})
        assert config.option("line-max-length", "max") == 80


class TestValidate:
    def test_valid(self, tmp_path):
        (tmp_path / "words.txt").write_text("teh->the\n")
        raw = {
            "version": 1,
            "rules": {
                "subject-pattern": {"pattern": "^fix: "},
                "line-max-length": {"max": 80},
                "trailer-required": {"trailers": ["Signed-off-by"]},
                "trailer-pattern": {"patterns": {"Signed-off-by": ".+"}},
                "spelling": {"severity": "warning", "dictionary": "words.txt"},
            },
            "exempt": {"merges": True, "fixup": True},
        }
        assert not validate(raw, str(tmp_path))

    def test_unsupported_version(self):
        assert validate({"version": 2}) == [
            "unsupported config version 2: this commit-format reads version 1"
        ]

    def test_unknown_rule(self):
        assert validate({"version": 1, "rules": {"subject-patern": {}}}) == [
            "unknown rule 'subject-patern', did you mean 'subject-pattern'?"
        ]

    def test_unknown_option(self):
        raw = {"version": 1, "rules": {"line-max-length": {"maximum": 80}}}
        assert validate(raw) == [
            "unknown key 'rules.line-max-length.maximum', did you mean 'max'?"
        ]

    def test_bad_severity(self):
        raw = {"version": 1, "rules": {"spelling": {"severity": "warn"}}}
        assert validate(raw) == [
            "'rules.spelling.severity' must be one of error, warning, off, got 'warn'"
        ]

    def test_missing_required_option(self):
        raw = {"version": 1, "rules": {"subject-pattern": {}}}
        assert validate(raw) == ["'rules.subject-pattern' needs 'pattern'"]

    def test_required_option_not_needed_when_off(self):
        raw = {"version": 1, "rules": {"subject-pattern": {"severity": "off"}}}
        assert not validate(raw)

    def test_bad_values(self):
        raw = {
            "version": 1,
            "rules": {
                "line-max-length": {"max": "80"},
                "subject-pattern": {"pattern": "("},
                "trailer-forbidden": {"trailers": "Co-Authored-By"},
            },
        }
        problems = validate(raw)
        assert (
            problems[0]
            == "'rules.line-max-length.max' must be a positive integer, got '80'"
        )
        assert problems[1].startswith(
            "'rules.subject-pattern.pattern' is not a valid regex"
        )
        assert problems[2] == (
            "'rules.trailer-forbidden.trailers' must be a list of strings,"
            " got 'Co-Authored-By'"
        )

    def test_unknown_top_level_key_and_exemption(self):
        raw = {"version": 1, "header": {}, "exempt": {"merge": True}}
        assert validate(raw) == [
            "unknown key 'header'",
            "unknown key 'exempt.merge', did you mean 'merges'?",
        ]


class TestLegacy:
    def test_conversion(self):
        legacy = {
            "header": {"pattern": "^fix: ", "single_line": False},
            "body": {"required": True},
            "footer": {
                "pattern": "^Signed-off-by: ",
                "required": ["Signed-off-by"],
                "forbidden": ["Co-Authored-By"],
                "last": "Signed-off-by",
                "patterns": {"Signed-off-by": ".+"},
            },
            "spelling": {"builtin": "clear"},
        }
        v1, join_subject = legacy_to_v1(legacy)
        assert join_subject is True
        assert v1 == {
            "version": 1,
            "rules": {
                "subject-pattern": {"pattern": "^fix: "},
                "blank-line-after-subject": {"severity": "off"},
                "body-required": {},
                "footer-pattern": {"pattern": "^Signed-off-by: "},
                "trailer-required": {"trailers": ["Signed-off-by"]},
                "trailer-forbidden": {"trailers": ["Co-Authored-By"]},
                "trailer-last": {"trailer": "Signed-off-by"},
                "trailer-pattern": {"patterns": {"Signed-off-by": ".+"}},
                "spelling": {"builtin": "clear"},
            },
        }
        assert not validate(v1)

    def test_allow_empty(self):
        assert legacy_to_v1({"body": {"allow_empty": False}})[0]["rules"] == {
            "body-required": {}
        }
        assert not legacy_to_v1({"body": {"allow_empty": True}})[0]["rules"]


class TestExempt:
    def test_fixup_and_revert(self):
        config = normalize({"version": 1, "exempt": {"fixup": True, "revert": True}})
        assert is_exempt(config, "fixup! fix: a")
        assert is_exempt(config, "squash! fix: a")
        assert is_exempt(config, "amend! fix: a")
        assert is_exempt(config, 'Revert "fix: a"')
        assert not is_exempt(config, "fix: a")

    def test_not_exempt_by_default(self):
        assert not is_exempt(default_config(), "fixup! fix: a")


class TestGeneral:
    def test_base(self):
        assert normalize({"version": 1, "general": {"base": "dev"}}).base == "dev"
        assert default_config().base is None

    def test_invalid_general(self):
        problems = validate({"version": 1, "general": {"base": 1, "bsae": "x"}})
        assert problems == [
            "'general.base' must be a str, got 1",
            "unknown key 'general.bsae', did you mean 'base'?",
        ]


class TestPresets:
    @pytest.mark.parametrize("name", sorted(presets.PRESETS))
    def test_preset_is_valid(self, name):
        assert not validate(presets.load(name))

    @pytest.mark.parametrize(
        ("subject", "valid"),
        [
            ("feat: add a thing", True),
            ("fix(parser)!: drop the old syntax", True),
            ("docs: explain", True),
            ("feat:no space", False),
            ("feat(): empty scope", False),
            ("add a thing", False),
        ],
    )
    def test_conventional_subject(self, subject, valid):
        pattern = presets.load("conventional")["rules"]["subject-pattern"]["pattern"]
        assert bool(re.match(pattern, subject)) is valid

    @pytest.mark.parametrize(
        ("subject", "valid"),
        [
            ("drivers: sensor: abcd1234: fix bus I/O error handling", True),
            ("Bluetooth: Shell: add a command", True),
            ("subsys: fix it", False),
            ("treewide: fix it", False),
            ("fix it", False),
        ],
    )
    def test_zephyr_subject(self, subject, valid):
        pattern = presets.load("zephyr")["rules"]["subject-pattern"]["pattern"]
        assert bool(re.match(pattern, subject)) is valid


class TestExtends:
    def test_preset(self):
        raw = {
            "version": 1,
            "extends": "zephyr",
            "rules": {"line-max-length": {"max": 72}},
        }
        merged = resolve_extends(raw, ".")
        assert "extends" not in merged
        assert merged["rules"]["line-max-length"] == {"max": 72}
        assert merged["rules"]["body-required"] == {}

    def test_tables_merge_key_by_key(self):
        raw = {
            "version": 1,
            "extends": "zephyr",
            "rules": {"trailer-pattern": {"patterns": {"Fixes": "^#[0-9]+$"}}},
        }
        patterns = resolve_extends(raw, ".")["rules"]["trailer-pattern"]["patterns"]
        assert sorted(patterns) == ["Assisted-by", "Fixes", "Signed-off-by"]

    def test_lists_replace(self):
        raw = {
            "version": 1,
            "extends": "zephyr",
            "rules": {"trailer-forbidden": {"trailers": ["Co-authored-by"]}},
        }
        merged = resolve_extends(raw, ".")
        assert merged["rules"]["trailer-forbidden"]["trailers"] == ["Co-authored-by"]

    def test_file_with_paths_relative_to_it(self, tmp_path):
        shared = tmp_path / "shared"
        shared.mkdir()
        (shared / "base.toml").write_text(
            "version = 1\nextends = 'conventional'\n"
            "[rules.spelling]\nignore_words = ['words.txt']\n"
        )
        raw = {"version": 1, "extends": "shared/base.toml"}
        merged = resolve_extends(raw, str(tmp_path))
        assert merged["rules"]["spelling"]["ignore_words"] == [
            str(shared / "words.txt")
        ]
        assert "subject-pattern" in merged["rules"]

    def test_unknown_preset(self):
        with pytest.raises(ConfigError) as exc:
            resolve_extends({"version": 1, "extends": "zepyhr"}, ".")
        assert exc.value.problems == ["unknown preset 'zepyhr', did you mean 'zephyr'?"]

    def test_missing_file(self, tmp_path):
        with pytest.raises(ConfigError, match="extended config not found"):
            resolve_extends({"version": 1, "extends": "base.toml"}, str(tmp_path))

    def test_base_needs_version(self, tmp_path):
        (tmp_path / "base.toml").write_text("[body]\nrequired = true\n")
        with pytest.raises(ConfigError, match="'version = 1' is required"):
            resolve_extends({"version": 1, "extends": "base.toml"}, str(tmp_path))

    def test_cycle(self, tmp_path):
        (tmp_path / "a.toml").write_text("version = 1\nextends = 'b.toml'\n")
        (tmp_path / "b.toml").write_text("version = 1\nextends = 'a.toml'\n")
        top = str(tmp_path / "a.toml")
        with pytest.raises(ConfigError, match="makes a cycle"):
            resolve_extends({"version": 1, "extends": "b.toml"}, str(tmp_path), (top,))

    def test_not_a_string(self):
        with pytest.raises(ConfigError, match="'extends' must be a str"):
            resolve_extends({"version": 1, "extends": ["zephyr"]}, ".")
