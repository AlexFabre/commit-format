# pylint: disable=C0114
# pylint: disable=C0115
# pylint: disable=C0116
# pylint: disable=R0903

import shutil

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
        result = git_repo.run("-ns", "-t", "does-not-exist.toml")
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
        assert "Default 'origin/main'" in git_repo.run("--help").stdout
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
        assert "dependancies ==> dependencies" in result.stdout
        assert "\x1b[" not in result.stdout
