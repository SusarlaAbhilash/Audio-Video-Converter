# Architecture

```
Browser (React) ── HTTPS, session cookie + CSRF ──> API (FastAPI) ──> database + private storage
                                                                         ^            ^
                                            Worker (python -m studiovoice.worker) ────┘
                                              ├─ Blender, one isolated process per shot
                                              ├─ Speech: Kokoro, Sarvam, eSpeak
                                              └─ FFmpeg
```

The API never renders. Workers never accept requests. They share only the database and storage, so
either can stop without harming the other.

## Code map

| Path | Job |
|---|---|
| `studiovoice/screenplay/parser.py` | Text, Fountain, Final Draft, Word, PDF into elements, with warnings |
| `studiovoice/screenplay/director.py` | Scenes, coverage, blocking, character bible, keeping manual edits |
| `studiovoice/screenplay/catalog.py` | The shared vocabulary: sets, clips, emotions. The UI, director and renderer all read it |
| `studiovoice/blender/body.py` | Bodies, garments, hair, motion retargeting. NumPy only |
| `studiovoice/blender/human.py`, `shading.py` | Rig, skin, expressions, performance |
| `studiovoice/blender/sets.py` | 17 procedural locations |
| `studiovoice/blender/camera.py`, `camera_math.py` | Framing, moves, lighting, camera gates |
| `studiovoice/blender/render_shot.py` | One shot from a JSON file |
| `studiovoice/speech/` | Voices and phoneme alignment |
| `studiovoice/audio/` | Ambience, Foley, score, 5.1 mix, loudness |
| `studiovoice/engines/` | 3D/2D, 2.5D artwork, AI picture engines, and clips imported from other apps |
| `studiovoice/master/` | Export profiles, subtitles, encoding, quality control |
| `studiovoice/pipeline.py`, `worker.py` | Jobs, queue, caching, recovery |
| `studiovoice/store/` | SQLite or Firestore; disk or Cloud Storage |
| `studiovoice/api/` | HTTP API and sign-in |
| `web/src/` | The studio interface |

## How a film is made

1. **Snapshot.** Starting a job freezes the storyboard, cast and settings, so later edits cannot corrupt it.
2. **Speech.** Every line is recorded and its phonemes aligned.
3. **Plan.** Shot lengths come from the real recordings. Frame counts and times are fixed once, as integers.
4. **Shots.** One task per shot per screen format. A shot with an imported clip is converted, not rendered, and runs on the
   ordinary worker. If the clip keeps its own sound, its lines are skipped in step 2 and its sound joins the dialogue in step 5.
5. **Sound.** One task per stretch of scene, as separate dialogue, music and effects in 5.1.
6. **Subtitles.** One task per language.
7. **Master.** Per format: trim, transitions, grade, encode, loudness, mux, quality control.

## Reliability rules

- A task is claimed under a lease. If a worker dies, the lease expires and another takes over.
- Finishing a task is an atomic state change that counts once. Late or duplicate results are ignored.
- Speech, shots and translations are cached under a hash of everything that affects them. Retrying,
  re-editing or exporting another format repeats nothing already done.
- Unfinished shots keep their frames on the worker's disk and resume there.
- Failures retry three times with increasing waits. Mistakes the owner must fix fail at once, with instructions.

## Rules that keep the output honest

- Unsupported choices are refused, never silently replaced.
- Formats are filmed through different camera gates. Nothing is stretched, and no crop is called expanded.
- The quality report states the size actually rendered. Draft quality is labelled as enlarged.
- Letter-spacing is never applied to Indic text: it breaks conjuncts.

## Extending

- **Set:** add a builder in `sets.py`, list it in `BUILDERS`, describe it in `catalog.LOCATIONS`.
- **Movement:** add a CMU trial to `MOCAP` in `tools/build_assets.py`, run it, add the clip to `catalog.CLIPS`.
- **Voice engine:** add voices to `catalogue()` and a branch in `speak()` in `speech/voices.py`.
- **AI model:** add a row to `PROVIDERS` in `engines/ai.py`. A self-hosted server must accept the same
  JSON (`image_url` as a data URI, `prompt`, `duration`, `resolution`) with a bearer key and answer
  `{"video": {"url": ...}}`, or return `status_url` and `response_url` to poll.
- After changing anything visual, raise `VERSION` in `engines/blender3d.py` so cached shots are not reused.

## API

Open `/api/docs` on a running server for the live reference; `/api/openapi.json` is the schema. All routes
need the session cookie except health and sign-in. Requests that change something also need the
`X-CSRF-Token` header, equal to the `sv_csrf` cookie.

## Firestore layout

Collections are prefixed `sv2_` and stay separate from version 1: `projects`, `media`, `jobs`, `tasks`,
`cache`, `previews`, `settings`, `sessions`, `login_attempts`, `usage`, `stats`, `workers`, `incoming`.
Scripts, storyboards and snapshots are JSON files in storage under `studiovoice/v2/`, because a long
storyboard exceeds Firestore's 1 MB document limit.
