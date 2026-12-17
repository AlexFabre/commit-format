"""
The commit-format config file, format version 1: rules, severities, exemptions.

A config file with `version = 1` lists rules by name under [rules]. A config
file without `version` uses the legacy format ([header], [body], [footer],
[spelling]); it is converted to the same rules by `legacy_to_v1()`.
"""

import difflib
import os
import re
import tomllib
from dataclasses import dataclass, field

if __package__:
    from . import presets
else:  # commit_format.py run as a script: its directory is on sys.path
    import presets  # type: ignore[no-redef]  # pylint: disable=import-error

FORMAT_VERSION = 1

SEVERITIES = ("error", "warning", "off")

# Option types: how a rule option is validated.
REGEX = "regex"  # a string holding a regular expression
REGEX_TABLE = "regex table"  # a table of "token" = regex
STRINGS = "list of strings"
PATHS = "path or list of paths"  # relative to the config file
PATH = "path"


@dataclass(frozen=True)
class Rule:
    """A rule of the catalog."""

    description: str
    default_severity: str = "off"
    options: dict = field(default_factory=dict)  # option name -> type
    required: tuple = ()  # options that must be set when the rule is enabled
    defaults: dict = field(default_factory=dict)  # default option values


RULES = {
    "subject-pattern": Rule(
        "The subject (first line) matches a regex.",
        options={"pattern": REGEX},
        required=("pattern",),
    ),
    "subject-max-length": Rule(
        "The subject (first line) is not longer than a limit.",
        options={"max": int},
        required=("max",),
    ),
    "blank-line-after-subject": Rule(
        "The line after the subject is empty.",
        default_severity="error",
    ),
    "line-max-length": Rule(
        "No line is longer than a limit.",
        default_severity="error",
        options={"max": int},
        defaults={"max": 72},
    ),
    "url-format": Rule(
        "A line too long because of a URL has the form '[index] url'.",
        default_severity="error",
    ),
    "body-required": Rule("The message has a body."),
    "footer-pattern": Rule(
        "The last line of the trailer block matches a regex.",
        options={"pattern": REGEX},
        required=("pattern",),
    ),
    "trailer-required": Rule(
        "These trailers are present.",
        options={"trailers": STRINGS},
        required=("trailers",),
    ),
    "trailer-forbidden": Rule(
        "These trailers are absent.",
        options={"trailers": STRINGS},
        required=("trailers",),
    ),
    "trailer-last": Rule(
        "This trailer is present, and is the last one.",
        options={"trailer": str},
        required=("trailer",),
    ),
    "trailer-pattern": Rule(
        "The value of a trailer matches a regex.",
        options={"patterns": REGEX_TABLE},
        required=("patterns",),
    ),
    "spelling": Rule(
        "No spelling mistake, checked with codespell.",
        default_severity="error",
        options={
            "config": PATH,
            "builtin": str,
            "dictionary": PATHS,
            "ignore_words": PATHS,
            "ignore_words_list": STRINGS,
        },
    ),
}

EXEMPTIONS = {
    "merges": "merge commits",
    "fixup": "fixup!, squash! and amend! commits",
    "revert": "commits created by git revert",
}

# [general]: settings that are not rules. Option name -> type.
GENERAL = {"base": str}

TOP_LEVEL = {"version", "extends", "general", "rules", "exempt"}


@dataclass
class Config:
    """A loaded config, in its normalized form."""

    rules: dict  # rule id -> options, including "severity"
    exempt: dict  # exemption -> bool
    join_subject: bool = False  # legacy: subject = lines up to the first blank line
    legacy: bool = False
    base: str | None = None  # base branch; None: detect it

    def severity(self, rule: str) -> str:
        """The severity of a rule: error, warning or off."""
        return self.rules[rule]["severity"]

    def enabled(self, rule: str) -> bool:
        """True unless the rule is off."""
        return self.severity(rule) != "off"

    def option(self, rule: str, name: str):
        """The value of a rule option, or None."""
        return self.rules[rule].get(name)


def default_config() -> Config:
    """The config used without a config file."""
    return normalize({"version": FORMAT_VERSION})


def normalize(raw: dict) -> Config:
    """Build a Config from a validated version 1 config file."""
    rules = {}
    for rule_id, rule in RULES.items():
        rules[rule_id] = {"severity": rule.default_severity, **rule.defaults}
    for rule_id, options in raw.get("rules", {}).items():
        rules[rule_id].update(options)
        rules[rule_id]["severity"] = options.get("severity", "error")
    exempt = {name: False for name in EXEMPTIONS}
    exempt.update(raw.get("exempt", {}))
    return Config(rules, exempt, base=raw.get("general", {}).get("base"))


def legacy_to_v1(raw: dict) -> tuple:
    """
    Convert a legacy config ([header], [body], [footer], [spelling]).

    Return the version 1 config and whether the subject spans the lines up to
    the first blank line (legacy `single_line = false`).
    """
    header = raw.get("header", {})
    body = raw.get("body", {})
    footer = raw.get("footer", {})
    rules = {}
    if "pattern" in header:
        rules["subject-pattern"] = {"pattern": header["pattern"]}
    join_subject = header.get("single_line", True) is False
    if join_subject:
        rules["blank-line-after-subject"] = {"severity": "off"}
    body_required = body.get("required", not body.get("allow_empty", True))
    if body_required:
        rules["body-required"] = {}
    if "pattern" in footer:
        rules["footer-pattern"] = {"pattern": footer["pattern"]}
    if footer.get("required"):
        rules["trailer-required"] = {"trailers": footer["required"]}
    if footer.get("forbidden"):
        rules["trailer-forbidden"] = {"trailers": footer["forbidden"]}
    if footer.get("last"):
        rules["trailer-last"] = {"trailer": footer["last"]}
    if footer.get("patterns"):
        rules["trailer-pattern"] = {"patterns": footer["patterns"]}
    if raw.get("spelling"):
        rules["spelling"] = dict(raw["spelling"])
    return {"version": FORMAT_VERSION, "rules": rules}, join_subject


class ConfigError(Exception):
    """A config that cannot be loaded, with its problems."""

    def __init__(self, problems: list):
        super().__init__("; ".join(problems))
        self.problems = problems


def resolve_extends(raw: dict, base_dir: str, chain: tuple = ()) -> dict:
    """
    Apply 'extends': merge the config over the preset or file it extends.

    Tables merge key by key, so a config can change one option of a rule of
    its base. Other values, lists included, replace those of the base. Path
    options are made absolute, relative to the file that sets them. `chain`
    holds the configs being resolved, to report cycles. Raise ConfigError.
    """
    raw = absolute_paths(raw, base_dir)
    extends = raw.get("extends")
    if extends is None:
        return raw
    if not isinstance(extends, str):
        raise ConfigError([f"'extends' must be a str, got {extends!r}"])

    if is_path(extends):
        source = os.path.abspath(os.path.join(base_dir, extends))
        base_raw = load_file(source)
        base_base_dir = os.path.dirname(source)
    elif extends in presets.PRESETS:
        source = f"preset {extends}"
        base_raw = presets.load(extends)
        base_base_dir = base_dir
    else:
        known = presets.PRESETS
        raise ConfigError([unknown("preset", f"'{extends}'", extends, known)])
    if source in chain:
        raise ConfigError(
            [f"'extends' makes a cycle: {' -> '.join(chain + (source,))}"]
        )
    if base_raw.get("version") != FORMAT_VERSION:
        raise ConfigError(
            [f"extended config {extends}: 'version = {FORMAT_VERSION}' is required"]
        )

    base = resolve_extends(base_raw, base_base_dir, chain + (source,))
    merged = merge(base, raw)
    del merged["extends"]
    return merged


def is_path(extends: str) -> bool:
    """True when 'extends' names a file rather than a built-in preset."""
    return extends.endswith(".toml") or "/" in extends or "\\" in extends


def load_file(path: str) -> dict:
    """Read an extended config file. Raise ConfigError."""
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError as exc:
        raise ConfigError([f"extended config not found: {path}"]) from exc
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError([f"extended config {path}: {exc}"]) from exc


def merge(base: dict, override: dict) -> dict:
    """Merge two configs: tables key by key, other values replaced."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def absolute_paths(raw: dict, base_dir: str) -> dict:
    """Return the config with its path options made absolute, relative to base_dir."""
    rules = raw.get("rules")
    if not isinstance(rules, dict):
        return raw
    resolved = {}
    for rule_id, options in rules.items():
        if rule_id in RULES and isinstance(options, dict):
            options = dict(options)
            for key, kind in RULES[rule_id].options.items():
                if kind in (PATH, PATHS) and key in options:
                    options[key] = absolute(options[key], base_dir)
        resolved[rule_id] = options
    return {**raw, "rules": resolved}


def absolute(value, base_dir: str):
    """A path, or a list of paths, joined to base_dir. Other values are kept."""
    if isinstance(value, str):
        return os.path.join(base_dir, value)
    if isinstance(value, list):
        return [os.path.join(base_dir, v) if isinstance(v, str) else v for v in value]
    return value


def validate(raw: dict, base_dir: str = ".") -> list:
    """Return the problems of a version 1 config file. Paths are relative to base_dir."""
    problems = []
    for key in raw:
        if key not in TOP_LEVEL:
            problems.append(unknown("key", f"'{key}'", key, TOP_LEVEL))
    if raw.get("version") != FORMAT_VERSION:
        problems.append(
            f"unsupported config version {raw.get('version')!r}:"
            f" this commit-format reads version {FORMAT_VERSION}"
        )
    problems += validate_general(
        section(raw, "general", "[general]", problems), base_dir
    )
    rules = section(raw, "rules", "[rules.<name>]", problems)
    for rule_id, options in rules.items():
        name = f"rules.{rule_id}"
        if rule_id not in RULES:
            problems.append(unknown("rule", f"'{rule_id}'", rule_id, RULES))
        elif not isinstance(options, dict):
            problems.append(f"'{name}' must be a section: [{name}]")
        else:
            problems += validate_rule(name, RULES[rule_id], options, base_dir)
    problems += validate_exempt(section(raw, "exempt", "[exempt]", problems))
    return problems


def section(raw: dict, key: str, shown: str, problems: list) -> dict:
    """Return a top-level section, or {} after recording a problem if it is not one."""
    value = raw.get(key, {})
    if isinstance(value, dict):
        return value
    problems.append(f"'{key}' must be a section: {shown}")
    return {}


def validate_general(general: dict, base_dir: str) -> list:
    """Return the problems of the [general] section."""
    problems = []
    for key, value in general.items():
        if key not in GENERAL:
            problems.append(unknown("key", f"'general.{key}'", key, GENERAL))
        else:
            problems += check_option(f"general.{key}", GENERAL[key], value, base_dir)
    return problems


def validate_exempt(exempt: dict) -> list:
    """Return the problems of the [exempt] section."""
    problems = []
    for key, value in exempt.items():
        if key not in EXEMPTIONS:
            problems.append(unknown("key", f"'exempt.{key}'", key, EXEMPTIONS))
        elif not isinstance(value, bool):
            problems.append(f"'exempt.{key}' must be true or false, got {value!r}")
    return problems


def validate_rule(name: str, rule: Rule, options: dict, base_dir: str) -> list:
    """Return the problems of one [rules.<name>] section."""
    problems = []
    severity = options.get("severity", "error")
    if severity not in SEVERITIES:
        problems.append(
            f"'{name}.severity' must be one of {', '.join(SEVERITIES)}, got {severity!r}"
        )
    for key, value in options.items():
        if key == "severity":
            continue
        if key not in rule.options:
            known = list(rule.options) + ["severity"]
            problems.append(unknown("key", f"'{name}.{key}'", key, known))
            continue
        problems += check_option(f"{name}.{key}", rule.options[key], value, base_dir)
    if severity != "off":
        for key in rule.required:
            if key not in options:
                problems.append(f"'{name}' needs '{key}'")
    return problems


def check_option(name: str, kind, value, base_dir: str) -> list:
    """Return the problems of one rule option value."""
    return OPTION_CHECKS[kind](name, value, base_dir)


def _check_positive_int(name: str, value, _base_dir: str) -> list:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return [f"'{name}' must be a positive integer, got {value!r}"]
    return []


def _check_str(name: str, value, _base_dir: str) -> list:
    return [] if isinstance(value, str) else [f"'{name}' must be a str, got {value!r}"]


def _check_strings(name: str, value, _base_dir: str) -> list:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return [f"'{name}' must be a list of strings, got {value!r}"]
    return []


def _check_regex_table(name: str, value, _base_dir: str) -> list:
    if not isinstance(value, dict):
        return [f"'{name}' must be a table of regexes, got {value!r}"]
    problems = []
    for token, pattern in value.items():
        problems += check_regex(f"{name}.{token}", pattern)
    return problems


def _check_path(name: str, value, base_dir: str) -> list:
    if not isinstance(value, str):
        return [f"'{name}' must be a str, got {value!r}"]
    return _check_files_exist(name, [value], base_dir)


def _check_paths(name: str, value, base_dir: str) -> list:
    paths = [value] if isinstance(value, str) else value
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        return [f"'{name}' must be a str or list, got {value!r}"]
    return _check_files_exist(name, paths, base_dir)


def _check_files_exist(name: str, paths: list, base_dir: str) -> list:
    return [
        f"'{name}': file not found: {path}"
        for path in paths
        if not os.path.isfile(os.path.join(base_dir, path))
    ]


OPTION_CHECKS = {
    int: _check_positive_int,
    str: _check_str,
    REGEX: lambda name, value, _base_dir: check_regex(name, value),
    STRINGS: _check_strings,
    REGEX_TABLE: _check_regex_table,
    PATH: _check_path,
    PATHS: _check_paths,
}


def check_regex(name: str, value) -> list:
    """Return a problem when the value is not a string holding a valid regex."""
    if not isinstance(value, str):
        return [f"'{name}' must be a str, got {value!r}"]
    try:
        re.compile(value)
    except re.error as exc:
        return [f"'{name}' is not a valid regex: {exc}"]
    return []


def unknown(kind: str, shown: str, name: str, known) -> str:
    """A problem for an unknown name, with the closest known name if any."""
    message = f"unknown {kind} {shown}"
    close = difflib.get_close_matches(name, list(known), n=1)
    if close:
        message += f", did you mean '{close[0]}'?"
    return message


def is_exempt(config: Config, subject: str) -> bool:
    """True when a commit with this subject is exempted (merges are skipped by git)."""
    if config.exempt.get("fixup") and subject.startswith(
        ("fixup! ", "squash! ", "amend! ")
    ):
        return True
    return bool(config.exempt.get("revert") and subject.startswith('Revert "'))
