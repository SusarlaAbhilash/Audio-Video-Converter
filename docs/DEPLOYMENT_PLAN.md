# Deployment plan for approval

**Nothing here has been run.** Prices were checked on 24 December 2026, before tax, at ₹92.3 to the dollar.

## What would be created in `signal-trade-2026`

| New item | Purpose | Cost when idle |
|---|---|---|
| Service account `studiovoice-v2` | Identity for the new app only | None |
| Cloud Run service `studiovoice-v2`, Mumbai | The website. Scales to zero | None |
| Cloud Run job `studiovoice-v2-worker`, Mumbai | Makes films. Starts on demand, exits after 90 idle seconds | None |
| Two images in the existing `studiovoice` registry | The programs themselves | Roughly ₹50 a month |

It also **adds permissions** for that one account: the existing media bucket, Firestore, and the owner password and
session secrets. New records are named `sv2_…` and new files go under `studiovoice/v2/`.

**Not touched:** `studiovoice-api`, the renderer VM, the Astra VM, the five applications, networks, firewall
rules, and existing data. No virtual machine, public IP or NAT is created.

One thing to know: Firestore permission in Google Cloud covers the whole project, so the new account could technically
read other applications' records in the same database. The code only uses the `sv2_` collections. A separate Firestore
database would remove even that possibility.

## What it could cost

| | Processor worker (first step) | L4 GPU worker (later, optional) |
|---|---|---|
| Region | Mumbai | Singapore |
| Price while rendering | About ₹58 an hour | About ₹97 to ₹110 an hour |
| Daily limit set by the script | 4 hours | 2 hours |
| **Most it could cost in 72 days at that limit** | **About ₹16,900** | **About ₹15,900** |

- These are ceilings: they assume the limit is reached every day. An idle day costs nothing for computing.
- Google's monthly free allowance covers about the first 8 hours of the processor worker, if nothing else uses it.
- First build: about ₹60. Storage, downloads and website traffic are extra and small at one person's use.
- The daily limit counts shot rendering. Sound and mastering are extra and short beside it.
- **I cannot see how much of the ₹26,000 is already spent.** Check that first. Do not run both workers at their limits.

A one-minute Draft film would take roughly 1 to 3 hours on the processor worker, about ₹60 to ₹175. This is an
estimate from a two-core test machine. The first real shot will replace it with a measurement.

## Order of work

1. **Look only.** Confirm the credit left, the two secrets, the registry, the bucket's lifecycle rules, and that no
   `studiovoice-v2` item exists.
2. **Print the commands** with `PLAN=1 ./deploy/gcp/deploy.sh` and read them.
3. **Deploy** with the processor worker: `./deploy/gcp/deploy.sh`.
4. **Test** from outside: `python tools/smoke_test.py https://NEW-ADDRESS your@email`. It signs in, makes a storyboard,
   records speech, renders one frame, downloads both and deletes the test.
5. **Allow large uploads** by adding the new address to the bucket's upload rules, keeping existing ones.
6. **You try it**, add the Sarvam key in Settings and judge the voices. Version 1 keeps running beside it.
7. **Decide on the GPU** after one measured shot, not before.

## To undo it

```bash
gcloud run services delete studiovoice-v2 --region=asia-south1
gcloud run jobs delete studiovoice-v2-worker --region=asia-south1
```

This removes the website and the worker. Films already made stay in the bucket until you delete them.

## Your decision

- Approve steps 1 to 5 with the processor worker, or change the daily limit first.
- Someone signed in to Google Cloud has to run it. This development session has no access to the project.
