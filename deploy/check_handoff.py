"""Read-only GitHub handoff check. Run from the tested release worktree."""
import subprocess
import sys

TARGET = "refs/heads/field-planner-2.0"
REPO = "github.com/ddombrowski1993/github-readyASM"
URLS = {prefix + REPO.replace("/", separator, 1) + suffix
        for prefix, separator in (("https://", "/"), ("git@", ":"), ("ssh://git@", "/"))
        for suffix in ("", ".git")}


def git(*args):
    return subprocess.check_output(
        ["git", *args], text=True, stderr=subprocess.PIPE, timeout=45
    ).strip()


def verify(candidate):
    if git("remote", "get-url", "origin") not in URLS:
        raise ValueError("Unexpected origin. Check the Field Planner repository.")
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Release worktree has uncommitted files.")
    sha = git("rev-parse", "--verify", "--end-of-options", candidate + "^{commit}")
    if sha != git("rev-parse", "HEAD"):
        raise ValueError("Run from the worktree containing the tested commit at HEAD.")
    remote = git("ls-remote", "--exit-code", "origin", TARGET)
    if remote != sha + "\t" + TARGET:
        raise ValueError(f"GitHub field-planner-2.0 does not point to {sha}. "
                         "A feature branch push is insufficient.")
    return sha


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python deploy/check_handoff.py TESTED_COMMIT")
    try:
        print("Verified GitHub field-planner-2.0 at", verify(sys.argv[1]))
    except ValueError as exc:
        sys.exit(str(exc))
    except (OSError, subprocess.SubprocessError):
        sys.exit("Could not verify the release against GitHub. Handoff blocked.")
