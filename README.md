# commit-format

A tool to check your commit messages format.

## Supported checkers

Primarily designed to check for spelling mistakes in commit messages,
`commit-format` now comes with various checkers allowing to:

- Check that each message lines do not exceed a length limit.
- Check for spelling mistakes in commit messages.
- Check that the subject is followed by a blank line.
- Check commit header/body/footer and trailers against a config file.

## Installation

`commit-format` requires Python 3.11 or later.

```sh
pip install commit-format
```

Help command will show you all available options:

```sh
commit-format --help
```

## How a message is read

`commit-format` splits each commit message the way git does:

```txt
fix: parser: handle empty input           <- subject (header): line 1

The parser crashed on an empty file.      <- body: everything between the
Return an empty result instead.              subject and the trailers

Assisted-by: Claude:claude-opus-5-5       <- trailers: the last paragraph,
Signed-off-by: Jane Doe <jane@example.com>   when made of "Token: value" lines
```

- The **subject** is the first line. It must be followed by a blank line.
- The **trailers** are found with git's own rules
  (`git interpret-trailers --parse`): only in the last paragraph, never in the
  subject. They are never counted as body.
- The **footer** is the last line of the trailer block. A message without
  trailers has no footer.

## Format options

### `-l`, `--limit` Line limit check

You can check that every line in the commit message (including the title/header)
does not exceed a length limit. By default the value is set to `72`.

A limit of '0' `--limit 0` will disable the line limit checker.

Usage:

```sh
commit-format -l 80
```

> URL in the commit body will not trigger any length warnings if it
> adheres to the expected format.
>
> ```txt
> my commit message has a ref[1]
> ...
>
> [1] url://...
> ```

### `-ns`, `--no-spelling` Disable spelling mistake

By default, `commit-format` checks for common spelling mistakes in the commit
messages. This option relies on `codespell` and may produce some false-positive
results. The option `-ns` `--no-spelling` lets the user disable the
spelling checker.

```sh
commit-format -ns
```

Codespell reads the project's own configuration (`.codespellrc`, `setup.cfg`
or `pyproject.toml`) from the current directory. The `[spelling]` section of
the config file passes more options to codespell. Paths are relative to the
config file:

```toml
[spelling]
# A codespell configuration file in another location.
config = ".codespellrc"
# Built-in dictionaries to use (codespell --builtin).
builtin = "clear,rare"
# Extra dictionaries, "typo->fix" per line, used with the built-in ones.
dictionary = ["words.txt"]
# Files listing words to ignore, one per line.
ignore_words = ["ignore.txt"]
# Words to ignore.
ignore_words_list = ["crate", "nd"]
```

### Blank line after the subject

The line after the subject must be empty. This check is always on, with or
without a config file. Projects that wrap their subjects on purpose can turn
it off in the config file:

```toml
[header]
# The header is every line up to the first blank line, and no blank line
# is required after the first line.
single_line = false
```

### `-c`, `--config` Config file

You can provide a TOML config file to validate the commit
header, body, footer and trailers.

Usage:

```sh
commit-format -c /path/to/.commit-format.toml
```

`-t`, `--template` is the former name of this option. It still works, with a
deprecation warning.

Without `-c`, `commit-format` looks for `.commit-format.toml`, then
`.commit-format`, in the current directory, then at the root of the
repository.

Config schema (TOML):

- `[header]`
  - `pattern`: Regex that the first line (header) must match.
  - `single_line`: (true/false, default true) The header is the first line
    only, and a blank line must follow it. See above.
- `[body]`
  - `required`: (true/false) Require the commit to have a body.
- `[footer]`
  - `pattern`: Regex that the last line of the trailer block (footer) must
    match. A message without trailers reports a missing footer.
  - `required`: List of trailers that must be present.
  - `forbidden`: List of trailers that must not appear.
  - `last`: Trailer that must be the last one. It is also required.
- `[footer.patterns]`
  - `"<Token>" = regex`: Regex that the value of this trailer must match.

Trailer names are case-insensitive, as in git: `forbidden = ["Co-Authored-By"]`
also rejects `Co-authored-by:`.

Example `.commit-format.toml`:

```toml
[header]
# Header line regex:
pattern = '^(feat|fix|ci|doc): .+$'

[body]
# Require commit to have a body. (i.e. prevent single line commit message).
required = true

[footer]
# Every commit is signed off, and the sign-off comes last.
required = ["Signed-off-by"]
last = "Signed-off-by"
forbidden = ["Co-Authored-By"]

[footer.patterns]
"Signed-off-by" = '^[^<>]+ <[^@\s<>]+@[^@\s<>]+>$'
# AI assistance is disclosed as "Agent:model [tools]".
"Assisted-by" = '^[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+( \S+)*$'
```

> **Write regexes as TOML literal strings**, between single quotes: `'...'`,
> or `'''...'''` when the regex contains a single quote. In a basic string
> (`"..."`), TOML reads the backslashes itself: `"\b"` becomes a backspace
> instead of a word boundary, and `"\d"` is a TOML error. `commit-format` warns
> about patterns that contain such control characters.

The config file is checked when it loads, before any commit: unknown sections or
keys, values of the wrong type and regexes that do not compile are reported
with the name of the key, and the run stops with exit code 2.

## Behavior option

### `-a`, `--all` Force checking all commits

By default the script will only run on a branch and stop when reaching the base
branch.  
Without option `-a`, when run on the base branch itself, or on a branch that
has no commit difference with the base branch, the script stops with exit code
0 and this kind of message:

```sh
Warn: branch HEAD has no diff commit with base branch origin/main
```

This measure is there to prevent running the script over past commits by mistake.

If running on 'main'/'master' past commits is required, option `-a` will force
the script to run regardless the branch name.

Usage:

```sh
commit-format -a
```

### `-b`, `--base` Base branch name

You can set the base branch name according to your project.  
As described in `option -a` section the base branch name is required to let the
script restrict its analysis on the commits of a branch.

By default, the base branch is the remote's default branch, as
`origin/<name>` (from `refs/remotes/origin/HEAD`). Without it, the first
existing branch among `origin/main`, `origin/master`, `main` and `master` is
used. On a local `main` branch, the default base `origin/main` means that the
commits not pushed yet are checked.

If the base branch does not exist, the script stops with exit code 2 instead
of checking nothing.

> When running this script in a CI environment, check out the full history so
> that every commit of the branch can be compared with the base branch, for
> example with `fetch-depth: 0` in `actions/checkout`.
> See [github workflow](.github/workflows/commit-format.yml) example.

Usage:

```sh
commit-format -b origin/main
```

### `-f`, `--file` Check a single message (commit-msg hook)

Option `--file` checks one commit message read from a file, or from stdin with
`--file -`, instead of the commits of a branch. The message is cleaned up the
way git does before recording a commit: comment lines (`core.commentChar`) and
everything below the scissors line of `git commit -v` are ignored.

Use it in a `commit-msg` hook to reject a bad message before the commit is
created:

```sh
#!/bin/sh
# .git/hooks/commit-msg (make it executable)
exec commit-format --file "$1"
```

### pre-commit

With the [pre-commit](https://pre-commit.com) framework, add this repository to
your `.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/AlexFabre/commit-format
    rev: v0.4.0  # a release tag, v0.4.0 or later
    hooks:
      # Check each new commit message.
      - id: commit-format
      # Check every commit of the branch before pushing.
      - id: commit-format-branch
```

Then install the hooks for the stages they use:

```sh
pre-commit install --hook-type commit-msg --hook-type pre-push
```

Options go in `args`, for example `args: [--no-spelling]`.

### GitHub Action

The repository is also a GitHub Action. In a pull request, it checks the
commits of the pull request; on a push, the pushed commits. Findings are shown
as annotations.

```yaml
on: [pull_request]

jobs:
  commit-format:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0  # every commit of the range must be available
      - uses: AlexFabre/commit-format@v0.4.0  # a release tag, v0.4.0 or later
        with:
          args: --no-merges  # optional, more commit-format options
```

Inputs, all optional: `base` and `head` (the range to check), `args` (more
options), `format` (default `github`) and `python-version` (default `3.13`).

### GitLab CI

```yaml
commit-format:
  image: python:3.13
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
  variables:
    GIT_DEPTH: 0
  script:
    - pip install commit-format
    - >-
      commit-format --format compact
      --base "$CI_MERGE_REQUEST_DIFF_BASE_SHA"
      --head "${CI_MERGE_REQUEST_SOURCE_BRANCH_SHA:-$CI_COMMIT_SHA}"
```

### `--head` Last commit to check

By default the commits from the base branch to the current branch are checked.
Option `--head` sets another last commit: `commit-format -b A --head B` checks
the commits of `A..B`.

### `--no-merges` Skip merge commits

Merge commits are checked by default. A merge such as
`Merge branch 'main' into feature` has no body and no sign-off, so it fails a
strict config. Option `--no-merges` skips them.

```sh
commit-format --no-merges
```

### `--format` Output format

`--format text` (the default) is meant for people. The other formats print one
entry per finding on stdout, and send other messages and errors to stderr:

- `compact`: one line per finding, `<commit>:<line>: <rule>: <message>`.
- `json`: a list of findings, each with `commit`, `line`, `rule`, `message`
  and `severity`.
- `github`: GitHub Actions workflow commands, shown as annotations.

```sh
$ commit-format --format compact
1a2b3c4:1: line-length: line exceeds 72 chars limit (105)
1a2b3c4:2: blank-line-missing: missing blank line after the subject
1a2b3c4:4: trailer-forbidden: forbidden trailer Co-Authored-By
```

### `--color` Colored output

`--color auto` (the default) colors the output only when it is a terminal and
the `NO_COLOR` environment variable is not set. `--color always` and
`--color never` force the choice.

### `-v`, `--verbosity`

Display debug messages from the script.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | All checked commits pass, or there is nothing to check |
| 1 | At least one commit has a violation |
| 2 | Usage, config or git error: the check could not run |
