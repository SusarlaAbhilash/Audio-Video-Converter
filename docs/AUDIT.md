# Audit of StudioVoice 1

Source audited: `SusarlaAbhilash/Audio-converter`, branch `feature/single-owner-auth`, commit `9b06c0f`.
Method: read the code, ran its test suite (188 passed, 1 skipped) and rendered frames from its 3D engine.

The tests passed, but they mostly check plumbing. None look at the picture, so they could not show
the main problem: the output was not watchable.

| Area | Verdict | Evidence |
|---|---|---|
| Sign-in, sessions, CSRF, throttling | Working | Tests pass; design kept in v2 |
| Screenplay import (TXT, MD, DOCX) | Partial | No Final Draft, Fountain or PDF, and no warnings when a line is ambiguous |
| Storyboard | Defective | Every shot has the same fixed length (5, 8 or 10 s) whatever the line. One close-up per 20 words, no coverage, no eyelines |
| 3D characters | Defective | Bodies are built from ellipsoids and hair is one flattened sphere. See `workers/conventional/blender_scene.py` |
| 3D animation | Defective | Five keyframes per shot, so a walk is one slow cycle and the feet slide |
| Lip-sync | Partial | Mouth shape comes from letters spread evenly over the shot, not from the recorded voice |
| 4K, 1440p and 1080p | Defective | Both conventional engines always render 720 lines; larger sizes were enlargements and nothing said so |
| Conventional dialogue | Missing | Conventional films had no speech unless a finished soundtrack was attached |
| 2D / 2.5D | Defective | One still image with a slow zoom. The scene heading and dialogue are printed on the picture |
| Telugu text in 2D | Defective | Uses DejaVu Sans, which has no Telugu letters |
| Expanded formats, 3D | Working in code | The camera gate changes with the format |
| Expanded formats, 2D | Missing | Refused, honestly |
| 60 FPS | Partial | Interpolated from 24 only |
| 5.1 mix, AC-3, WAV master | Working | Has a peak limiter, but no loudness target and no dialogue ducking |
| Ambience, Foley, score | Missing | Only files the owner uploaded |
| Subtitles, Sarvam translation | Working in code | Not testable without a key |
| Editing (order, trim, transitions, grade, titles) | Missing | |
| Stills export | Missing | |
| AI Cinema | Not runnable | Needs a GPU worker that was never deployed |
| Retry of unfinished shots | Working in code | |
| Tests for output quality | Missing | |

**Decision.** The security model, export matrix and honesty rules were worth keeping as designs. The
picture, storyboard, animation, sound and interface needed replacing, so version 2 is a new codebase
in this repository. Version 1 was not modified.
