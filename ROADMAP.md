# Roadmap

This roadmap describes where `commit-format` is going and in which order. Each
line
links to a GitHub issue, and each milestone below is a GitHub milestone. Issues
labeled `needs-decision` wait on a maintainer decision before work starts.
Decisions
are recorded as comments on each issue.

## Direction

`commit-format` aims to be the commit message linter for projects that do not
follow Conventional Commits, or not only: projects with git-style trailers (sign-off,
co-authors, AI-assistant disclosure), spelling checks, and line width check. It
should work in any repository, at commit time and in CI.

Three principles guide the changes:

1. **Fail closed.** If the tool cannot check the commits, the run fails. It
   never reports success it did not verify.
2. **Follow git's model.** The subject is the first line and the trailers are
   the block git recognizes, so the rules mean what developers expect.
3. **The config format is the product.** The format is versioned and
   documented, and other tools and implementations can rely on it.

## v0.3: Correctness

The tool never passes when it should fail. Every item here is a case where a bad
commit, a bad config or a broken environment currently ends with exit 0, or
where the output is wrong.

- [#23] Fail when commits cannot be listed (wrong base branch, shallow clone)
  (bug)
- [#24] Replace bitmask exit codes before they overflow (bug, breaking)
- [#25] Regex escapes are lost in double-quoted TOML patterns (bug)
- [#26] Missing blank line after the subject is not detected (bug)
- [#27] Parse the trailer block instead of only the last line (enhancement,
  config-format)
- [#28] Validate the config file at load: unknown keys and invalid regexes
  (enhancement)
- [#29] Disable colors when output is not a terminal, and honor NO_COLOR (bug)
- [#30] CI housekeeping: PyPI URL placeholder and outdated actions (bug)
- [#31] README: TOML quoting, message model and exit codes (documentation)
- [#41] Option to skip merge commits (enhancement)

## v0.4: Run everywhere

Catch mistakes when the developer types `git commit`, not after the push. Make
the tool a one-line addition to pre-commit, GitHub Actions and GitLab CI, with
output that CI and editors can show inline, and fast enough for large ranges.

- [#19] Passing options to codespell (enhancement)
- [#22] Multiple identical mistakes are not highlighted for each error (bug)
- [#32] Check a single message from a file or stdin (commit-msg hook)
  (enhancement, integration)
- [#33] Provide pre-commit hooks (.pre-commit-hooks.yaml) (enhancement,
  integration)
- [#34] Publish a GitHub Action and document GitLab CI (enhancement,
  integration)
- [#35] Machine-readable output: compact, JSON and GitHub annotations
  (enhancement, integration)
- [#36] Read all messages in one git call and run codespell once (performance)
- [#37] Parse codespell output with a regex instead of line parity (bug)

## v1.0: Config format

Freeze a config format worth standardizing: versioned, with named rules,
severities, exemptions, presets and a published JSON Schema. After 1.0, the
format only changes in backward-compatible ways.

- [#39] Rename 'template' to 'config' and add a format version (enhancement,
  config-format, breaking)
- [#40] Named rules with stable IDs, severities and exemptions (enhancement,
  config-format)
- [#42] Settings in the config file (limit, spelling, base) (enhancement,
  config-format)
- [#43] Separate length limit for the subject (enhancement)
- [#44] Built-in presets (conventional, linux-kernel, zephyr) (enhancement,
  config-format)
- [#45] Publish a JSON Schema for the config file (enhancement, config-format,
  integration)

## Later

Ideas that only make sense once v1.0 is out.

- [#46] Explore a single-binary implementation after v1.0 (enhancement)

## Compatibility

Before 1.0, a minor version (0.x) can change behavior. Each such change is
labeled `breaking` and noted in the release notes, and deprecated options keep working
with a warning for at least one minor version. From 1.0 on, the config format only
changes in backward-compatible ways within a format `version`.

The tool requires Python 3.11 or later and stays in Python through 1.0.

[#23]: https://github.com/AlexFabre/commit-format/issues/23
[#24]: https://github.com/AlexFabre/commit-format/issues/24
[#25]: https://github.com/AlexFabre/commit-format/issues/25
[#26]: https://github.com/AlexFabre/commit-format/issues/26
[#27]: https://github.com/AlexFabre/commit-format/issues/27
[#28]: https://github.com/AlexFabre/commit-format/issues/28
[#29]: https://github.com/AlexFabre/commit-format/issues/29
[#30]: https://github.com/AlexFabre/commit-format/issues/30
[#31]: https://github.com/AlexFabre/commit-format/issues/31
[#41]: https://github.com/AlexFabre/commit-format/issues/41
[#19]: https://github.com/AlexFabre/commit-format/issues/19
[#22]: https://github.com/AlexFabre/commit-format/issues/22
[#32]: https://github.com/AlexFabre/commit-format/issues/32
[#33]: https://github.com/AlexFabre/commit-format/issues/33
[#34]: https://github.com/AlexFabre/commit-format/issues/34
[#35]: https://github.com/AlexFabre/commit-format/issues/35
[#36]: https://github.com/AlexFabre/commit-format/issues/36
[#37]: https://github.com/AlexFabre/commit-format/issues/37
[#39]: https://github.com/AlexFabre/commit-format/issues/39
[#40]: https://github.com/AlexFabre/commit-format/issues/40
[#42]: https://github.com/AlexFabre/commit-format/issues/42
[#43]: https://github.com/AlexFabre/commit-format/issues/43
[#44]: https://github.com/AlexFabre/commit-format/issues/44
[#45]: https://github.com/AlexFabre/commit-format/issues/45
[#46]: https://github.com/AlexFabre/commit-format/issues/46
