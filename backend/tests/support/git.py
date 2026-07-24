"""Throwaway git repos to analyse, built at runtime and cloned over file://."""

import os
import shutil
import subprocess
from pathlib import Path

SAMPLE_REPO = Path(__file__).parents[1] / "fixtures" / "sample_repo"


class GitRepo:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True)
        self._git("init", "--quiet", "--initial-branch=main")

    @property
    def url(self) -> str:
        return self.root.as_uri()

    def copy_sample(self) -> None:
        shutil.copytree(SAMPLE_REPO, self.root, dirs_exist_ok=True)

    def write(self, path: str, content: str) -> None:
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)

    def commit(self, email: str, date: str = "2026-05-03T09:00:00+00:00") -> str:
        self._git("add", "--all", "--force")
        self._git("commit", "--quiet", "--message", "change", email=email, date=date)
        return self._git("rev-parse", "HEAD")

    def _git(self, *args: str, email: str = "", date: str = "") -> str:
        name = email.partition("@")[0]
        env = {
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email,
            "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_DATE": date,
        }
        done = subprocess.run(
            ["git", *args], cwd=self.root, env=env, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()
