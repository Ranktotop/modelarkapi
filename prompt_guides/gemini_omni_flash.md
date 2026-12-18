# Gemini Omni Flash Prompting Guide

**Scope:** Google Gemini Omni Flash (`gemini-omni-1.1-flash` on Gemini API; `gemini-omni-1.1-flash-preview` and legacy `gemini-omni-flash-preview` on Vertex AI) — T2V, I2V, first/last frame, loops, image/style/video/storyboard refs, single- & multi-turn editing, end-only extension, and native audio.

> **Core Rule:** Omni is a **director with world knowledge and internal planning** — NOT a literal shot sheet like Veo. **Multi-shot sequences with scene cuts are its DEFAULT.** For one unbroken take, explicitly write `In a single continuous shot, no scene cuts.` State intent rather than frame-by-frame rules, bind every file via tags, direct audio explicitly, and keep **edit prompts to 1–2 sentences** + `Keep everything else the same.`

---

## 1. Specifications, Variants & Proxy Integration

| Property | Verified Specification |
|---|---|
| Model IDs | **Gemini API:** `gemini-omni-1.1-flash` (GA, Paid Tier); `gemini-omni-flash-preview` (shutdown 2026-10-22). **Vertex (`global` only):** `gemini-omni-1.1-flash-preview` (all modes, no GA ID); `gemini-omni-flash-preview` (gen-1: **`text_to_video` & `edit` only, `720p` only**). Verify live modes via `GET /v1/models/{id}` (`capabilities.tasks`) |
| Protocol | Interactions API (`/v1beta/interactions`), async (`background: true`, `store: true`) — NOT `:predictLongRunning` |
| Duration | `3`–`10` whole seconds/call (proxy default `8 s`); `extend` = length of **new** segment; `edit` inherits source (omit / `auto`) |
| Resolution & cost | `360p` (drafts: up to 60% faster, ~1/3 cost of 720p, `~$0.034/s`), `720p` (default, `~$0.10/s`), `1080p` (`~$0.15/s`), `4k` (`~$0.30/s`). **`1080p`/`4k` are upscaled** |
| Ratio & fps | `16:9` (default) or `9:16` — **NO `1:1`**; `24 fps`. `edit` inherits source ratio and **rejects** `aspect_ratio` |
| Native audio | **ALWAYS generated** (speech, music, SFX) — **no mute toggle**, **no audio refs** (API explicitly rejects them despite conflicting consumer/cookbook notes), **no voice editing** |
| Unsupported fields | **NO `negative_prompt` field** (put negatives inline; generic Vertex noun-list guides apply to Veo, NOT Omni). Also unsupported: `seed`, `n`, `generate_audio`, `enhance_prompt`, `person_generation`, system instructions, `temperature`, `top_p`, stop sequences (`thinking_level` not passed by proxy) |
| References | Up to `10` images (Vertex/proxy; Google recommends **`≤5`**; subject, object, AND **style** refs). Up to **`3`** video refs, **`≤3 s`** each (ref audio **ignored**; multi-video reasoning unsupported) |
| Edit & Multi-turn | Uploaded video `≤10 s` (Gemini API) / `1–30 s` (Vertex). Passing a finished Omni job's `task_id` as `base_video` (same backend) chains via `previous_interaction_id` (retention: Gemini `55` days / Files API `48 h`; Vertex `7–14` days) |
| Extension | **End-only**, `3–10 s`/step, **`≤40 s` total**; reads **last `10 s`** as context (may edit final frames for a seamless join) |
| Language & marks | English fully supported (others unevaluated). SynthID on all outputs; Vertex adds C2PA |
| **EEA / CH / UK lock** | Gemini API **blocks edit & extend of uploaded videos** in EEA/CH/UK and disallows images of minors. **Workaround:** generate via Omni and chain via `task_id` (`previous_interaction_id`) |

- **Proxy rules:** Media parts prepend in order `first_frame → last_frame → reference (array order) → base_video → prompt`. External URLs rejected — use `upload_id` (`POST /v1/media/references`) or `task_id`. On `edit`, proxy sends `resolution` only (`seconds`/`aspect_ratio` fail under `strict`, dropped under `adapt`). Cannot combine `first_frame` + `reference` in one proxy call. Proxy always sets `generation_config.video_config.task` on non-T2V calls (`first_last_frame → image_to_video`); *cookbook caveat (unverified):* explicit `task` may interfere with multi-turn chaining or refs on `extend` — if a multi-turn edit "forgets" the scene, prefix with `In this video,`.

---

## 2. Prompt Formula & File Tagging

**Generation formula (`40–120` words):** `[Structure: single shot OR sequence] + [Camera] + [Subject + Action + Tags] + [Location] + [Light + Style] + [Audio] + [Exact quoted on-screen text] + [Short plain negatives]`
- **Meta-prompting (max 1 sentence):** e.g. `Consider micro-detail, expression and timing to create a very rich, detailed but entirely natural scene.`
- **Edit / Multi-turn:** **1–2 sentences MAX** — one change + `Keep everything else the same.` Do not write duration/ratio/resolution prose conflicting with API fields.

| Tag | Index | Role & Example |
|---|---|---|
| `<FIRST_FRAME>` | — | Literal start frame: `<FIRST_FRAME> Slow dolly-in...` |
| `<LAST_FRAME>` | — | Literal end frame (requires `<FIRST_FRAME>`): `<FIRST_FRAME> <LAST_FRAME> ...` |
| `<IMAGE_REF_N>` | **0-based** | Subject, object, OR style ref (grammar sets role): `in the style of <IMAGE_REF_0> a woman <IMAGE_REF_1> is walking` |
| `<VIDEO_REF_N>` | **0-based** | Character/object/motion ref (`≤3 s`): `the person in <VIDEO_REF_0> is playing the violin` |

- **Complex declarations (`ImageN`/`VideoN` are 1-based; `<*_REF_N>` are 0-based):**
  - Mixed: `[# Sources <FIRST_FRAME>@Image1] [# References <IMAGE_REF_0>@Image2] a woman <IMAGE_REF_0> is walking. Use Image1 as the starting frame. Use Image2 as a reference for the video generation.`
  - Loop: `[# Sources <FIRST_FRAME>@Image1 <LAST_FRAME>@Image1]` (proxy: same `upload_id` as `first_frame` & `last_frame`). Edit/Extend source: `[# Sources <VIDEO_0>@Video1]` / `[# Sources <PREVIOUS_VIDEO>@Video1]`.
- **Official closing role guards** (prevent ref↔start-frame confusion):
  - Start frame: `Use this image as the starting frame.` | Loop: `Use this image as the first frame and the last frame.`
  - Image refs: `Use the given image(s) as references for video generation. The images should not be used as literal initial frames.`
  - Video refs: `Use the given video(s) as references. Do not use them as a source for video editing.`
- **Never double-describe** traits supplied by `<IMAGE_REF_N>` (use a short disambiguator like `the woman <IMAGE_REF_0>`). Never tag `base_video` as `<VIDEO_REF_0>`.

---

## 3. World Knowledge, Camera, Timing, Audio, Text & Negatives

- **World knowledge & triggers:** Name complex actions/concepts directly (`performs a perfect triple axel`, `claymation explainer of protein folding, accurate, no hands`). Stay explicit on counts, actor-object bindings, screen entry/exit directions, brands, and prohibitions. Event triggers work: `"The style changes every time the person touches the mirror."` / `"Apartment lights turn on in sync with the music."`
- **Camera & style:** Vocab: `one continuous shot`/`oner`, `static`/`locked off`/`fixed`, `push in`, `punch in`, `dolly zoom`, `natural smartphone zoom`, `film camera`, `webcam style`, `tracking shot`, `handheld`, `whip-pan`, `snap-zoom`, `360-degree orbital rotation`, `macro close-up`, `shallow DoF`. Pair jargon + visible effect (`dolly-zoom keeping her shocked face locked at the same size as the corridor stretches`). Camera alone does NOT stop cuts — add `No scene cuts.`. Pin persistent effects: `Maintain the microscope lens effect throughout the entire video.`
- **Timing:** Lock single takes at both ends (`In a single continuous shot... No scene cuts.`). Natural timing (`After 3s...`, `At 5s...`, `Every 2s cut to...`, `every half a second (12 frames at 24fps)...`) or contiguous timecodes (`[0-3s] ... [3-6s] ... [6-10s]`, ending at `seconds`, `≥2 s`/beat except rapid-fire; add `in one continuous shot` to prevent cuts). **On `extend`, `0s` starts at the NEW segment.**
- **Audio & dialogue:** Always on; append `Sound design: [SFX + ambience]. [Music cue OR No music.] [Dialogue OR No dialogue.]`. Name speakers (`The man in the blue sweater replies: "..."`), `~2–2.5` words/sec (~1–2 short lines in 8s), distinguish speech (`says "..."`) from written text (`a sign that says "..."`). **Extension dialogue rule:** Uploaded videos with speech CANNOT be extended with new dialogue (silent continuation ok); multi-turn Omni jobs (`task_id`) CAN continue dialogue.
- **On-screen text (Omni strength):** Quote exact wording for signs/plates/labels (`a car with number plate: "OMNI1.1"`) or Omni invents text. Animated typography works (specify font, position, animation, exposure, sync). Suppress with `No text overlay on screen.` (+ `no subtitles`). Verify critical copy.
- **Inline negatives:** 1–4 short sentences at end (`No dialogue or voiceover.`, `No music.`, `No text overlay on screen.`, `No scene cuts.`, `No embellishments.`, `No extra sound effects.`, `no hands`). No long lists.

---

## 4. Mode Templates & Examples

- **T2V Single Shot:** `"Continuous, unbroken handheld shot of a fluffy tabby cat on a sunny windowsill looking into a leafy garden. Tail twitches slowly, ears rotate toward ambient noises, sunbeams light dust motes. Sound design: gentle breeze, distant bird chirps. No music. No dialogue. No scene cuts."`
- **T2V Explainer / Rapid-Fire (intentional cuts):**
  - `"Claymation explainer of how a volcano erupts: magma rising through clay rock, pressure building, lava fountain. Everything made of clay, stop motion, scientifically accurate, no hands. Clean label per stage: \"MAGMA\", \"PRESSURE\", \"ERUPTION\". Upbeat playful music. No dialogue."`
  - `"Rapid fire video showing a different rare gemstone every 1s rotating on black velvet under a soft spotlight, clean white label naming each gemstone. Upbeat music. No dialogue."`
- **I2V (`first_frame`):** Specify concrete camera/subject/environment motion (never `"make it move"`); add `No new subjects enter the frame.` if unwanted. (Sketch-guided motion: `"turn this into realistic footage using the drawing only as a movement guide, do not show the drawing in the final video."`)
  `"<FIRST_FRAME> Slow dolly-in on the robot raising its glowing amber lantern as crystal dust swirls across cavern walls. Single continuous shot, no scene cuts. Sound design: crystalline chimes, cavern echo. Calm ambient music. No dialogue."`
- **First/Last Frame (`first_frame` + `last_frame`, pre-generated with Nano Banana):**
  `"<FIRST_FRAME> <LAST_FRAME> Close-up low-angle shot of a stylish drummer in a beige suit playing a red drum kit transitions as camera whip-pans right, revealing an older saxophonist and a spinning ballet dancer under soft purple lights. One continuous shot, no jump cuts."`
- **Reference-to-Video:**
  - *Subject + product:* `"In a single continuous shot, the woman <IMAGE_REF_0> unpacks the sneaker <IMAGE_REF_1> from a box on a bright kitchen table, turns it, and smiles. Medium shot, slow push-in, soft left daylight. Sound design: cardboard rustle, room tone. Light acoustic music. No dialogue. No text overlay on screen. Use the given images as references for video generation. The images should not be used as literal initial frames."`
  - *Style:* `"In the style of <IMAGE_REF_0>, a lighthouse keeper <IMAGE_REF_1> climbs spiral iron stairs at night with a lantern. Single continuous shot following upward. Sound design: howling wind, iron footsteps. No dialogue."`
  - *Video motion (`≤3 s`):* `"The dog <IMAGE_REF_0> performs the dance from <VIDEO_REF_0> in the studio from <IMAGE_REF_1>. One continuous shot, no scene cuts. Use the given video as a reference. Do not use it as a source for video editing."`
  - *Storyboard:* `"Show me this story. Follow panels strictly in order starting top left. Cinematic. No dialogue."`
- **Edit & Multi-Turn (1–2 sentences, 1 change/turn + `Keep everything else the same.`):**
  - `"Add a cat that jumps onto his lap, he begins to pet it. Keep everything else the same."` / `"Make the phone invisible. Keep everything else the same."`
  - `"Replace the mug in his hand with the bottle <IMAGE_REF_0>. Keep everything else the same."`
  - `"Change the camera angle to be over the violinist's shoulder. Keep everything else the same."` / `"Make this video anime."` / `"Change the text on the sign to say \"Omni Flash\". Keep everything else the same."`
  - Multi-turn (`task_id` as `base_video`): Turn 1 `"Change the butterfly to a bee. Keep everything else the same."` → Turn 2 `"Change the bee into a small swarm of fireflies. Keep everything else the same."`
- **Extend (`extend`, `seconds: 3–10`, total `≤40 s`):**
  `"Continue the scene: camera keeps its slow pull-back as the fisherman sets down the rope and walks toward the pier end. Light stays soft and golden. Sound design: gulls, water lapping, footsteps on planks. Gentle guitar continues. No dialogue."` *(Introduce new char via `<IMAGE_REF_0>`; verify combined vs. delta clip output.)*

---

## 5. Draft-Room Workflow & Troubleshooting

**Workflow:** Prototype 3–4 variations in **`360p`** (1 variable/pass; no `seed`) → fix minor issues via **multi-turn edit** → verify at `720p`, then upscale (`1080p`/`4k`, fresh generation each call) → **extend** after master is locked.

| Failure | Fix |
|---|---|
| Unwanted cuts / over-editing | `In a single continuous shot` + `No scene cuts.`; cut edits to 1–2 sentences + `Keep everything else the same.` |
| Ref ↔ start-frame confusion | Use `<IMAGE_REF_N>`/`<FIRST_FRAME>` tags + explicit closing guard + explicit `task` |
| Unwanted audio / text / style drift | Add `No music.`, `No dialogue or voiceover.`, `No text overlay on screen.`; quote desired text; add `Maintain [style] throughout the entire video.` |
| Multi-video blend / upload edit fails | Reduce to 1 clean video ref (`≤3 s`); chain Omni jobs via `task_id` (bypasses EEA upload block & speech-extend limit) or use Vertex |
| Empty output (`content_policy`) / validation error | Safety filter (real people, minors in EEA, brands, violence) — modify prompt/image; prefix forgotten multi-turn with `In this video,`; omit unsupported fields & `seconds`/`aspect_ratio` on `edit` |
