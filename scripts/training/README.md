# Field Planner course production

The [accuracy review](../../docs/training-accuracy.md) tracks the current masters. The [chapter index](../../docs/training-library.md) lists durations and captions.

The player uses static MP4, WebVTT and JPEG assets. Recording is offline except for public basemaps, authorized lookup providers and initial tool downloads. Only the repository's private test fixture may be used for capture. No recording or speech package belongs in the deployed application.

The original Piper scripts and lessons are preserved. For historical captures use commit 8850b60 with [the original pipeline](legacy.md). Those selectors target the earlier layout. Current lessons use courses/NN.txt. The first two lines set the title and description. Chapter headings start with #. Each following line pairs one narration cue with ordered browser actions. The director uses real controls. The studio selects the appropriate Lake District fixture independently of the display number.

## Local dependencies

Use the repository's Python test environment, the React production build, Playwright Chromium, PostgreSQL test binaries and an H.264-capable Chromium for playback. Install kokoro-onnx 0.6.1, imageio-ffmpeg, Pillow and PyAV 19 in an isolated production environment. For optional speech recognition use faster-whisper with a local English model. Use a fresh folder for each recording session and keep all voice weights, downloaded workbooks, frames and audio caches out of Git.

Download [Kokoro ONNX model files](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) into KOKORO_MODELS. Check SHA-256 before use.

| Release file | Local name | SHA-256 |
|---|---|---|
| kokoro-v1.0.int8.onnx | kokoro.onnx | 6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb |
| voices-v1.0.bin | voices.bin | bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d |

## Capture

Build the current React client first. Set KOKORO_MODELS and FILM_CHROME to absolute paths. Use a separate staging copy of prototype as OUTPUT until review is complete. Keep the original deployed assets untouched until replacements pass.

```bash
export PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}"
export FIELD_PLANNER_DISPOSABLE_POSTGRES=1 FIELD_PLANNER_COURSES=1
unset FIELD_PLANNER_REACT_TEST_URL FILM_VERIFY FILM_RESUME
export FIELD_PLANNER_BROWSER_DIST="$PWD/prototype/dist"
export LESSON=18
export FILM="$(mktemp -d)"
python3 scripts/training/prepare.py
FILM_REHEARSE=1 python3 -m pytest -sq scripts/training/studio.py
python3 scripts/training/voice.py
python3 -m pytest -sq scripts/training/studio.py
python3 scripts/training/render.py "$OUTPUT"
python3 scripts/training/check.py "$OUTPUT"
```

The revised voice is Kokoro af_heart at speed 0.93. Preserve the model hashes and the pronunciation rules in voice.py. The direct.cjs action codes select real controls by role, label, text or CSS. A plus clicks, a question mark highlights, a hash types, a percent fills then blurs, an equals sign selects a partial label and a greater-than sign selects an exact label. An at sign chooses a local file. A dollar sign waits for the resulting download. For a later upload of the same file, give the download a fixed local filename after the arrow.

The demo data comes from seed.py and operations.py. The database is recreated by the temporary test fixture. The fictitious account switch for lesson 41 stays behind the title card. Lesson 26 generates random values in password fields. Never export raw browser state, cookies, credentials or capture folders. For a new course, register its number, parent, level and any additional required feature in prototype/src/trainingCatalog.json and update the independent expected order in playback.cjs.

Lesson 19 uses six fictional lots with no BET assignment. The snow example file pairs public National Weather Service Cleveland grid outlines with training amounts in millimeters. The fixture supplies both forecast layers locally. Verify five affected lots across four cities, two in Mentor and one remaining there after selecting red. Check the forecast cells and store popup on the street map before continuing to the team weather section.

Lesson 24 uses Visit-Route.csv in the Lake District workspace. Add 4101 on the map and 4102 by number. In the file, 4101 is a duplicate and 4104 has the wrong street. Only 4103 should be added. Start with Furthest First. Generate and save the preview, then compare both maps in Rethink Route. Accept the shorter 3.4-mile order. Confirm the exported workbook, PDF and HTML agree on the three stops and return to the hotel. Demonstrate lock, unlock, reverse and the alternate starting point after a check-in. Quick Record Visit then logs 4104 separately.

Lesson 47 uses a fictional site numbered 20405 in the same temporary workspace. The studio applies the turnover migration only to its disposable PostgreSQL fixture. Use the original survey version, a corporate store, no palm trees, one pond and an outside tank. Leave the exit sign count blank until review. Finish with 37 applicable answers, one note and two local downloads. The studio checks the committed survey after both rehearsal and recording.

For this lesson the recorder uses a 390 × 780 touch viewport. A separate local browser page displays the same live capture at phone size and in a magnified detail panel. Both views are rendered together into the usual chaptered 1920 × 1080 video. Inspect the full phone and magnified answer in the decoded review sheet. The composition runs only during local production. It needs no external provider.

Lesson 48 creates a two-question Entrance check draft in the disposable Lake District fixture. The studio installs the turnover and Forms migrations locally. Choose No to reveal a linked follow-up, check the tree and exercise both paths in Preview. The recording ends on Review without publishing, sharing or creating a response. For the targeted playback check, set FILM_VERIFY=1 and FILM_ONLY=48. Run the module and role checks separately using FILM_ACCESS_ONLY=1 with FILM_ONLY unset.

Lesson 43 uses January-visits.csv to publish three existing visits. Lessons 44 and 45 use published.cjs before capture to create a practice week through the scheduler in the disposable workspace. Keep these separate from the first-publication lessons. The recorder waits for visible street tiles on map shots. If the map cannot finish, retry with a working provider before releasing the shot.

Keep the same FILM folder after an interruption. Set FILM_RESUME to the failed cue key to replay prior actions against a fresh test fixture and capture from there. If a previous action or locator changes, restart at the first affected cue. Rendering reuses the saved timeline. Inspect the decoded contact sheet and caption intervals, listen to samples and check the result for authentication screens, private data and unexpected overlays. The checksum and alignment tests cannot judge teaching quality. For the introduction, publish the verified 01 assets and metadata using the existing setup filename and id to keep old direct links working.

## Verification

Run the two repeatable setup journeys against the built client with the same disposable environment. These check the saved store and employee, exported run contents, Schedule Detail and a Leadership Weekly Summary PDF. Optionally set FIELD_PLANNER_JOURNEY_SHOTS to an empty temporary directory for screenshots of the synthetic records at 1280 × 850. Then rebuild the client with approved media, point FIELD_PLANNER_BROWSER_DIST at that build, and test the player.

```bash
python3 -m pytest -sq scripts/training/journey.py
unset LESSON FILM_RESUME
unset FILM_ONLY FILM_ORDER FILM_ACCESS_ONLY
python3 scripts/training/verify_catalog.py prototype
export FILM_VERIFY=1
python3 -m pytest -sq scripts/training/studio.py
```

The catalog check compares scripts with delivered captions and embedded MP4 chapters, checks branding, metadata, audio and video formats, dimensions and each poster against the title visible at the beginning of narration. It requires no recording cache. A complete playback run also exercises User, Manager and Admin visibility and disables selected optional modules only in its own disposable fixture. FILM_ACCESS_ONLY=1 isolates that last check.

The playback test checks 1440 px desktop and 390 px emulated touch, caption counts against the served VTT, playback settings, every chapter, byte ranges, search, contextual help and end playback. Set FILM_FULL=1 for accelerated playback from beginning to end on desktop. Use FILM_ONLY with comma-separated numbers only for interim checks. With ASR_MODEL set, use listen.py with the client source folder and lesson numbers for additional offline speech checks.

### Compare the original and revised PMT screens

For an optional comparison, point FIELD_PLANNER_BASELINE_DIST at a separate production build of prototype from 8850b60. Use the same Python environment, disposable fixture and current FIELD_PLANNER_BROWSER_DIST as for the journeys. Run this from the repository root.

```bash
python3 -m pytest -sq scripts/training/equivalence.py
```

The baseline requires selecting saved technician targets. The revised client must select them automatically for the same valid profiles. The test compares the submitted settings and the resulting stops, targets, routes, conflicts and unscheduled work in two planning periods. It uses one private workspace and the same API for both clients. It never publishes either draft.
