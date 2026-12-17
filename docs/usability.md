# Simplification and training checklist

## Baseline before implementation

Clean branch field-planner-2.0 and origin at 8850b60867859068e420f1caccc0137503c29d02, verified local checkpoint checkpoint/usability-8850b60. Preserve this version of scripts/training and all eleven masters. Use the existing disposable Postgres browser fixture only. The original studio uses Playwright, a Chromium compositor stream, Piper, timed PCM, H.264/AAC, WebVTT and a metadata-driven player. Pause capture until verification.

Replayed Lake District browser actions without capture at 1280 × 640. Counts below include controls throughout main, even below the fold. They measure visible DOM controls at a specific point, not how many clicks are required. Action comparisons count a click, field entry, file selection or dropdown choice once, excluding scrolling, waits, checks and authentication. The examples start on the specified page and use valid defaults unless noted.

| Workflow | Before | Finding and planned change |
|---|---|---|
| Setup | Eight steps plus service choice | Service choice and guide position compete with actual readiness. Lead with four direct actions using selected-service data. Retain detailed help, exit and resume. |
| Stores | 4 actions to open, choose, scan, import. Clean preview with 34 inputs/selects, 2706 px page | Two upload entrances, mapping opens for absent optional ownership fields, replacement before file. Scan on file choice, show exceptions and keep confirmation. |
| Employees | 4 actions for add, first, last, save with default role. New form 22 inputs/selects | Truck and contact fields compete with routing. Keep role-dependent fields, collapse optional data. Existing folding and cancellation protect edits. |
| Assignments | 5 actions for marker, selection, recipient, preview, confirm. PMT map 37 buttons, 1940 px | Workbooks and boundary tools separate selection from recipient. Move review beside selection. Keep preview and confirmation. Scenario copy replay encountered a transient detached element, check independently. |
| PMT | Change two months, generate, jump to review, review new cycle, confirm, publish. 7 actions. Setup with 16 buttons and 13 inputs/selects | The lesson also cycles through five route choices and a manual rebuild. Those choices are optional. Isolate scheduling rules, move focus on generation and expose monthly targets. |
| BET | Team, first and last dates, generate, confirm, publish with defaults. 18 inputs/selects after choosing team | Keep daily limit and weather risks. Separate manual routing and exclusions. |
| Calibration | Technician, start, custom period, end, generate, confirm and publish | Keep technician and dates first. Summarize routing and workdays. |
| Published schedules | PMT scheduler to published runs in one transition. Full team PDF takes build then download | Stacked exports, route edits and comparisons. Put standard downloads first. Keep version checks. |
| Reconciliation | Select run, scope and scan before selecting repairs | Distinguish reporting evidence from assignment conflict repair. Keep explicit review before applying. |
| Carryover | Choose technician and evidence, review priority, then preview future route | Separate work orders from stores and avoid automatic rescheduling. |

Dashboard already supports dismissal. Keep it and simplify the next action. Attendance exports compete with availability. Weather already explains missing forecasts. Equipment, work order analytics and GPS have interdependent scopes and diagnostics. Preserve evidence and defer redesign of those filters. Reports already separates findings and details. Manager scope, account controls and destructive settings should retain explicit selection and safeguards. Help needs level separation and refreshed task links.

## Resume in order

- [x] Checkpoint, production system inventory and baseline review
- [x] Setup, directories, maps
- [x] Scheduling, publication, exports, reconciliation and backlog
- [x] Empty workspace, over 400 stores, advanced journeys and regressions
- [x] Written guidance and scripts
- [x] Compare narration samples before capture
- [x] Verify and register replacements individually, retain existing assets until verified
- [x] Production build, desktop and mobile playback, regression results, parity and branch sync

The empty setup and scenario regression tests both passed on the baseline. The calibration date form had 14 inputs/selects, the carryover priority apply view 25 and the conflict comparison 17. The measured paths include advanced tools exercised for regression coverage.

### Revised journeys

On the same Chromium viewport the clean store preview fell from 34 inputs/selects to 6, employee creation from 22 to 17, the PMT assignment map from 37 buttons to 27, PMT generation from 13 inputs/selects to 4, BET from 18 to 7 and Calibration from 14 to 5. The store detector actually flags some optional assignment columns and coordinates as uncertain even with literal headers. Preserve that warning and show detection results, with manual overrides one disclosure away. These are screen counts, not speed claims.

- [x] Four-step setup, one import entrance, automatic preview, optional employee details, selected-store review before territory controls.
- [x] PMT, BET, Calibration, publication, on-demand PMT exports, history and evidence guidance. Auto-focus saves the review jump (7 to 6 actions). Import drops from 4 actions to 3. Employee entry, map confirmation, service publication and PDF checks keep their safety steps. PMT uses valid saved targets by default and shows effective values. Uncheck to use the common target. No scheduling algorithm or schema changes.
- [x] Disposable empty and 426-store journeys passed through export. The first added Maya Reed and assigned mapped stores. The second scanned an existing six-store list, saved an employee edit, reassigned one store and published. Neither opened advanced tools.
- [x] All ten revised browser replays passed, including bulk boundaries, planning isolation, rollback, reverse and custom routes, edits, specialist exports, reporting imports, repair and carryover. A route disclosure initially closed after applying a reversal. Fixed and replayed. Reran the detached scenario control with a stable locator and repeated reconciliation against a fixed build.

### Verification checkpoint

The targeted data and permissions suite passed 91 tests. Sixteen selected browser cases passed across runs after updating disclosure navigation and fixing roster visibility on return and the default target interaction. They covered setup, store and employee imports, employee lifecycle, navigation, global and hybrid controls, all disabled, scenarios, carryover review, PMT lifecycle and route sequences, BET, Calibration, full-team exports and reconciliation. The route sequence test exercises March and April with two stops per month, draft persistence and marker filtering. The initial run revealed that saved targets could override an explicit change to the default. Editing that field now visibly switches off saved targets in this draft. The production build passed with Vite's existing chunk size advisory.

Audio audition used the same brief script across Piper Lessac and Kokoro af_heart, af_bella and am_michael. The original took 11.6 seconds, Heart 12.3, Bella 12.2 and Michael 13.1 at the comparison settings. Local speech recognition recovered Field Planner, PMT, BET and CODO on Heart. The abbreviation ASM was ambiguous on the new voices, so say area service manager. Use Heart at 0.93 speed with short sentences and level matching. These measurements and recognition checks do not replace listener feedback on voice preference.

## Final review

The [course catalog](training-library.md) includes all 17 replacements with runtime, file size, captions and chapter starts. The original eleven remain available at 8850b60. Training checkpoints 495d72c, 5ff97e5, a4256ae and 1d10db1 follow the setup and scheduling changes at c5ab4eb and ca7e187.

- The complete library passed at 1440 and 390 pixels. Chrome also played every file from the beginning to the end at accelerated speed. Across 761 timed captions the minimum correlation between the decoded audio and timed source exceeded 0.994. Checked script text, chapter order, decoded demonstration frames and speech recognition samples from each file. Speech recognition sometimes misheard names and abbreviations. Human feedback on voice and pace remains valuable.
- A further 12 browser cases covered import handoff, conflict choice, transfer preview, monthly editing, rotation, staged reviews for three roles, schedule import, service layers, Brand Enhancement drafts and store territories. Ten passed together. The handoff exceeded the eight-second sheet wait under load and passed separately at all three roles. The territory test now opens the advanced panel after each reload and passed across roles.
- Four more browser cases passed for written Help, hybrid directories, map appearance and keyboard navigation. The fifth found the unavailable mapping alert hidden inside advanced tools. Moved storage notices above the disclosure, rebuilt and passed the unavailable mapping test including import. No production data was used.
- For a repeat check use the [studio and journey instructions](../scripts/training/README.md). Keep the tested build fixed while a browser session is open. Verify the deployed environment separately if deployment is authorized.

### Remaining usability questions

Ask a first-time manager to find the technician release list and explain how changing the common target affects saved targets. The release controls remain in technician rows, and the advanced PMT summary still contains several routing settings. A workbook with uncertain headings requires review. Keep the evidence and confirmation steps even where they add a click. Future reporting work could group diagnostic filters below the scope selection in Equipment, Work Order Analytics and GPS. Keep the workspace and date visible while browsing results. Reporting and manager training have written guides pending separate video work.

### Follow-up comparison with the original client

Built the client at 8850b60 and the revised client independently and served them against the same disposable Lake District workspace. Five assigned stores, a saved monthly target of three and the recommended route produced the same results. The older form needed one additional action to select saved targets. The revised form used them automatically. With January and February selected, all five stops fit. With January alone, three fit and two remained unscheduled. The requests, draft rows, routes, targets, conflicts and unscheduled records matched in both cases. The [repeatable comparison](../scripts/training/equivalence.py) exercises the original and revised clients against the same scheduling engine.

The automatic service suggestion in the four-step guide had also replaced the dashboard service picker for managers with multiple active services. The dashboard now offers the enabled service choices when several services are in use and no guide preference is saved. A saved choice restores the direct shortcut. The guide can still suggest a service independently.
