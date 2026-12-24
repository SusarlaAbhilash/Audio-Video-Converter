# StudioVoice 2

A private, single-owner film studio. Write or import a screenplay and it plans the shots, casts and
voices the characters, films them in 3D or 2D, mixes 5.1 sound, adds subtitles and delivers a
checked movie file.

**Screenplay → storyboard → cast → voices → shots → edit → sound → subtitles → master → library**

| Document | For |
|---|---|
| [docs/STATUS.md](docs/STATUS.md) | What works, how it was verified, what is limited or deferred |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Installing on one machine or on Google Cloud |
| [docs/DEPLOYMENT_PLAN.md](docs/DEPLOYMENT_PLAN.md) | What going live would create and cost, for approval |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Costs, limits, recovery, key rotation, rollback |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it is built and how to extend it |
| [docs/AUDIT.md](docs/AUDIT.md) | Audit of version 1, feature by feature |
| [docs/RESEARCH.md](docs/RESEARCH.md) | Technology choices, prices, licences, sources |

## Run it locally

Needs Python 3.13 exactly, Node 22, FFmpeg.

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python tools/fetch_models.py                       # built-in voices, 340 MB
npm --prefix web ci && npm --prefix web run build

export STUDIOVOICE_OWNER_EMAIL=you@example.com
export STUDIOVOICE_ADMIN_PASSWORD_HASH="$(python tools/generate_password_hash.py)"
export STUDIOVOICE_SESSION_SECRET="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
export STUDIOVOICE_COOKIE_SECURE=false             # localhost only

uvicorn studiovoice.api.app:app --port 8080        # terminal 1
python -m studiovoice.worker                       # terminal 2
```

Open http://localhost:8080 and choose **Open the sample film**.

## Use clips from Gemini, another app or a phone

StudioVoice can finish a film whose pictures were made elsewhere, at no cost for the picture.

1. Create the storyboard, then make a clip for a shot in the other app and download it.
2. On **Storyboard** or **Edit**, select the shot and press **Import clip** (MP4, MOV, WebM or MKV, up to 60 seconds).
3. Choose the sound. **The clip's own sound** suits a person talking on screen: the line is not recorded again.
   **StudioVoice voices** plays the clip silently, best when nobody's lips can be seen.
4. If someone talks in the clip, check **Speaking starts** and **ends**. Subtitles use these times.

Imported shots can be mixed with 3D, 2D and AI Cinema shots in one film. They need no renderer and no paid key.

## Tests

```bash
ruff check studiovoice tests tools
python -m pytest                 # includes real encodes, real Blender frames and a 92-scene film
npm --prefix web run build       # type-checks the web app
```
