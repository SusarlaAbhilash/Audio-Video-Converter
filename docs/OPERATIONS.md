# Operations

## Daily checks

Settings in the app shows whether the worker is on, whether it has a GPU, minutes used today and AI
spending. `GET /api/health` is for uptime monitors. Logs are one JSON object per line; API errors
show the owner a reference number that appears in the log.

## Cost control

- Rendering stops at `STUDIOVOICE_DAILY_RENDER_MINUTES` and resumes the next day. On Cloud Run, start
  any film or press **Continue from here** to wake the worker again the next day.
- AI Cinema is refused before it starts if the film would pass the monthly limit.
- The Master page estimates time and cost first, calibrated from this server's finished shots.
- Keep a billing budget alert in Google Cloud as well. These limits cover StudioVoice only.

Choose the cheapest setting that answers your question: storyboard frames, then a still, then the 2D
look, then Draft, then Standard. Final uses four times the samples of Standard.

## When something stops

| What you see | What to do |
|---|---|
| “Waiting for the renderer” | Start the worker. Locally: `python -m studiovoice.worker` |
| A job says “Stopped” | Read the message, fix the cause, press **Continue from here**. Finished shots are kept |
| “Blender ran out of memory” | Lower the resolution or give the worker more memory |
| Quality report “Needs attention” | Open it: the failed row shows wanted and measured values |
| Worker machine died | Nothing. Another worker takes over when the lease expires (2 minutes) |

## Keys and passwords

- **Owner password:** `python tools/generate_password_hash.py | gcloud secrets versions add studiovoice-admin-password-hash --data-file=-`, then deploy a new revision.
- **Session secret:** adding a new version signs out every device **and makes saved provider keys
  unreadable**. Paste the Sarvam and AI keys again in Settings.

## Backup and rollback

- One machine: stop the containers and copy the `data` volume.
- Google Cloud: schedule a Firestore export and turn on object versioning for the bucket.
- Rollback: `gcloud run services update-traffic studiovoice-v2 --to-revisions=OLD=100`, and redeploy the
  worker job with the previous image tag. Version 1 remains untouched throughout.
- Storage used by old cached shots is under `cache/`. It is safe to delete when no job is running; shots
  are simply rendered again when needed.
