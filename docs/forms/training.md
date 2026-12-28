# Forms & Assessments training verification

**Video 48** shows an inspector building the fictional Entrance check, connecting a follow-up to No, opening Tree and testing both branches in Preview. The [written field guide](guide.md) and sixteen searchable Help articles cover additional tasks. The original turnover workflow remains in Video 47.

- The existing [training pipeline](../../scripts/training/README.md) used its local Kokoro af_heart narration, English captions, three embedded chapter markers and the private disposable PostgreSQL fixture. Rehearsal and capture passed. No submissions, external invitations or published forms were required.
- The delivered [78-second recording](../../prototype/public/training/48.mp4) has 1920 × 1080 H.264 video, AAC narration and [21 caption intervals](../../prototype/public/training/48.vtt). The minimum waveform correlation across caption intervals was 0.9973. Offline speech recognition of each chapter opening matched the script. [Decoded sample frames](screens/lesson48-sheet.jpg) were visually inspected.
- The existing catalog verifier checked 48 recordings, 200 chapters and 2,460 caption intervals. All passed. Earlier media files are unchanged.
- Targeted [Chromium playback](../../scripts/training/playback.cjs) passed at [1,440 pixels](screens/help-1440.png) and [390 pixels](screens/help-390.png), including caption count, playback speed, chapter seeking, ending, byte ranges, contextual launch and full-screen playback. Desktop playback also ran from start to finish at accelerated speed. A separate fixture run checked User, Manager and Admin visibility and module controls.
- These checks used emulated viewports and fictional users. The targeted playback run covered the new lesson. Catalog verification of earlier media does not establish physical-device playback or human usability.

## Library and approval training

The [field guide](guide.md#keep-a-personal-form-private) and six added in-app Help articles cover personal creation, template and live sharing, collaboration and reporting permissions, official requests and review, version updates, locks and transfers. Lessons 47 and 48 continue to cover turnover and the builder. No video files or captions changed in the governance release.
