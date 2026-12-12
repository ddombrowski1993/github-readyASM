from src import build_info


def test_build_id_displays_only_revision_hashes(monkeypatch):
    for name in ("RENDER_GIT_COMMIT", "GITHUB_SHA", "COMMIT_SHA", "STREAMLIT_COMMIT_SHA"):
        monkeypatch.setenv(name, "unrelated-settings-value")
    monkeypatch.setattr(build_info.subprocess, "check_output", lambda *args, **kwargs: "not-a-commit")
    identify = build_info.build_identifier.__wrapped__
    assert identify() == "build id unavailable"
    monkeypatch.setenv("GITHUB_SHA", "abcdef012345" * 3 + "abcd")
    assert identify() == "abcdef012345"
    monkeypatch.setenv("RENDER_GIT_COMMIT", "1234567890" * 4)
    assert identify() == "123456789012"
