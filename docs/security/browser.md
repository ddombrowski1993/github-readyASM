# Public sign-in, browser state and learning materials

On revision `65f5028`, the signed-out screen offered account creation, recovery and the introductory video. The test browser reached the training library only after signing in. The Help screen filtered its contents by role. **Training files ship with the static website**, so use only materials approved for public distribution in this build. Whether the organization requires restricted distribution is a policy decision.

## Environment and evidence

**Six distinct tests passed.** These comprised four existing browser tests and two supplemental checks covering the UI and the media package. There were no skipped or failed cases in these runs.

The production-mode React build from a private copy of the specified revision matched the supplied build directory byte for byte. Tests ran against a loopback application server with a fresh socket-only PostgreSQL cluster, isolated test accounts and local Chromium with H.264 support. Outbound browser resources were blocked. No production account, operational data, live service, email delivery or hosted infrastructure was involved.

| Check | Observed behavior |
|---|---|
| Public entry | A direct visit to the Help page displayed sign-in. Opening and leaving the account creation and recovery forms made no workspace requests. The video player was absent until selected. The signed-out session and workspace profile checks returned 401. |
| Public movie | The first preview used an image. On desktop and phone, the 355-second video advanced with English captions. Seeking at 4, 260 and 350 seconds showed the expected cues. Fullscreen and closing the player worked. The form kept the partially entered identifier. Blocking the local video produced the playback alert and sign-in remained usable. |
| Downloads | Full HD on desktop and the smaller 720p file on phone matched the packaged files byte for byte. The browser separately decoded the smaller file. |
| Accounts | The existing test registered isolated fictional accounts, saved and reloaded a profile, signed out, completed fixture recovery, reopened the same account, and checked unsaved changes when switching between personal and workspace profiles. |
| Session data | Sampled login responses returned only success. Session responses carried module settings, current user ID, display name and role, plus authorized workspace IDs and labels. The test User saw one workspace and Manager two. The browser reported an HTTP-only session cookie with strict same-site handling. It was gone after sign-out. Reload returned to sign-in. |
| Browser controls | The sampled entry page supplied a content security policy prohibiting embedding, frame denial, content-type sniffing protection and a strict-origin referrer policy. Sampled login, session and logout responses instructed browsers not to store them. Actual secure transport and proxy behavior require a separate hosted check. |
| Help and training | In this fixture, 41 lessons appeared for the User and 43 for the Manager. The catalog varies with enabled modules. Both displays played the introductory training in light mode, a second lesson in dark mode and the public movie in dark mode after sign-out. Captions loaded, changing playback speed to 1.25× worked and a chapter jump kept playback paused. |
| Context help | Existing checks compared written guidance with its source for three roles, checked search and navigation, preserved an unfinished form, exercised keyboard focus, Escape and touch dismissal, and verified contextual video help opened paused. |
| Device preferences | The User pinned Help. A Manager using the same browser saw the shared dark theme and an unpinned Help page. Returning as the User restored the pin. At the sampled points, local storage contained only expected theme or preference key categories and tab storage was empty. |
| Training files | The catalog covered 46 lessons with nonempty movies, posters and caption files. All 191 chapter positions were ordered and in range. All 2,385 caption time ranges fit the catalog durations with a 0.25-second end tolerance. |

The added walkthrough used a 1440 × 900 desktop and a 390 × 844 touch viewport. Public movie controls were also checked in light mode. The contextual help check included 1360 × 780 and 360 × 780 layouts. These are browser simulations. Native phone behavior, independent accessibility testing, narration quality and complete playback of every lesson remain outside this sample.

## Storage and publication decisions

- **Keep display settings distinct from operational records.** The source uses a device-wide theme and account-specific preference keys. Favorites and several other choices include workspace scope. Session state and directory history are cleared from the active interface on sign-out. Device preferences can remain.
- **Use personal browser profiles on shared devices.** Saved report names and filters, optional unfinished route references, and explicitly remembered email text and signatures can persist locally. The annual planner uses tab storage for a pending attempt and its settings. The import workflow retains attempt identifiers for recovery. The short Help walkthrough does not exercise every storage path. Avoid putting private details into a reusable template.
- **Review media before publishing.** The interface filters training choices, while the build packages the lesson recordings, posters and captions alongside public assets. Confirm that future media, screenshots and captions contain only approved examples. Decide whether future staff-only lessons need a separate authenticated delivery path.

## Repeating the checks

Use an isolated source copy with the project's API and test dependencies, PostgreSQL tools, the built React directory, Playwright and a local Chromium binary with H.264 support. Keep external traffic disabled. Set the existing fixture variables `FIELD_PLANNER_DISPOSABLE_POSTGRES=1`, `FIELD_PLANNER_BROWSER_DIST` and `FILM_CHROME` in that copy. Leave other database configuration unset. The supplemental checks live in `tests/test_public_training.py` and `tests/browser/public_training.cjs`.

```sh
python3 -m pytest -q tests/test_public_training.py \
  tests/test_react_api_postgres.py::test_public_showcase_browser \
  tests/test_react_api_postgres.py::test_guide_browser \
  tests/test_react_api_postgres.py::test_context_help_browser \
  tests/test_react_api_postgres.py::test_profile_security_browser
```

The four existing cases may overlap a wider project test run. Count each test once. These are controlled functional observations and source review. They do not certify production security.
