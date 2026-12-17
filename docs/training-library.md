# Field Planner training library

Open **Help & How To** and choose a lesson. Search by title, chapter, level or video number. Use **Help on this page** for the current workflow. Each player loads on demand and includes English captions, chapter buttons and playback speed. Reporting and manager sections link to written guidance. Access follows existing workspace permissions and module availability.

Lesson numbers stay stable across releases. The original recordings and scripts remain in Git at 8850b60. Use the [current production guide](../scripts/training/README.md) to reproduce the revised lessons.

The duration shown is the player clock rounded down to the displayed second. Sizes use decimal megabytes. Each chapter starts at the listed time.

## Getting Started

| Lesson | Length | MB | Captions | Chapters |
|---|---:|---:|---:|---|
| [01 · Getting Started with Field Planner](../prototype/public/training/setup.mp4) | 3:32 | 10.68 | [71](../prototype/public/training/setup.vtt) | 0:00 Find the next task · 0:34 Bring in your stores · 1:06 Add your employee · 1:52 Assign the work · 2:25 Create and publish |

## Standard Operations

| Lesson | Length | MB | Captions | Chapters |
|---|---:|---:|---:|---|
| [02 · Importing and Managing Stores](../prototype/public/training/02.mp4) | 1:57 | 4.50 | [36](../prototype/public/training/02.vtt) | 0:00 Prepare your workbook · 0:31 Check and import · 1:24 Find and edit a store |
| [03 · Adding and Managing Employees](../prototype/public/training/03.mp4) | 1:51 | 4.10 | [35](../prototype/public/training/03.vtt) | 0:00 Add a technician · 0:46 Set a starting point · 1:19 Set up a team |
| [04 · Assigning Stores to Technicians](../prototype/public/training/04.mp4) | 1:46 | 7.07 | [34](../prototype/public/training/04.vtt) | 0:00 Choose the right layer · 0:35 Assign one store · 1:05 Assign a group |
| [06 · Creating Your First PMT Schedule](../prototype/public/training/06.mp4) | 2:31 | 7.38 | [51](../prototype/public/training/06.vtt) | 0:00 Choose the months · 0:35 Check capacity · 1:05 Review the recommendation · 1:58 Publish and find the result |
| [07 · Brand Enhancement and BET Scheduling](../prototype/public/training/07.mp4) | 1:54 | 5.51 | [36](../prototype/public/training/07.vtt) | 0:00 Choose the team · 0:30 Check the week · 1:07 Review the proposed stops · 1:30 Publish and share |
| [08 · Calibration Scheduling](../prototype/public/training/08.mp4) | 1:48 | 4.85 | [30](../prototype/public/training/08.vtt) | 0:00 Check the service area · 0:24 Plan the work · 0:54 Check the route · 1:21 Publish and distribute |
| [09 · Viewing and Downloading Published Schedules](../prototype/public/training/09.mp4) | 1:45 | 4.90 | [32](../prototype/public/training/09.vtt) | 0:00 Find the right schedule · 0:43 Download a team workbook · 1:01 Send one technician a schedule · 1:27 Create the full team PDF |
| [10 · Schedule Reconciliation](../prototype/public/training/10.mp4) | 3:07 | 10.10 | [54](../prototype/public/training/10.vtt) | 0:00 Check the evidence · 0:41 Review a technician · 1:29 Compare assignments · 2:16 Apply a verified repair |
| [11 · Managing Carryover and Backlog](../prototype/public/training/11.mp4) | 2:37 | 8.62 | [46](../prototype/public/training/11.vtt) | 0:00 Verify unfinished work · 0:53 Check cancellation history · 1:15 Decide what deserves priority · 1:55 Update the future route |

## Advanced Operations

| Lesson | Length | MB | Captions | Chapters |
|---|---:|---:|---:|---|
| [12 · Advanced Store Management](../prototype/public/training/12.mp4) | 2:57 | 8.30 | [57](../prototype/public/training/12.vtt) | 0:00 Investigate a workbook · 1:00 Protect existing records · 1:41 Correct a location · 2:33 Filter and export |
| [13 · Advanced Employee and Team Management](../prototype/public/training/13.mp4) | 2:48 | 6.82 | [45](../prototype/public/training/13.vtt) | 0:00 Profile and roster tools · 1:33 Manage team membership · 1:59 Review a departure |
| [14 · Advanced Maps and Territory Management](../prototype/public/training/14.mp4) | 2:53 | 13.47 | [47](../prototype/public/training/14.vtt) | 0:00 Inspect the map · 0:49 Select precisely · 1:32 Rebuild and inspect boundaries · 2:30 Preview an assignment workbook |
| [05 · Territory Scenario Planning](../prototype/public/training/05.mp4) | 3:12 | 10.69 | [54](../prototype/public/training/05.vtt) | 0:00 Create a proposal · 0:40 Model a new hire · 1:32 Compare alternatives · 2:13 Resolve and publish |
| [15 · Advanced PMT Scheduling](../prototype/public/training/15.mp4) | 2:52 | 8.15 | [49](../prototype/public/training/15.vtt) | 0:00 Set scheduling rules · 0:47 Compare route methods · 1:22 Test release and capacity · 2:11 Review draft changes |
| [16 · Custom PMT Routes and Route Reversal](../prototype/public/training/16.mp4) | 2:22 | 9.24 | [45](../prototype/public/training/16.vtt) | 0:00 Start with a recommendation · 0:32 Reverse and restore · 1:05 Build a custom sequence · 1:54 Publish the selected route |
| [17 · Advanced Published Schedules and Exports](../prototype/public/training/17.mp4) | 2:16 | 6.33 | [39](../prototype/public/training/17.vtt) | 0:00 Check the current run · 0:31 Revise a published visit · 1:07 Compare history · 1:31 Configure exports |

**17 of 17** revised recordings verified · 130.70 MB of revised MP4 files.

## Verification and limits

Each accepted lesson uses the working React client, an isolated fictional workspace and embedded American English Kokoro Heart narration. The checks compare decoded audio with the timed source, match caption text to the script and inspect a frame from every demonstration. Browser checks cover chapter seeks, track loading, duration, playback controls, range requests and playback to the end on desktop and emulated touch. These checks do not cover every physical phone or replace feedback from a new employee.

The PMT scheduler defaults to a monthly list. Choose a dated mode in Advanced scheduling options to plan specific workdays. Saved valid technician targets apply by default. Editing the common target switches off that preference in the current draft. Store imports can flag uncertain matches even with familiar headings. Verify the preview. Schedule reconciliation checks assignment changes, while Remaining work uses equipment evidence. A reporting gap cannot establish a missed visit.

Live geocoding, traffic conditions and future weather are outside the test fixture. The examples use fictional records. No training workflow requires access to production data.
