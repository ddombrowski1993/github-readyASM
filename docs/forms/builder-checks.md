# Builder and collection checks

## Editing in Chromium

A local Playwright exercise mounted the React builder with a controlled document, the application stylesheet and Forms styles. It opened the landscaping template, switched to Tree, expanded the irrigation question, added descendants, duplicated a branch and used Undo and Redo. A separate blank survey reached five nested follow-ups by choosing answers on the cards. The test duplicated and removed the innermost branch and exposed its condition editor. Desktop and mobile screenshots were inspected. The 980 px light and 320 px light and dark views had no document-level horizontal overflow. This exercise used the component in isolation, with a simulated viewport and no network.

### Repeatable responsiveness check

Run `node tests/browser/forms-perf.cjs` from the worktree with the prototype dependencies installed and Playwright plus its Chromium browser available to Node. The [benchmark](../../tests/browser/forms-perf.cjs) bundles the production React builder and styles in memory with esbuild. It opens one headless browser page, blocks outgoing requests and leaves both the development bundle and database untouched. A build warning about the lazy training catalog's Vite-specific `import.meta.glob` is expected in the standalone bundler. The benchmark does not enter lesson selection.

The measured run used Node 18.19.1 and Chromium 134.0.6998.35 at 1240 × 840 on the same eight-logical-processor development machine as the [service workload](scale.md). After a two-question warm-up, the benchmark opened one document for each combination of size and shape. Each had a single section of required Yes / No questions. In a chain, every question after the first depends on Yes to the preceding question.

Each row shows **milliseconds**. Open is a single mount of the already-generated questionnaire. Selection and editing report the median of five separate cards. Tree reports the median of three switches from List to Tree. The script captures native browser click and input events and stops at the animation frame following the first frame with the expected committed change. It checks card counts, active selection, a single-character edit on each selected card, retention of those edits across views and the number of parent relationships.

| Questions | Structure | Open | Select | Edit | Switch to Tree |
|---:|---|---:|---:|---:|---:|
| 5 | Independent | 67.3 | 19.6 | 24.3 | 25.5 |
| 25 | Independent | 44.0 | 21.5 | 21.6 | 35.4 |
| 100 | Independent | 133.8 | 34.2 | 27.8 | 49.4 |
| 200 | Independent | 154.0 | 45.0 | 23.3 | 131.0 |
| 5 | Chain | 44.7 | 39.1 | 21.4 | 39.4 |
| 25 | Chain | 99.8 | 52.8 | 20.1 | 60.2 |
| 100 | Chain | 249.7 | 67.4 | 31.1 | 99.0 |
| 200 | Chain | 423.7 | 83.4 | 39.5 | 394.5 |

### Offscreen card rendering

The preceding table shows the initial run. The slowest interaction was switching to Tree on a 200-level chain, which took 276.7, 394.5 and 746.7 ms. The revised builder uses browser-managed deferred rendering for unselected cards once a form reaches 50 questions. Cards remain in the document for keyboard navigation and search. The selected editor always renders immediately. Browsers without this CSS capability continue rendering all the cards.

The same benchmark produced the following local measurements in milliseconds **after the change**.

| Questions | Structure | Open | Select | Edit | Switch to Tree |
|---:|---|---:|---:|---:|---:|
| 5 | Independent | 43.4 | 41.3 | 24.5 | 55.6 |
| 25 | Independent | 50.5 | 67.1 | 21.7 | 55.6 |
| 100 | Independent | 116.9 | 41.6 | 26.8 | 51.2 |
| 200 | Independent | 259.5 | 54.7 | 34.9 | 72.4 |
| 5 | Chain | 48.9 | 29.9 | 26.0 | 35.0 |
| 25 | Chain | 57.6 | 37.5 | 14.9 | 51.3 |
| 100 | Chain | 163.5 | 61.7 | 27.6 | 78.7 |
| 200 | Chain | 209.0 | 75.4 | 46.3 | 144.2 |

In this follow-up, the three 200-level Tree switches took 130.1, 144.2 and 161.7 ms. The median dropped from 394.5 to 144.2 ms. Deep-chain loading and selection also improved, while editing took longer. Independent 200-question opening was slower even though its median Tree switch time fell from 131.0 to 72.4 ms. Other suites ran concurrently. The host one-minute load average was 10.61 after the initial run and 17.36 after the follow-up. The unchanged short forms also showed considerable variation. These small samples cannot isolate the effect of host load. They exclude automated scrolling, request latency, login, bundle download, autosave and the application shell. They do not predict phone or hosted performance.

The focused interaction check passed on the updated builder. Run `node tests/browser/forms-perf.cjs --tree-only` for this check alone. On a 200-level chain, Chromium selected the initially offscreen 100th question with the keyboard, edited it, collapsed and expanded the branch, focused on its 101 cards, searched for the last question, then returned to the full list with the edit intact.

Run `node tests/forms_builder.mjs` to check branch duplication, scoped option references, deletion and reorder safeguards and template isolation. Three checks passed. Each of the nine built-in starter documents also passed Python publication validation in a separate local check. The official turnover instrument remains in its original module.

## Authenticated and account-free invitations

With disposable PostgreSQL enabled and external URLs unset, run `python3 -m pytest -q tests/test_forms_links.py`. The suite uses local socket-only clusters and fictional users. The independent QR check requires the optional test package `zxing-cpp`. Version 3.2.3 decoded the generated PNG to the exact invitation URL. No production dependency or network service is needed for QR generation.

All six checks passed together in 81.13 seconds, including local fixture initialization and teardown. The exercises covered the following behavior.

- Sign-in alone opened an authenticated invitation. The selected-participant invitation required explicit response permission, and removing that grant stopped a pending submission.
- Closing stopped collection, reopening resumed the draft, expiry blocked further actions, and disabling account-free collection revoked prior guest links even after re-enabling it. A signed-in invitation remained available.
- The guest view omitted directory suggestions, the invitation label, grading keys and private feedback. Required identity fields rejected omissions or malformed email. Such details are self-reported.
- A failed inspection required its photo. The owner could not download the guest’s unfinished photo. Switching to Pass before submission removed it from the active record and attachment store.
- The automated-entry trap rejected a populated hidden field at the API. Twenty identical submission attempts returned one receipt and one submitted record. The next request received HTTP 429 in that application process.
- An independent reader decoded the generated QR code. The exercise did not involve an actual camera, a delivered email, Outlook, Teams or SMS.

The rate limiter uses local process memory. Public rollout still needs hosting-specific traffic controls. Guest limits are tied to browser storage and cannot establish unique human identity. Individual invitation labels track completion of an invitation, not who used it.

## Three browser identities

The separate Chromium workflow in `tests/test_forms_invite_browser.py` passed on loopback in 42.97 seconds. Three browser contexts used the built React application, a disposable PostgreSQL cluster and fictional accounts. Screenshots were inspected for clipping and horizontal overflow. The administrator's policy and coordinator account were set up through the local API.

1. An owner [shared a completed turnover survey](screens/handoff.png) with an authorized coordinator, then configured an [individual invitation](screens/invitation.png) for a separate survey with a required email address. The generated invitation draft contained the link and the QR download succeeded.
2. A separate account-free visitor at 375 px entered an email, selected No, answered the conditional question and submitted. The owner's invitation count and results each showed one submission.
3. The [restricted coordinator at 390 px](screens/portal-review.png) signed in, reviewed the original turnover survey including the note for question 50, downloaded both original Excel and PDF formats and signed out. Neither this context nor the guest context had the Field Planner sidebar or dashboard header.

The initial run waited for an exact label on a nested select. The corrected browser locator uses its accessible combobox role. No application rule or result assertion was relaxed.

## Close, replace, edit and revoke

The [private guest browser replay](../../tests/browser/forms_guest.cjs) checked continuation in the same tab and denial in another tab. Canceling a fresh start preserved the prior draft. Confirming it opened an empty response. Editing the new submission updated the existing record and retained the earlier snapshot. A separate recipient remained at review while the owner revoked that invitation. Submit and reload both returned unavailable, with no false confirmation. The final stored population contained a superseded draft, one submitted editable response and one incomplete revoked invitation.

The browser workflow also checked that the guest made only collection requests and that browser storage did not contain the fictional names and response text. Previously confirmed answers remain on the server. Guest continuation after losing the private session is deliberately limited. A shared device and tab can still expose information if left open.

## Recurring membership

A [separate Chromium workflow](../../tests/browser/forms_refresh.cjs) used a PMT group, explicitly excluded an employee who had no sign-in, issued two dates, replaced an associated account in the fixture and published a revision. The issuer reviewed and confirmed the proposed changes. Two tasks were retired, two created and the next preview identified zero additional changes. The active and retired snapshots retained version 1 and their two original dates. See [membership preview](screens/refresh.png). Missing-association exclusions require a fresh confirmation on later refreshes.

## Direct links and review

The integrated Chromium and WebKit replays opened an assignment link in another signed-in tab. The form opened without general navigation. The response appeared once in Results after the connection and acknowledgement test. A separate rooftop inspection exercised a review filter followed by a choice bar. Returning from the [filtered record](screens/drilldown.png) kept the review filter. Closing the Follow-Up editor created no record. [Explicit confirmation](screens/followup.png) produced one linked task. Reopening the submission displayed that same task. The service test also checked audit history, disabled modules and reviewer scope.
