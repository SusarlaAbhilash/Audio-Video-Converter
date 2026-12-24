# Research and technology choices

Checked 24 December 2026. Prices change: confirm them before spending.

## What leading tools do that version 1 did not

LTX Studio, Google Flow, Runway and Higgsfield differ in models but agree on workflow: a storyboard
wired to generation, reusable characters, a timeline, and per-shot regeneration. Version 2 has all
four. It adds what they generally lack: real 3D sets you control, discrete 5.1 with stems, Telugu as a first
language, and a measured quality report with every file.

## Choices

| Need | Chosen | Why | Not chosen |
|---|---|---|---|
| 3D rendering | Blender 5.3 as a Python module, Cycles | Film-grade path tracer, runs on CPU or GPU, one `pip install` | EEVEE needs a graphics context the servers lack |
| People | MakeHuman base mesh and face shapes | CC0, 400+ shapes, built-in garment volumes | Downloaded character packs: mixed licences |
| Movement | Carnegie Mellon motion capture | Recorded human acting; free inside products | Hand-written keyframes (version 1) |
| English and Hindi voices | Kokoro-82M | Apache-2.0, fast on CPU, natural | |
| Telugu voices | Sarvam Bulbul v3 with your key | 11 Indian languages, about ₹30 per 10,000 characters | IndicF5, Indic Parler: open, but slow without a GPU. Good next step |
| Lip-sync | eSpeak NG phonemes + time warping | Works for any voice or language, on CPU | Neural lip-sync: GPU, and alters faces |
| Translation | Sarvam Translate | English and all 22 scheduled Indian languages | |
| AI video | LTX-2.5 through fal.ai, or your own server | About $0.09 to $0.13 per second; accepts a first frame | Wan 2.2 (Apache-2.0) fits the self-hosted slot |
| Loudness | ITU-R BS.1770 with four delivery targets | What streaming and broadcast delivery specs measure | |

## GPU: the manual's assumption needs updating

The manual records `GPUS_ALL_REGIONS = 0/0` and treats GPU work as impossible. That is the **Compute
Engine** quota. **Cloud Run** has its own, and Google documents an automatic grant of 3 L4 GPUs the first time a
project deploys one. Cloud Run bills per second and drops to zero when idle.

- Listed L4 price: $0.0001867 per second without zonal redundancy, plus CPU and memory.
- Mumbai is invitation-only for L4. Singapore is open, and is the script's default for GPU.
- Blender on an L4 should be many times faster than the CPU worker. **This has not been measured**:
  run one shot, then read the estimate on the Master page, which calibrates itself.

## Reaching photoreal

Checked 24 December 2026. Procedural 3D characters do not reach live-action quality, on any hardware. Film-grade digital
people need scanned actors and artists. Current image and video models do reach it, but drift from shot to shot when used alone.
StudioVoice therefore uses 3D for what it does well (camera, positions, screen shape) and models for surfaces and motion.

| Step | Model on fal.ai | Listed price |
|---|---|---|
| Faces and frames | Nano Banana 3, up to 14 reference pictures | about $0.06 at 2K |
| Speaking shots | MiniMax H3 Max Lip Sync: one picture plus a voice recording, 5 seconds or more | $0.08 a second at 768p, $0.16 at 1080p |
| Other shots | LTX-2.5 Fast or Pro | $0.13 or $0.17 a second at 1080p |
| Premium, both | Seedance 2.6 reference-to-video, accepts faces and voice recordings | about $0.51 a second at 720p, $1.25 at 1080p |

Sources: fal.ai model pages for each model. Prices change, so the app keeps its own table in `studiovoice/engines/ai.py`.

## Licences of bundled material

| Item | Licence | Where |
|---|---|---|
| MakeHuman / MPFB2 mesh, shapes, masks | CC0 | `assets/human/LICENSE-CC0.md` |
| CMU motion capture | Free use, including in commercial products. The motion data itself may not be resold | `assets/mocap/LICENSE-CMU.txt` |
| Noto Telugu fonts, Anek Telugu, Courier Prime | SIL OFL 1.1 | |
| Kokoro-82M | Apache-2.0 | downloaded, not committed |
| Blender (`bpy`), eSpeak NG | GPL-3.0 | installed packages, not copied into this repository |

StudioVoice imports `bpy` and loads eSpeak NG. Running it for yourself is fine. If you ever distribute the
software to others, take legal advice on the GPL. Films you make are yours.

LTX-2.x weights are free below US$10M annual revenue. Hunyuan's licence excludes the EU, UK and
South Korea.

## Sources

- Cloud Run GPUs: https://docs.cloud.google.com/run/docs/configuring/jobs/gpu and https://cloud.google.com/run/pricing
- LTX-2.5 on fal.ai: https://fal.ai/models/lightricks/ltx-2.5/image-to-video/fast/llms.txt
- Sarvam speech: https://docs.sarvam.ai/api-reference-docs/text-to-speech/convert
- Sarvam Translate: https://docs.sarvam.ai/api/models/sarvam-translate
- Netflix sound specification: https://backlothelp.netflix.com/hc/en-us/articles/360001794307
- Open video models compared: https://ltx.io/blog/best-open-source-video-generation-models (vendor page) and https://thecascadehub.com/open-source-ai-video-models-wan-hunyuan-ltx-compared/
