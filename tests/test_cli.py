# pylint: disable=C0114
# pylint: disable=C0115
# pylint: disable=C0116
# pylint: disable=R0903

import json
import os
import shutil
import subprocess
import sys

import pytest

from commit_format.commit_format import ExitCode

GOOD = "fix: a good commit\n\nWith a body explaining it."
TOO_LONG = "fix: " + "x" * 100


class TestExitCodes:
    def test_all_commits_pass(self, git_repo):
        git_repo.commit(GOOD)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.OK

    def test_violation(self, git_repo):
        git_repo.commit(TOO_LONG)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.VIOLATIONS

    def test_many_violation_kinds_still_exit_1(self, git_repo):
        git_repo.write(
            ".commit-format.toml",
            "[header]\npattern = '^feat: '\n"
            "[body]\nrequired = true\n"
            "[footer]\npattern = '^Signed-off-by: '\n",
        )
        git_repo.commit(TOO_LONG)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.VIOLATIONS

    def test_nothing_to_check(self, git_repo):
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.OK

    def test_on_base_branch(self, git_repo):
        git_repo.git("switch", "-q", "main")
        result = git_repo.run("-ns", "-b", "main")
        assert result.returncode == ExitCode.OK

    def test_missing_config_file(self, git_repo):
        git_repo.commit(GOOD)
        result = git_repo.run("-ns", "-c", "does-not-exist.toml")
        assert result.returncode == ExitCode.ERROR

    def test_outside_git_repository(self, tmp_path_factory, git_repo):
        outside = tmp_path_factory.mktemp("outside")
        git_repo.path = outside
        git_repo.env["GIT_CEILING_DIRECTORIES"] = str(outside.parent)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.ERROR

    def test_usage_error(self, git_repo):
        result = git_repo.run("--unknown-option")
        assert result.returncode == ExitCode.ERROR


def add_origin(repo, tmp_path_factory):
    """Give the repository an 'origin' remote holding main, and drop local main."""
    bare = tmp_path_factory.mktemp("origin") / "origin.git"
    repo.git("init", "-q", "--bare", "-b", "main", str(bare))
    repo.git("remote", "add", "origin", str(bare))
    repo.git("push", "-q", "origin", "main")
    repo.git("remote", "set-head", "origin", "main")
    repo.git("branch", "-q", "-D", "main")
    return bare


class TestBaseBranch:
    def test_unknown_base_is_an_error(self, git_repo):
        git_repo.commit(GOOD)
        result = git_repo.run("-ns", "-b", "does-not-exist")
        assert result.returncode == ExitCode.ERROR
        assert "Base branch 'does-not-exist' not found" in result.stdout

    def test_detects_remote_default_branch(self, git_repo, tmp_path_factory):
        add_origin(git_repo, tmp_path_factory)
        git_repo.commit(TOO_LONG)
        result = git_repo.run("-ns", "-v")
        assert "or 'origin/main'" in git_repo.run("--help").stdout
        assert result.returncode == ExitCode.VIOLATIONS

    def test_detects_origin_main_without_origin_head(self, git_repo, tmp_path_factory):
        add_origin(git_repo, tmp_path_factory)
        git_repo.git("remote", "set-head", "origin", "--delete")
        git_repo.commit(GOOD)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.OK
        assert "1/1 commits passed" in result.stdout

    def test_shallow_clone_hint(self, git_repo, tmp_path_factory):
        bare = add_origin(git_repo, tmp_path_factory)
        git_repo.git("push", "-q", "origin", "feature")
        clone = tmp_path_factory.mktemp("clone") / "repo"
        git_repo.git(
            "clone", "-q", "--depth", "1", "-b", "feature", f"file://{bare}", str(clone)
        )
        git_repo.path = clone
        result = git_repo.run("-ns", "-b", "origin/main")
        assert result.returncode == ExitCode.ERROR
        assert "shallow clone" in result.stdout


class TestInvalidConfig:
    def test_invalid_toml_exits_without_traceback(self, git_repo):
        git_repo.write(".commit-format.toml", '[header]\npattern = "^fix\\d: "\n')
        git_repo.commit(GOOD)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.ERROR
        assert "Traceback" not in result.stderr
        assert "not valid TOML" in result.stdout

    def test_invalid_regex_fails_before_checking_commits(self, git_repo):
        git_repo.write(".commit-format.toml", "[header]\npattern = '^(fix: '\n")
        git_repo.commit(GOOD)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.ERROR
        assert "Traceback" not in result.stderr
        assert "is not a valid regex" in result.stdout
        assert "commits passed" not in result.stdout


class TestBlankLine:
    def test_missing_blank_line_fails_by_default(self, git_repo):
        git_repo.commit("fix: a\nbody\n\nmore")
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.VIOLATIONS
        assert "missing blank line after the subject" in result.stdout

    def test_opt_out(self, git_repo):
        git_repo.write(".commit-format.toml", "[header]\nsingle_line = false\n")
        git_repo.commit("fix: a\nbody\n\nmore")
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.OK


class TestNoMerges:
    @pytest.fixture
    def repo_with_merge(self, git_repo):
        git_repo.write(".commit-format.toml", "[body]\nrequired = true\n")
        git_repo.commit(GOOD)
        git_repo.git("switch", "-q", "-c", "side", "main")
        # A different message, or both empty commits would get the same hash.
        git_repo.commit("fix: another good commit\n\nOn a side branch.")
        git_repo.git("switch", "-q", "feature")
        # A merge commit with git's default message: no body.
        git_repo.git("merge", "-q", "--no-ff", "--no-edit", "side")
        return git_repo

    def test_merge_commits_are_checked_by_default(self, repo_with_merge):
        result = repo_with_merge.run("-ns", "-b", "main")
        assert result.returncode == ExitCode.VIOLATIONS
        assert "2/3 commits passed" in result.stdout

    def test_no_merges(self, repo_with_merge):
        result = repo_with_merge.run("-ns", "-b", "main", "--no-merges")
        assert result.returncode == ExitCode.OK
        assert "2/2 commits passed" in result.stdout

    def test_no_merges_with_all(self, repo_with_merge):
        result = repo_with_merge.run("-ns", "-a", "--no-merges")
        assert result.returncode == ExitCode.OK


class TestColorOutput:
    def test_no_escape_codes_when_piped(self, git_repo):
        git_repo.commit(GOOD)
        git_repo.commit(TOO_LONG)
        result = git_repo.run("-ns")
        assert "\x1b[" not in result.stdout

    def test_color_always(self, git_repo):
        git_repo.commit(GOOD)
        result = git_repo.run("-ns", "--color", "always")
        assert "\x1b[" in result.stdout

    @pytest.mark.skipif(shutil.which("codespell") is None, reason="needs codespell")
    def test_no_escape_codes_in_spelling_report(self, git_repo):
        git_repo.commit("fix: a\n\nThe dependancies are updated.")
        result = git_repo.run()
        assert result.returncode == ExitCode.VIOLATIONS
        assert "line 3: dependancies ==> dependencies" in result.stdout
        assert "\x1b[" not in result.stdout


EDITOR_COMMENTS = (
    "# Please enter the commit message for your changes. Lines starting\n"
    "# with '#' will be ignored, and an empty message aborts the commit.\n"
    "#\n"
    "# On branch feature\n"
)
SCISSORS = "# ------------------------ >8 ------------------------\n"


class TestFileMode:
    def test_good_message(self, git_repo):
        git_repo.write("MSG", GOOD + "\n")
        result = git_repo.run("-ns", "--file", "MSG")
        assert result.returncode == ExitCode.OK
        assert "Commit MSG OK" in result.stdout

    def test_bad_message(self, git_repo):
        git_repo.write("MSG", TOO_LONG + "\n")
        result = git_repo.run("-ns", "--file", "MSG")
        assert result.returncode == ExitCode.VIOLATIONS
        assert "Commit MSG: exceeds 72 chars limit" in result.stdout

    def test_comment_lines_are_ignored(self, git_repo):
        long_comment = "# " + "x" * 100 + "\n"
        git_repo.write("MSG", GOOD + "\n\n" + EDITOR_COMMENTS + long_comment)
        result = git_repo.run("-ns", "--file", "MSG")
        assert result.returncode == ExitCode.OK

    def test_text_below_scissors_is_ignored(self, git_repo):
        diff = "diff --git a/x b/x\n+" + "y" * 100 + "\n"
        git_repo.write("MSG", GOOD + "\n\n" + EDITOR_COMMENTS + SCISSORS + diff)
        result = git_repo.run("-ns", "--file", "MSG")
        assert result.returncode == ExitCode.OK

    def test_custom_comment_char(self, git_repo):
        git_repo.git("config", "core.commentChar", ";")
        git_repo.write("MSG", GOOD + "\n\n; " + "x" * 100 + "\n")
        result = git_repo.run("-ns", "--file", "MSG")
        assert result.returncode == ExitCode.OK

    def test_stdin(self, git_repo):
        result = git_repo.run("-ns", "--file", "-", input_text=TOO_LONG + "\n")
        assert result.returncode == ExitCode.VIOLATIONS
        assert "Commit message: exceeds 72 chars limit" in result.stdout

    def test_missing_file(self, git_repo):
        result = git_repo.run("-ns", "--file", "does-not-exist")
        assert result.returncode == ExitCode.ERROR
        assert "Cannot read commit message" in result.stdout

    def test_outside_git_repository(self, tmp_path_factory, git_repo):
        outside = tmp_path_factory.mktemp("outside")
        (outside / "MSG").write_text(GOOD + "\n")
        git_repo.path = outside
        git_repo.env["GIT_CEILING_DIRECTORIES"] = str(outside.parent)
        result = git_repo.run("-ns", "--file", "MSG")
        assert result.returncode == ExitCode.OK

    def test_commit_msg_hook(self, git_repo):
        hook = git_repo.path / ".git" / "hooks" / "commit-msg"
        hook.write_text(
            "#!/bin/sh\n"
            f'exec "{sys.executable}" -m commit_format.commit_format -ns --file "$1"\n'
        )
        hook.chmod(0o755)

        def commit(message):
            return subprocess.run(
                ["git", "commit", "-q", "--allow-empty", "-m", message],
                cwd=git_repo.path,
                env=git_repo.env,
                capture_output=True,
                text=True,
                check=False,
            )

        rejected = commit("fix: a\nbody without blank line")
        assert rejected.returncode != 0
        # git shows the output of hooks on stderr.
        assert "missing blank line after the subject" in rejected.stderr
        assert commit(GOOD).returncode == 0


@pytest.mark.skipif(shutil.which("codespell") is None, reason="needs codespell")
class TestSpellingOptions:
    MESSAGE = "fix: a\n\nThe teh word is mendatory."

    def test_default_dictionaries(self, git_repo):
        git_repo.commit(self.MESSAGE)
        result = git_repo.run()
        assert "teh ==> the" in result.stdout
        assert "mendatory" not in result.stdout.split("proposition:")[1]

    def test_ignore_words_list(self, git_repo):
        git_repo.write(
            ".commit-format.toml", "[spelling]\nignore_words_list = ['teh']\n"
        )
        git_repo.commit(self.MESSAGE)
        result = git_repo.run()
        assert result.returncode == ExitCode.OK

    def test_custom_dictionary_keeps_default_one(self, git_repo):
        git_repo.write("words.txt", "mendatory->mandatory\n")
        git_repo.write(".commit-format.toml", "[spelling]\ndictionary = 'words.txt'\n")
        git_repo.commit(self.MESSAGE)
        result = git_repo.run()
        assert result.returncode == ExitCode.VIOLATIONS
        assert "mendatory ==> mandatory" in result.stdout
        assert "teh ==> the" in result.stdout

    def test_codespell_config_in_another_directory(self, git_repo):
        (git_repo.path / ".config").mkdir()
        git_repo.write(".config/codespellrc", "[codespell]\nignore-words-list = teh\n")
        git_repo.write(
            ".config/commit-format.toml", "[spelling]\nconfig = 'codespellrc'\n"
        )
        git_repo.commit("fix: a\n\nThe teh word.")
        result = git_repo.run("-c", ".config/commit-format.toml")
        assert result.returncode == ExitCode.OK

    def test_project_codespellrc_is_used(self, git_repo):
        git_repo.write(".codespellrc", "[codespell]\nignore-words-list = teh\n")
        git_repo.commit("fix: a\n\nThe teh word.")
        result = git_repo.run()
        assert result.returncode == ExitCode.OK

    def test_missing_dictionary_file(self, git_repo):
        git_repo.write(".commit-format.toml", "[spelling]\ndictionary = 'nope.txt'\n")
        git_repo.commit(GOOD)
        result = git_repo.run()
        assert result.returncode == ExitCode.ERROR
        assert "'spelling.dictionary': file not found: nope.txt" in result.stdout


class TestManyCommits:
    @pytest.mark.skipif(shutil.which("codespell") is None, reason="needs codespell")
    def test_spelling_findings_go_to_the_right_commit(self, git_repo):
        good = git_repo.commit("fix: one\n\nA correct body.")
        bad = git_repo.commit("fix: two\n\nThe teh body.")
        git_repo.commit("fix: three\n\nAnother correct body.")
        result = git_repo.run()
        assert f"Commit {bad} has spelling mistakes" in result.stdout
        assert f"Commit {good} OK" in result.stdout
        assert "2/3 commits passed" in result.stdout

    def test_trailers_from_git_log(self, git_repo):
        git_repo.write(
            ".commit-format.toml",
            "[footer]\nrequired = ['Signed-off-by']\nlast = 'Signed-off-by'\n",
        )
        ok = git_repo.commit("fix: a\n\nBody\n---\nmore\n\nSigned-off-by: A <a@b.c>")
        unsigned = git_repo.commit("fix: b\n\nBody.")
        result = git_repo.run("-ns")
        assert f"Commit {ok} OK" in result.stdout
        assert f"Commit {unsigned}: missing trailer Signed-off-by" in result.stdout


class TestOutputFormats:
    @pytest.fixture
    def repo(self, git_repo):
        git_repo.write(
            ".commit-format.toml",
            "[footer]\nforbidden = ['Co-Authored-By']\n",
        )
        git_repo.commit(GOOD)
        self_sha = git_repo.commit(
            TOO_LONG + "\nno blank line\n\nCo-authored-by: Bot <bot@b.c>"
        )
        git_repo.sha = self_sha
        return git_repo

    def test_compact(self, repo):
        result = repo.run("-ns", "--format", "compact")
        assert result.returncode == ExitCode.VIOLATIONS
        assert result.stdout.splitlines() == [
            f"{repo.sha}:1: line-max-length: line exceeds 72 chars limit (105)",
            f"{repo.sha}:2: blank-line-after-subject: missing blank line after the subject",
            f"{repo.sha}:4: trailer-forbidden: forbidden trailer Co-Authored-By",
        ]

    def test_json(self, repo):
        result = repo.run("-ns", "--format", "json")
        assert result.returncode == ExitCode.VIOLATIONS
        findings = json.loads(result.stdout)
        assert findings[0] == {
            "commit": repo.sha,
            "rule": "line-max-length",
            "message": "line exceeds 72 chars limit (105)",
            "line": 1,
            "severity": "error",
        }
        assert [f["rule"] for f in findings] == [
            "line-max-length",
            "blank-line-after-subject",
            "trailer-forbidden",
        ]

    def test_github(self, repo):
        result = repo.run("-ns", "--format", "github")
        assert result.stdout.splitlines()[2] == (
            "::error title=commit-format%3A trailer-forbidden::"
            f"Commit {repo.sha}, line 4: forbidden trailer Co-Authored-By"
        )

    def test_json_when_nothing_to_check(self, git_repo):
        result = git_repo.run("-ns", "--format", "json")
        assert result.returncode == ExitCode.OK
        assert json.loads(result.stdout) == []

    def test_errors_go_to_stderr(self, git_repo):
        git_repo.commit(GOOD)
        result = git_repo.run("-ns", "--format", "json", "-c", "missing.toml")
        assert result.returncode == ExitCode.ERROR
        assert result.stdout == ""
        assert "Config file not found" in result.stderr

    def test_file_mode(self, git_repo):
        git_repo.write("MSG", TOO_LONG + "\n")
        result = git_repo.run("-ns", "--format", "compact", "--file", "MSG")
        assert (
            result.stdout
            == "MSG:1: line-max-length: line exceeds 72 chars limit (105)\n"
        )

    @pytest.mark.skipif(shutil.which("codespell") is None, reason="needs codespell")
    def test_one_finding_per_typo(self, git_repo):
        sha = git_repo.commit("fix: a\n\nThe teh word\nand dependancies.")
        result = git_repo.run("--format", "compact")
        assert result.stdout.splitlines() == [
            f"{sha}:3: spelling: teh ==> the",
            f"{sha}:4: spelling: dependancies ==> dependencies",
        ]


class TestHead:
    def test_head_limits_the_range(self, git_repo):
        first = git_repo.commit(GOOD)
        git_repo.commit(TOO_LONG)
        result = git_repo.run("-ns", "-b", "main", "--head", first)
        assert result.returncode == ExitCode.OK
        assert "1/1 commits passed" in result.stdout

    def test_head_with_base_sha(self, git_repo):
        base = git_repo.commit(TOO_LONG)
        head = git_repo.commit(GOOD)
        result = git_repo.run("-ns", "-b", base, "--head", head)
        assert result.returncode == ExitCode.OK
        assert "1/1 commits passed" in result.stdout

    def test_unknown_head(self, git_repo):
        result = git_repo.run("-ns", "--head", "nope")
        assert result.returncode == ExitCode.ERROR
        assert "Head 'nope' not found." in result.stdout


class TestConfigOption:
    def test_deprecated_template_option(self, git_repo):
        git_repo.write("cfg.toml", "[body]\nrequired = true\n")
        git_repo.commit("fix: no body")
        result = git_repo.run("-ns", "-t", "cfg.toml")
        assert result.returncode == ExitCode.VIOLATIONS
        assert "Option -t/--template is deprecated" in result.stdout

    def test_config_option(self, git_repo):
        git_repo.write("cfg.toml", "[body]\nrequired = true\n")
        git_repo.commit("fix: no body")
        result = git_repo.run("-ns", "--config", "cfg.toml")
        assert result.returncode == ExitCode.VIOLATIONS
        assert "deprecated" not in result.stdout

    def test_toml_file_has_priority(self, git_repo):
        git_repo.write(".commit-format", "[body]\nrequired = true\n")
        git_repo.write(".commit-format.toml", "[body]\nrequired = false\n")
        git_repo.commit("fix: no body")
        result = git_repo.run("-ns")
        assert "Using config file: .commit-format.toml" in result.stdout
        assert result.returncode == ExitCode.OK


V1 = "version = 1\n"


class TestConfigV1:
    def test_rules(self, git_repo):
        git_repo.write(
            ".commit-format.toml",
            V1 + "[rules.subject-pattern]\npattern = '^feat: '\n"
            "[rules.body-required]\n",
        )
        sha = git_repo.commit("fix: no body")
        result = git_repo.run("-ns", "--format", "compact")
        assert result.returncode == ExitCode.VIOLATIONS
        assert result.stdout.splitlines() == [
            f"{sha}:1: subject-pattern: header does not match required pattern",
            f"{sha}: body-required: commit body is empty",
        ]

    def test_warning_does_not_fail(self, git_repo):
        git_repo.write(
            ".commit-format.toml", V1 + "[rules.body-required]\nseverity = 'warning'\n"
        )
        sha = git_repo.commit("fix: no body")
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.OK
        assert f"Commit {sha}: commit body is empty (warning)" in result.stdout
        assert "1/1 commits passed" in result.stdout

    def test_strict_fails_on_warnings(self, git_repo):
        git_repo.write(
            ".commit-format.toml", V1 + "[rules.body-required]\nseverity = 'warning'\n"
        )
        git_repo.commit("fix: no body")
        result = git_repo.run("-ns", "--strict", "--format", "json")
        assert result.returncode == ExitCode.VIOLATIONS
        assert json.loads(result.stdout)[0]["severity"] == "warning"

    def test_off_disables_a_default_rule(self, git_repo):
        git_repo.write(
            ".commit-format.toml",
            V1 + "[rules.blank-line-after-subject]\nseverity = 'off'\n",
        )
        git_repo.commit("fix: a\nbody without blank line")
        result = git_repo.run("-ns", "--format", "json")
        assert result.returncode == ExitCode.OK
        assert json.loads(result.stdout) == []

    def test_line_max_length_from_config(self, git_repo):
        git_repo.write(
            ".commit-format.toml", V1 + "[rules.line-max-length]\nmax = 120\n"
        )
        git_repo.commit(TOO_LONG)
        assert git_repo.run("-ns").returncode == ExitCode.OK
        # The command line has priority over the config.
        assert git_repo.run("-ns", "-l", "50").returncode == ExitCode.VIOLATIONS

    def test_exempt(self, git_repo):
        git_repo.write(
            ".commit-format.toml",
            V1 + "[rules.body-required]\n[exempt]\nfixup = true\nrevert = true\n",
        )
        fixup = git_repo.commit("fixup! fix: a good commit")
        revert = git_repo.commit('Revert "fix: a good commit"')
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.OK
        assert f"Commit {fixup} skipped (exempt)" in result.stdout
        assert f"Commit {revert} skipped (exempt)" in result.stdout

    def test_exempt_merges(self, git_repo):
        git_repo.write(
            ".commit-format.toml",
            V1 + "[rules.body-required]\n[exempt]\nmerges = true\n",
        )
        git_repo.commit(GOOD)
        git_repo.git("switch", "-q", "-c", "side", "main")
        git_repo.commit("fix: on a side branch\n\nWith a body.")
        git_repo.git("switch", "-q", "feature")
        git_repo.git("merge", "-q", "--no-ff", "--no-edit", "side")
        result = git_repo.run("-ns", "-b", "main")
        assert result.returncode == ExitCode.OK
        assert "2/2 commits passed" in result.stdout

    def test_invalid_v1_config(self, git_repo):
        git_repo.write(".commit-format.toml", V1 + "[rules.subject-patern]\n")
        git_repo.commit(GOOD)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.ERROR
        assert "unknown rule 'subject-patern', did you mean 'subject-pattern'?" in (
            result.stdout
        )

    def test_subject_max_length(self, git_repo):
        git_repo.write(
            ".commit-format.toml", V1 + "[rules.subject-max-length]\nmax = 50\n"
        )
        sha = git_repo.commit(
            "fix: " + "x" * 50 + "\n\nThe body can be longer than 50."
        )
        result = git_repo.run("-ns", "--format", "compact")
        assert result.returncode == ExitCode.VIOLATIONS
        assert result.stdout.splitlines() == [
            f"{sha}:1: subject-max-length: subject exceeds 50 chars limit (55)"
        ]

    def test_subject_max_length_needs_max(self, git_repo):
        git_repo.write(".commit-format.toml", V1 + "[rules.subject-max-length]\n")
        git_repo.commit(GOOD)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.ERROR
        assert "'rules.subject-max-length' needs 'max'" in result.stdout

    def test_extends_preset(self, git_repo):
        git_repo.write(
            ".commit-format.toml",
            V1 + "extends = 'zephyr'\n[rules.trailer-required]\nseverity = 'warning'\n",
        )
        good = git_repo.commit(
            "drivers: sensor: fix bus I/O error handling\n\n"
            "Retry the transfer once.\n\n"
            "Signed-off-by: Jane Doe <jane@example.com>"
        )
        bad = git_repo.commit("fix it\n\nWith a body.")
        result = git_repo.run("-ns", "--format", "compact")
        assert result.returncode == ExitCode.VIOLATIONS
        assert good not in result.stdout
        assert result.stdout.splitlines() == [
            f"{bad}:1: subject-pattern: header does not match required pattern",
            f"{bad}: trailer-required: missing trailer Signed-off-by",
        ]

    def test_extends_unknown_preset(self, git_repo):
        git_repo.write(".commit-format.toml", V1 + "extends = 'zepyhr'\n")
        git_repo.commit(GOOD)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.ERROR
        assert "unknown preset 'zepyhr', did you mean 'zephyr'?" in result.stdout

    def test_base_from_config(self, git_repo):
        git_repo.commit(TOO_LONG)
        git_repo.git("branch", "-q", "base")
        git_repo.commit(GOOD)
        git_repo.write(".commit-format.toml", V1 + "[general]\nbase = 'base'\n")
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.OK
        assert "1/1 commits passed" in result.stdout
        # The command line has priority over the config.
        assert git_repo.run("-ns", "-b", "main").returncode == ExitCode.VIOLATIONS

    def test_unknown_base_from_config(self, git_repo):
        git_repo.write(".commit-format.toml", V1 + "[general]\nbase = 'nope'\n")
        git_repo.commit(GOOD)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.ERROR
        assert "Base branch 'nope' not found" in result.stdout

    def test_spelling_off_does_not_need_codespell(self, git_repo):
        git_repo.write(
            ".commit-format.toml", V1 + "[rules.spelling]\nseverity = 'off'\n"
        )
        git_repo.commit(GOOD)
        git_dir = os.path.dirname(shutil.which("git"))
        if os.path.exists(os.path.join(git_dir, "codespell")):
            pytest.skip("codespell is installed next to git")
        git_repo.env["PATH"] = git_dir
        result = git_repo.run()
        assert result.returncode == ExitCode.OK

    def test_legacy_format_warns(self, git_repo):
        git_repo.write(".commit-format.toml", "[body]\nrequired = true\n")
        git_repo.commit(GOOD)
        result = git_repo.run("-ns")
        assert result.returncode == ExitCode.OK
        assert "uses the legacy format" in result.stdout
