# Recording the setup walkthrough

The lesson plays at **Help & How To → Getting Started & Initial Setup → Video 01**. Vite copies the MP4, poster and WebVTT file from `prototype/public/training`. The existing Render gateway forwards range requests to the React static server. The media is public and must contain only demonstration data. The lesson metadata lives in `prototype/src/setupVideo.json`. The React player mounts when a viewer expands the lesson and unmounts on close.

## Reproduce locally

Use a Linux development environment with the repository browser test dependencies, PostgreSQL client and server binaries on PATH, Node, Python 3.12, DejaVu Sans and Chromium. Run from the repository root. Keep the tools and intermediates outside the repository. These commands use the existing temporary browser test fixture. Never point the recorder at an existing workspace or pass a database URL. The fixture starts a socket-only test cluster and tears it down after the test. The normal React map requests OpenStreetMap tiles. The sample uses a public civic location for one geocoding lookup. The remaining addresses and both workers are fictional.

```bash
export FILM="$(mktemp -d)"
export PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}"
export FIELD_PLANNER_DISPOSABLE_POSTGRES=1
unset FIELD_PLANNER_REACT_TEST_URL
export FIELD_PLANNER_BROWSER_DIST="$PWD/prototype/dist"
npm --prefix prototype ci
npm --prefix prototype run build
npm --prefix "$FILM" install playwright@1.51.1
export NODE_PATH="$FILM/node_modules"
"$FILM/node_modules/.bin/playwright" install chromium --only-shell
python3 -m pip install piper-tts==1.9.2 imageio-ffmpeg==0.8.2
model=https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium
curl -fLsS "$model.onnx" -o "$FILM/voice.onnx"
curl -fLsS "$model.onnx.json" -o "$FILM/voice.onnx.json"
python3 scripts/training/voice.py
python3 -m pytest -sq scripts/training/studio.py
python3 scripts/training/render.py prototype
npm --prefix prototype run build
FILM_VERIFY=1 FILM_CHROME=/path/to/H264-capable/chrome python3 -m pytest -sq scripts/training/studio.py
```

Use an isolated Python environment. Install the app and API requirements plus pytest and httpx2 there before starting. The [Piper Lessac medium voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium) used here has model SHA-256 `5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f`. Keep the voice model and local audio cache out of Git. Use a fresh working directory when changing voices.

## Editing

1. Edit the chapter headings and keyed lines in `narration.txt` first. Keep the corresponding actions in `record.cjs` in the same order. The two CSVs illustrate duplicate review and correction.
2. Generate speech before capture. Each sentence has a separate PCM file so a single edit does not invalidate the whole recording. The recorded cursor, pulse and temporary outlines are presentation overlays. No application API responses are mocked.
3. Review the capture. If a step fails, correct the action and rerun the recording command with `FILM_RESUME=key` using the same work directory. This replays earlier actions in a fresh fixture, then records from that cue. Restart from the beginning if earlier actions or timing changed.
4. Render and inspect the MP4, WebVTT, poster and chapter JSON together. The editor holds the last compositor frame during reading pauses, removes waits between steps and uses variable frame rate to save space. It derives captions from speech lengths, splitting longer sentences near quiet points. Verify wording, timing, map attribution, legibility, chapter jumps and full playback before committing.

## Field Planner lessons 02–11

Use the same environment and commands above with a separate FILM directory for each lesson. Set LESSON to a two-digit number before synthesis, recording and rendering. Keep the voice model and its configuration in each directory or symlink them. Run `python3 scripts/training/check.py prototype` with PyAV installed to decode the MP4, check every caption against the source waveform and create a contact sheet. Inspect that sheet, the recording, sound and any downloads. Unset LESSON and FILM_RESUME before the playback suite. Set FILM_FULL=1 for accelerated end-to-end desktop playback.

Each lessons file contains the title and description, followed by chapter headings and keyed narration. Fields after the narration give Playwright actions in order. The first character selects the action (highlight, click, select, type, fill, upload or download). The locator and optional value follow. See direct.cjs for the full vocabulary. Keep navigation and saved-result checks in the script. Browser confirmation prompts are accepted only in the disposable fixture. The native file picker and confirmation dialogs are outside Chromium's recording surface.

Each render writes a numbered Video.json entry and static assets. The Help registry groups entries and checks availability. Review module mappings in trainingLibrary.js when adding a new lesson. Use only fictional public-safe material. The media paths are public even though operational pages check permissions.
