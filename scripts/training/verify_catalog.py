"""Check delivered media independently of the recording cache. Requires PyAV 19 and Pillow."""
import json
from pathlib import Path
import sys

import av
from PIL import Image, ImageChops, ImageStat


def seconds(value):
    h, m, s = value.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def verify(app, course):
    slug = "setup" if course.stem == "01" else course.stem
    base = app / "public/training" / slug
    meta = json.loads((app / f"src/{slug}Video.json").read_text(encoding="utf8"))
    title, description, *lines = course.read_text(encoding="utf8").splitlines()
    assert meta["id"] == slug
    assert meta["title"] == "Field Planner — " + title and description == meta["description"]
    chapters = meta["chapters"]
    assert [line[2:] for line in lines if line.startswith("# ")] == [c["title"] for c in chapters]
    narration = " ".join(line.split("|")[1] for line in lines if "|" in line)
    assert "Field Planner 2.0" not in title + description + narration
    captions = base.with_suffix(".vtt").read_text(encoding="utf8").strip().split("\n\n")
    assert captions.pop(0) == "WEBVTT" and captions
    words, end = [], 0
    for caption in captions:
        timing, *text = caption.splitlines()
        start, arrow, stop, *_ = timing.split()
        assert arrow == "-->" and end <= seconds(start) < seconds(stop) <= meta["duration"]
        end = seconds(stop)
        words.extend(" ".join(text).split())
    assert words == narration.split()
    with Image.open(base.with_suffix(".jpg")) as poster:
        assert poster.size == (960, 540)
        thumbnail = poster.convert("RGB").resize((240, 135))
    with av.open(str(base.with_suffix(".mp4"))) as movie:
        video, = movie.streams.video
        audio, = movie.streams.audio
        assert (video.name, video.codec_context.width, video.codec_context.height, audio.name) == ("h264", 1920, 1080, "aac")
        assert abs(movie.duration / av.time_base - meta["duration"]) < 0.15
        for mark, chapter in zip(movie.chapters(), chapters, strict=True):
            assert mark["metadata"]["title"] == chapter["title"]
            assert abs(float(mark["start"] * mark["time_base"]) - chapter["start"]) < 0.002
        # Compare with the title displayed when narration starts. Historical
        # recordings can contain a dashboard frame before the slate appears.
        opening = None
        for frame in movie.decode(video=0):
            if frame.time > 0.2:
                break
            opening = frame
        assert opening is not None
        title_image = opening.to_image().resize(thumbnail.size)
        difference = ImageChops.difference(thumbnail, title_image)
        assert max(ImageStat.Stat(difference).mean) < 4, f"{slug} poster differs from the opening title"
    return len(chapters), len(captions)


def main(app):
    catalog = json.loads((app / "src/trainingCatalog.json").read_text(encoding="utf8"))
    ids = [entry[0] for lessons in catalog.values() for entry in lessons]
    courses = sorted(Path(__file__).with_name("courses").glob("[0-9][0-9].txt"))
    assert sorted(ids) == [course.stem for course in courses]
    marks = captions = 0
    for course in courses:
        print(course.stem, end=" ", flush=True)
        count, cues = verify(app, course)
        marks += count
        captions += cues
    print(f"\n{len(ids)} recordings, {marks} chapters, {captions} captions")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
