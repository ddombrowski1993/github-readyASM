"""Offline public entry, role-filtered help and training package controls."""
import json
import os
from pathlib import Path
import re
import secrets

import pytest
from sqlalchemy import text

from test_react_api_postgres import api_environment, private_postgres, react_test_url, run_browser_workflow
from src.auth import hash_password


@pytest.mark.skipif(os.getenv("FIELD_PLANNER_DISPOSABLE_POSTGRES") != "1",
                    reason="Requires disposable PostgreSQL")
@pytest.mark.skipif(not all(os.getenv(k) for k in ("FILM_CHROME", "FIELD_PLANNER_BROWSER_DIST")),
                    reason="Requires built assets and a local browser with H.264 playback")
def test_public_training(private_postgres, api_environment, monkeypatch):
    if not private_postgres:
        pytest.skip("Only for a disposable PostgreSQL cluster")
    temporary = secrets.token_urlsafe(32)
    with api_environment.begin() as db:
        assert not db.scalar(text("show listen_addresses"))
        db.execute(text("update public.app_users set password_hash=:value where id in (2,3)"),
                   {"value": hash_password(temporary)})
    monkeypatch.setenv("FP_TEMP_TEST_LOGIN", temporary)
    run_browser_workflow(monkeypatch, "public_training.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built training assets")
def test_training_package():
    """Check files and nominal time ranges. Actual playback is sampled separately."""
    src = Path(__file__).resolve().parents[1] / "prototype" / "src"
    media = Path(os.environ["FIELD_PLANNER_BROWSER_DIST"]) / "training"
    catalog = json.loads((src / "trainingCatalog.json").read_text(encoding="utf-8"))
    ids = [row[0] for lessons in catalog.values() for row in lessons]
    assert ids and len(set(ids)) == len(ids)

    def seconds(timestamp):
        h, m, s = map(float, timestamp.split(":"))
        return h * 3600 + m * 60 + s

    pattern = re.compile(r"(\d\d:\d\d:\d\d\.\d+) --> (\d\d:\d\d:\d\d\.\d+)")
    chapter_count = cue_count = 0
    for number in ids:
        path = src / ("setupVideo.json" if number == "01" else number + "Video.json")
        lesson = json.loads(path.read_text(encoding="utf-8"))
        duration = lesson["duration"]
        base = media / lesson["id"]
        for ext in (".mp4", ".jpg", ".vtt"):
            assert base.with_suffix(ext).stat().st_size > 0
        track = base.with_suffix(".vtt").read_text(encoding="utf-8-sig")
        assert track.startswith("WEBVTT")
        times = pattern.findall(track)
        assert times and len(times) == track.count(" --> ")
        assert all(0 <= seconds(start) < seconds(end) <= duration + .25 for start, end in times)
        positions = [chapter["start"] for chapter in lesson["chapters"]]
        assert positions and positions == sorted(set(positions))
        assert 0 <= positions[0] and positions[-1] < duration
        chapter_count += len(positions)
        cue_count += len(times)
    print(f"Checked {len(ids)} training bundles, {chapter_count} chapters and {cue_count} caption cues")
