# pylint: disable=C0114
# pylint: disable=C0115
# pylint: disable=C0116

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
