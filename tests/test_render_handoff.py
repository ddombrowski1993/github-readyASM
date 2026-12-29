import subprocess

import pytest
from deploy import check_handoff


def test_render_handoff(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    git("init", "-q", "--bare", "remote")
    git("init", "-q", "work")
    monkeypatch.chdir(tmp_path / "work")
    url = "https://" + check_handoff.REPO + ".git"
    git("remote", "add", "origin", url)
    git("config", "user.name", "Test")
    git("config", "user.email", "fiction@example.invalid")
    git("commit", "--allow-empty", "-qm", "old")
    old = git("rev-parse", "HEAD")
    git("push", "-q", "../remote", "HEAD:" + check_handoff.TARGET)
    git("commit", "--allow-empty", "-qm", "new")
    new = git("rev-parse", "HEAD")
    git("push", "-q", "../remote", "HEAD:refs/heads/feature")
    real = check_handoff.git

    def local(*args):
        if args[0] == "ls-remote":
            assert args[2] == "origin"
            return real(*args[:2], "../remote", *args[3:])
        return real(*args)

    monkeypatch.setattr(check_handoff, "git", local)
    with pytest.raises(ValueError, match="feature branch"):
        check_handoff.verify(new)
    with pytest.raises(ValueError, match="tested commit"):
        check_handoff.verify(old)
    git("push", "-q", "../remote", "HEAD:" + check_handoff.TARGET)
    assert check_handoff.verify(new) == new
    (tmp_path / "work" / "unsaved").touch()
    with pytest.raises(ValueError, match="uncommitted"):
        check_handoff.verify(new)
    git("remote", "set-url", "origin", "../remote")
    with pytest.raises(ValueError, match="Unexpected origin"):
        check_handoff.verify(new)
