#!/usr/bin/env bash
# Deploys StudioVoice 2 NEXT TO the existing service. It creates only resources whose names contain
# "studiovoice-v2" and never changes, stops or deletes anything that already exists.
#   PLAN=1 ./deploy/gcp/deploy.sh      prints every command without running it
#   GPU=l4 ./deploy/gcp/deploy.sh      worker on an L4 GPU instead of CPU (costs money only while rendering)
#   HASH_VERSION=2 SECRET_VERSION=2    pin the secret versions; otherwise the newest enabled ones are looked up and pinned
set -euo pipefail
: "${GCP_PROJECT_ID:?}" "${STUDIOVOICE_GCS_BUCKET:?}" "${STUDIOVOICE_OWNER_EMAIL:?}"
REGION=${GCP_REGION:-asia-south1}; GPU=${GPU:-none}; WORKER_REGION=${WORKER_REGION:-$([ "$GPU" = l4 ] && echo asia-southeast1 || echo "$REGION")}
API=studiovoice-v2; JOB=studiovoice-v2-worker; SA=studiovoice-v2@$GCP_PROJECT_ID.iam.gserviceaccount.com; TAG=$(git rev-parse --short=12 HEAD); REPO=$REGION-docker.pkg.dev/$GCP_PROJECT_ID/studiovoice
G="gcloud --project=$GCP_PROJECT_ID --quiet"
run() { printf '+ %s\n' "$*"; [ -n "${PLAN:-}" ] || "$@"; }
DAILY_MINUTES=${DAILY_MINUTES:-$([ "$GPU" = l4 ] && echo 120 || echo 240)}     # keeps 72 days of maximum use inside the Rs 26,000 budget
newest() { if [ -n "${PLAN:-}" ]; then echo NEWEST; else $G secrets versions list "$1" --filter=state=ENABLED --sort-by=~createTime --limit=1 --format='value(name.basename())'; fi; }
[ -z "$(git status --porcelain)" ] || { echo "Commit your changes first: images are tagged with the commit."; exit 1; }

run $G iam service-accounts create studiovoice-v2 --display-name="StudioVoice 2" || echo "(service account exists)"
run $G projects add-iam-policy-binding "$GCP_PROJECT_ID" --member="serviceAccount:$SA" --role=roles/datastore.user --condition=None
run $G storage buckets add-iam-policy-binding "gs://$STUDIOVOICE_GCS_BUCKET" --member="serviceAccount:$SA" --role=roles/storage.objectAdmin
run $G iam service-accounts add-iam-policy-binding "$SA" --member="serviceAccount:$SA" --role=roles/iam.serviceAccountTokenCreator
for s in studiovoice-admin-password-hash studiovoice-session-secret; do run $G secrets add-iam-policy-binding "$s" --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor; done
for t in api worker; do
  cat > /tmp/sv2-$t.yaml <<Y
steps: [{ name: gcr.io/cloud-builders/docker, args: [build, --target, $t, -t, $REPO/v2-$t:$TAG, .] }]
images: [$REPO/v2-$t:$TAG]
options: { machineType: E2_HIGHCPU_8, diskSizeGb: 100 }
timeout: 3600s
Y
  run $G builds submit --region="$REGION" --config=/tmp/sv2-$t.yaml .
done
HASH_VERSION=${HASH_VERSION:-$(newest studiovoice-admin-password-hash)}; SECRET_VERSION=${SECRET_VERSION:-$(newest studiovoice-session-secret)}
[ -n "$HASH_VERSION" ] && [ -n "$SECRET_VERSION" ] || { echo "No enabled secret version found."; exit 1; }
ENVV="STUDIOVOICE_DATABASE_BACKEND=firestore,STUDIOVOICE_GCS_BUCKET=$STUDIOVOICE_GCS_BUCKET,GOOGLE_CLOUD_PROJECT=$GCP_PROJECT_ID,STUDIOVOICE_OWNER_EMAIL=$STUDIOVOICE_OWNER_EMAIL,STUDIOVOICE_DATA_DIR=/tmp/studiovoice"
SEC="STUDIOVOICE_ADMIN_PASSWORD_HASH=studiovoice-admin-password-hash:$HASH_VERSION,STUDIOVOICE_SESSION_SECRET=studiovoice-session-secret:$SECRET_VERSION"
if [ "$GPU" = l4 ]; then HW=(--gpu=1 --gpu-type=nvidia-l4 --no-gpu-zonal-redundancy --cpu=4 --memory=16Gi); DEV=OPTIX; else HW=(--cpu=8 --memory=16Gi); DEV=CPU; fi
run $G run jobs deploy $JOB --region="$WORKER_REGION" --image="$REPO/v2-worker:$TAG" --service-account="$SA" --tasks=1 --max-retries=1 --task-timeout=4h "${HW[@]}" --set-env-vars="$ENVV,STUDIOVOICE_CYCLES_DEVICE=$DEV,STUDIOVOICE_DAILY_RENDER_MINUTES=$DAILY_MINUTES" --set-secrets="$SEC" --command=python --args=-m,studiovoice.worker,--idle-exit,90
run $G run jobs add-iam-policy-binding $JOB --region="$WORKER_REGION" --member="serviceAccount:$SA" --role=roles/run.invoker
run $G run deploy $API --region="$REGION" --image="$REPO/v2-api:$TAG" --service-account="$SA" --allow-unauthenticated --cpu=2 --memory=4Gi --concurrency=40 --min-instances=0 --max-instances=2 --timeout=900 --set-env-vars="$ENVV,STUDIOVOICE_WORKER_JOB=projects/$GCP_PROJECT_ID/locations/$WORKER_REGION/jobs/$JOB" --set-secrets="$SEC"
[ -n "${PLAN:-}" ] || $G run services describe $API --region="$REGION" --format='value(status.url)'
