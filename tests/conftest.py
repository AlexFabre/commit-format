# pylint: disable=C0114
# pylint: disable=C0115
# pylint: disable=C0116

import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class GitRepo:
    """A throwaway git repository, isolated from the user's git config."""

    def __init__(self, path: Path):
        self.path = path
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "PYTHONPATH": str(PROJECT_ROOT),
        }
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=self.path,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout

    def commit(self, message: str) -> str:
        self.git("commit", "-q", "--allow-empty", "--cleanup=verbatim", "-m", message)
        return self.git("rev-parse", "--short", "HEAD").strip()

    def write(self, name: str, content: str) -> Path:
        path = self.path / name
        path.write_text(content)
        return path

    def run(self, *args: str, input_text=None) -> subprocess.CompletedProcess:
        """Run commit-format in the repository."""
        return subprocess.run(
            [sys.executable, "-m", "commit_format.commit_format", *args],
            input=input_text,
            cwd=self.path,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )


@pytest.fixture
def git_repo(tmp_path) -> GitRepo:
    """A repository with one commit on main and a checked-out branch 'feature'."""
    repo = GitRepo(tmp_path)
    repo.commit("init: initial commit\n\nFirst commit of the test repository.")
    repo.git("switch", "-q", "-c", "feature")
    return repo
