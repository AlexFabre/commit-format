"""
JSON Schema of the config file format version 1, for TOML editors.

The schema is built from the definitions the tool validates a config with
(config.RULES, GENERAL, EXEMPTIONS and the presets), so the two cannot
disagree. Regenerate the published file with:

    python -m commit_format.schema > schema/commit-format.schema.json
"""

import json

if __package__:
    from . import config as cfg
    from . import presets
else:  # pragma: no cover - run from the package directory
    import config as cfg  # type: ignore[no-redef]  # pylint: disable=import-error
    import presets  # type: ignore[no-redef]  # pylint: disable=import-error

SCHEMA_URL = (
    "https://raw.githubusercontent.com/AlexFabre/commit-format/main/"
    "schema/commit-format.schema.json"
)

OPTION_SCHEMAS = {
    int: {"type": "integer", "minimum": 0},
    str: {"type": "string"},
    cfg.REGEX: {"type": "string", "format": "regex"},
    cfg.STRINGS: {"type": "array", "items": {"type": "string"}},
    cfg.REGEX_TABLE: {
        "type": "object",
        "additionalProperties": {"type": "string", "format": "regex"},
    },
    cfg.PATH: {"type": "string"},
    cfg.PATHS: {
        "oneOf": [
            {"type": "string"},
            {"type": "array", "items": {"type": "string"}},
        ]
    },
}


def rule_schema(rule_id: str, rule: cfg.Rule) -> dict:
    """The schema of one [rules.<id>] section."""
    on = "on" if rule.default_severity != "off" else "off"
    description = f"{rule.description} {on.capitalize()} by default."
    if rule.required:
        names = ", ".join(rule.required)
        description += f" Needs {names} when enabled, here or in the extended config."
    properties = {
        "severity": {
            "description": "error fails the commit, warning only reports, off disables.",
            "enum": list(cfg.SEVERITIES),
            "default": "error",
        }
    }
    for name, kind in rule.options.items():
        properties[name] = dict(OPTION_SCHEMAS[kind])
        if name in rule.defaults:
            properties[name]["default"] = rule.defaults[name]
    return {
        "title": rule_id,
        "description": description,
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }


def build_schema() -> dict:
    """The JSON Schema of a version 1 config file."""
    general = {name: dict(OPTION_SCHEMAS[kind]) for name, kind in cfg.GENERAL.items()}
    general["base"]["description"] = "Base branch. The -b option has priority over it."
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "$id": SCHEMA_URL,
        "title": "commit-format config",
        "description": "Config file of commit-format, format version 1.",
        "type": "object",
        "required": ["version"],
        "additionalProperties": False,
        "properties": {
            "version": {
                "description": "Format version of the config file.",
                "const": cfg.FORMAT_VERSION,
            },
            "extends": {
                "description": "A built-in preset, or the path of a version 1"
                " config file, relative to this one.",
                "anyOf": [
                    {"enum": sorted(presets.PRESETS)},
                    {"type": "string"},
                ],
            },
            "general": {
                "description": "Settings that are not rules.",
                "type": "object",
                "properties": general,
                "additionalProperties": False,
            },
            "rules": {
                "description": "One section per rule to enable or configure.",
                "type": "object",
                "properties": {
                    rule_id: rule_schema(rule_id, rule)
                    for rule_id, rule in cfg.RULES.items()
                },
                "additionalProperties": False,
            },
            "exempt": {
                "description": "Kinds of commits that are not checked.",
                "type": "object",
                "properties": {
                    name: {"description": f"Skip {what}.", "type": "boolean"}
                    for name, what in cfg.EXEMPTIONS.items()
                },
                "additionalProperties": False,
            },
        },
    }


def render() -> str:
    """The schema as published: indented JSON with a final newline."""
    return json.dumps(build_schema(), indent=2) + "\n"


def main():
    """Print the schema."""
    print(render(), end="")


if __name__ == "__main__":
    main()
