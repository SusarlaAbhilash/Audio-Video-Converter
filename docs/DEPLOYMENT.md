# Deployment

## One machine with Docker

Needs about 15 GB of disk for images, 8 GB of memory (16 GB for 1080p and above), and no GPU.

```bash
cp .env.example .env
python3 tools/generate_password_hash.py      # needs: pip install cryptography fastapi pydantic
# put the email, hash and session secret in .env
docker compose up -d --build
```

Open http://localhost:8080. To publish it, put an HTTPS proxy in front, set
`STUDIOVOICE_COOKIE_SECURE=true`, and keep port 8080 private.

**NVIDIA GPU:** install the NVIDIA container toolkit, give the worker the GPU in Compose, and set
`STUDIOVOICE_CYCLES_DEVICE=OPTIX`. The worker refuses to start a render if that device is missing, so it
can never quietly fall back to CPU.

## Google Cloud, beside the existing service

`deploy/gcp/deploy.sh` creates a **separate** Cloud Run service, `studiovoice-v2`, and an on-demand
worker job. It does not change `studiovoice-api`, the renderer VM, the Astra VM or any of the five
existing applications. It adds permissions for one new service account to the existing bucket and secrets.

```bash
gcloud auth login
export GCP_PROJECT_ID=signal-trade-2026
export STUDIOVOICE_GCS_BUCKET=studiovoice-media-signal-trade-2026-8f3d91
export STUDIOVOICE_OWNER_EMAIL=you@example.com

PLAN=1 ./deploy/gcp/deploy.sh        # read every command first
./deploy/gcp/deploy.sh               # CPU worker in Mumbai
GPU=l4 ./deploy/gcp/deploy.sh        # or an L4 GPU worker in Singapore
```

- Your current password keeps working: version 1 hashes are accepted.
- Nothing runs, or costs compute, until you start a job. The API then starts the worker, which exits
  after 90 idle seconds and is stopped at 4 hours.
- With the GPU worker in Singapore and the bucket in Mumbai, media crosses regions and is billed as
  network traffic. For large films, use a Singapore bucket.

Then test the live service from outside: `python tools/smoke_test.py https://ADDRESS you@example.com`.

**Two one-time checks**

1. Uploads over 24 MB go straight to the bucket. Allow your new address, keeping any existing rules:
   `gcloud storage buckets describe gs://$STUDIOVOICE_GCS_BUCKET --format="json(cors_config)"`, then add an
   entry for the service URL with methods `GET, HEAD, PUT` and header `Content-Type`.
2. Confirm that no lifecycle rule covers the prefix `studiovoice/v2/`.

**Long films.** A Cloud Run job keeps working files in memory. Use it for films up to roughly ten
minutes at 1080p. For longer ones, run the worker image on a VM with a disk:

```bash
docker run -d --restart unless-stopped -v /mnt/disks/studiovoice-work:/data --env-file worker.env \
  REGION-docker.pkg.dev/PROJECT/studiovoice/v2-worker:TAG
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `STUDIOVOICE_OWNER_EMAIL` | required | The only account |
| `STUDIOVOICE_ADMIN_PASSWORD_HASH` | required | From `tools/generate_password_hash.py` |
| `STUDIOVOICE_SESSION_SECRET` | required | 32+ random characters. Also encrypts saved provider keys |
| `STUDIOVOICE_COOKIE_SECURE` | `true` | `false` only for http://localhost |
| `STUDIOVOICE_SESSION_TTL_SECONDS` | 604800 | 1 hour to 30 days |
| `STUDIOVOICE_DATABASE_BACKEND` | `sqlite` | or `firestore` |
| `STUDIOVOICE_GCS_BUCKET` | empty | Set to store media in Cloud Storage |
| `STUDIOVOICE_DATA_DIR` | `./var` | Database, media and working files |
| `STUDIOVOICE_MODEL_DIR` | `./models` | Kokoro voices |
| `STUDIOVOICE_WORKER_JOB` | empty | Cloud Run job to start when there is work |
| `STUDIOVOICE_WORKER_POOLS` | `cpu,render,ai` | Split work across machines |
| `STUDIOVOICE_CYCLES_DEVICE` | `CPU` | `OPTIX` or `CUDA` |
| `STUDIOVOICE_DAILY_RENDER_MINUTES` | 240 | Rendering pauses at this limit until midnight UTC |
| `STUDIOVOICE_AI_MONTHLY_BUDGET_USD` | 0 | Default AI Cinema limit; 0 refuses paid jobs |
| `STUDIOVOICE_MAX_SHOTS` / `_MAX_UPLOAD_MB` | 1500 / 2048 | |
| `STUDIOVOICE_SHOT_TIMEOUT` | 21600 | Seconds before a stuck shot is stopped |
| `STUDIOVOICE_THREADS` | all | Blender threads |
