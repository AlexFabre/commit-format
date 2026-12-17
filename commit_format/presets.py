"""
Built-in config presets, for 'extends = "<name>"' in a version 1 config file.

Each preset is a version 1 config file, kept here as TOML text so that it
ships inside the Python package. It follows the project's published
guidelines, linked at its top: check them again when changing a preset.
"""

import tomllib

PRESETS = {
    "conventional": """
# Conventional Commits 1.0.0
# https://www.conventionalcommits.org/en/v1.0.0/
version = 1

# "Commits MUST be prefixed with a type, which consists of a noun, feat, fix,
# etc., followed by the OPTIONAL scope, OPTIONAL !, and REQUIRED terminal colon
# and space." Types other than feat and fix are allowed: extend the preset and
# override the pattern to restrict them.
[rules.subject-pattern]
pattern = '^[A-Za-z]+(\\([^()\\r\\n]+\\))?!?: \\S.*$'
""",
    "zephyr": """
# Zephyr Project contribution guidelines
# https://docs.zephyrproject.org/latest/contribute/guidelines.html#commit-guidelines
# and the checks of its CI: .gitlint and scripts/gitlint/zephyr_commit_rules.py
version = 1

# "[area]: [summary of change]", not starting with "subsys:" or "treewide:"
# (gitlint title-starts-with-subsystem).
[rules.subject-pattern]
pattern = '^(?!subsys:)(?!treewide:)(([^:]+):)(\\s([^:]+):)*\\s(.+)$'

# "An empty commit message body is not permitted."
[rules.body-required]

# "Each line in your commit message should usually be 75 characters or less."
# The CI applies 75 to the title too, and does not check lines with a URL.
[rules.line-max-length]
max = 75

[rules.url-format]
severity = "off"

# Every commit carries the author's DCO sign-off, with a full name. AI agents
# must not add it: only humans can certify the DCO.
[rules.trailer-required]
trailers = ["Signed-off-by"]

[rules.trailer-forbidden]
trailers = ["Change-Id"]

[rules.trailer-pattern.patterns]
"Signed-off-by" = "^[-'\\\\w.]+ [-'\\\\w.]+ .*$"
# AI assistance: "Assisted-by: [Agent Name]:[Model Version] [Tool1] [Tool2]"
# https://docs.zephyrproject.org/latest/contribute/guidelines.html#ai-coding-assistants
"Assisted-by" = '^[^:\\s]+:\\S+( \\S+)*$'
""",
}


def load(name: str) -> dict:
    """The raw config of a built-in preset."""
    return tomllib.loads(PRESETS[name])
