# Status

What works, how each claim was checked, and what is limited or not done. "Run" means the real thing was
executed. "Stand-in" means an outside service was replaced by a fake that answers in its documented format.

## Implemented

| Stage | What it does | How it was checked |
|---|---|---|
| Sign-in | One owner, scrypt password, sessions, CSRF, throttling | API tests, including every route refusing an anonymous caller |
| Script | Editor, import of TXT, MD, Fountain, FDX, DOCX and PDF, English and Telugu names and lines | Parser tests |
| Storyboard | Scenes, shots, framing, movement, blocking and moods from the script; edits survive an update | Tests, and by eye on the sample film |
| Cast | Age, build, skin, hair, costume and face per character, the same in every shot | Tests build every outfit; stills by eye |
| Voices | Built-in English and draft Telugu, speed and emotion, pronunciation list | Synthesised and measured. **Nobody has judged the voices by ear** |
| Lip-sync | Timed phonemes drive mouth shapes | Tests compare rendered mouths with and without speech |
| 3D look | Path-traced sets, captured body motion, 17 locations, light by time of day, weather | Test renders every set; stills by eye |
| 2D look | Inked, flat-shaded version of the same scene | Test render; stills by eye |
| 2.5D look | Your artwork with moving depth; the built-in cast acts on top with lip-sync, or your own cut-out figures | Whole film with stand-in rendering; real stills by eye |
| Imported clips | A video from another app replaces a shot, with its own sound or StudioVoice voices. Speaking times are found automatically and can be corrected | Real files through to checked films; every control used in Chrome. On a test clip with sea noise the found times were within 0.1 s. **Also tried with one real 10-second Gemini clip of a talking woman (Telugu)**: narration from StudioVoice, her line from the clip, subtitles and quality checks all passed |
| Edit | Order, trims, cut, dissolve, fade, grade, titles | Tests inspect the cut list and the pixels |
| Sound | Score, ambience, footsteps, placed sounds, 5.1 and stereo, dialogue ducking, loudness and true-peak control | Meter checked against the ITU reference tone; tests measure the finished stems |
| Subtitles | 23 languages as SRT and switchable tracks, optional printed subtitles. Translation needs a Sarvam key, or type the lines | Tests; Telugu shaping by eye |
| Mastering | 16:9, 1.90, 2.39, 1.43, 9:16, 1:1; 720p to 4K DCI; 24, 25, 30, 60 FPS; H.264 and HEVC; AAC, AC-3, WAV | Sizes tested for every combination. Real encodes tested for a selection, not for all |
| Quality report | Measures each finished file and marks it failed if anything differs from what was asked | Tests, including a deliberately wrong file |
| Jobs | Retry, resume, cancel, continue, daily limit, cached shots and speech | Tests kill a worker mid-shot; a real render was stopped and resumed |
| Scale | 92 scenes, 30 characters, injected failures, through to a checked master | Test with real sound and encoding, stand-in rendering |
| Library | Playback, download, upload, quality report, delete | API tests; pages opened in Chrome |
| Website | All of the above | Chrome changes over 128 controls one by one and fails if any does not reach the server |

A complete film, *The Last Letter* (43 seconds, 10 shots, 3D, 720p Draft, English and Telugu), was rendered
from script to master on a two-core machine in about 2 hours 25 minutes. It passed all 16 delivery checks and its
frames were looked at. GitHub also starts both containers and makes a real frame and voice track in them on every push.

The script reader was corrected after filming a coastal scene: places, garment colours, “they” and scenery sentences
are now read properly, and the coast set has boats, a fishing hut and a lighthouse.

## Works in tests, never run against the live service

| Item | What is missing |
|---|---|
| Photoreal style (AI Cinema) | A fal.ai key. Casting, frame approval, lip-synced film and extra screen shapes pass from end to end with stand-in models. **The real models' picture quality has not been seen** |
| Sarvam voices and translation | A Sarvam key |
| Firestore and Cloud Storage | A Google Cloud project |
| `deploy/gcp/deploy.sh` | Runs in print-only mode. Never run for real |
| GPU rendering | No GPU was available. Speed and cost on an L4 are estimates |

## Known limits

- In the 3D, 2D and 2.5D styles characters are stylised, not photoreal. Faces are simple, hands do not grip things, and nobody touches anyone else.
- Imported clips: StudioVoice cannot move the lips in a clip, make clips in the Gemini app for you, or remove another app's mark. A clip is enlarged when it is smaller than the film, and the quality report says so. HDR phone video is not converted and can look pale. If you rewrite a line, choose its clip again from the library.
- Photoreal: the standard models animate one speaking face at a time, so a spoken shot is framed on its speaker. Two people speaking in one shot need the Premium model. Lips are not synced in wide shots.
- Photoreal pictures come from an image model that uses the 3D layout as a guide. Small details such as jewellery and background props can still change between shots. Check the frames before paying for video.
- The built-in Telugu voice borrows a Hindi voice. It is for drafts. Use Sarvam for release.
- A processor alone is slow: 5 to 12 seconds a frame at Draft quality on two cores, so roughly 2 to 5 hours for a minute of film. Rain at night is slowest.
- Draft quality renders at two thirds of the size and enlarges it. The quality report says so.
- 4K sizes are tested for the picture plan and stills logic only. No complete 4K film has been rendered; expect it to need the GPU worker.
- 60 FPS in 3D is rendered at 60. It has not been watched at full length.
- Photoreal clips are made in 16:9 with the chosen shape inside, so 2.39 uses about 800 of 1080 lines. 4K needs LTX Fast (silent shots) or the Premium model; speech on the standard models stops at 2K and is enlarged.
- Custom 3D models need their own rig and clips. Built-in motion is not transferred to them.
- 1.43 and 1.90 are picture shapes, not IMAX-certified masters. 5.1 is not Dolby Atmos.

## Not done

| Item | Reason |
|---|---|
| Google Cloud deployment | Needs your approval and access. See [DEPLOYMENT_PLAN.md](DEPLOYMENT_PLAN.md). Nothing in the project was touched |
| HDR and DCP delivery | Outside this version |
| Trained voice cloning and singing | Outside this version |
| Joint editing by several people | The product is single-owner by design |
| Moving version 1 films across | Version 1 stores finished files, not editable scenes |
