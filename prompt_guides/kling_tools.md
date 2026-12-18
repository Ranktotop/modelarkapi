# Kling Tools Prompting Guide

**Scope:** Virtual models on `POST /v1/videos` — `kling-lip-sync`, `kling-avatar`, `kling-effects`, `kling-multi-elements`, `kling-video-to-audio`, and `kling-commerce` (`commerce_talking_agent`, `commerce_goods_studio`, `commerce_apparel`).

> **Core Rule:** Across Kling's specialized tools, **`prompt` is rarely the primary control**. Clean, compliant inputs (frontal faces, clean audio, cropped refs, centered points, speakable scripts) drive quality; use `prompt` only where the tool reads it.

---

## 1. Tool Overview Matrix

Standalone TTS and Text-to-Audio are intentionally not exposed; proxy invokes Kling TTS internally only for `speech.text` on Lip Sync and Avatar. Only `kling-commerce` requires explicit `task`.

| Model | `task` | Inputs (Roles) | `prompt` Controls | Output |
|---|---|---|---|---|
| `kling-lip-sync` | `lip_sync` | Video `base_video` + Audio `speech` or `speech.text` | **None** (not sent) | Video |
| `kling-avatar` | `avatar` | Image `subject` + Audio `speech` or `speech.text` | Emotion, gestures, gaze, camera | Video |
| `kling-effects` | `effect` | `effect` template + 1–2 Images `subject` | **None** (not sent) | Video |
| `kling-multi-elements` | `multi_element_edit` | Video `base_video` + `selections` + `edit_mode` (+ 0–2 `reference`) | Edit citing `<<<video_1>>>`/`<<<image_n>>>` | Video (`5s`/`10s`) |
| `kling-video-to-audio` | `video_to_audio` | Video `base_video` | SFX (`prompt` ≤ 200) + BGM (`bgm_prompt` ≤ 200) | Video + audio |
| `kling-commerce` | `commerce_talking_agent` | `avatar` or `avatar_id`, `product` images, `commerce.*` | Avatar gestures (`action_prompt`) | Video |
| `kling-commerce` | `commerce_goods_studio` | 1–5 `product` images, `title`, `description` | **None** (`title` + `description`) | Video (`15`/`30`/`60`s) |
| `kling-commerce` | `commerce_apparel` | `base_video`, 1–5 `product`, 0–5 `model`, `bgm`, voice | **None** (`commerce.product_info`) | Video (`5–180`s) |

---

## 2. Internal TTS (`speech.text`) — Lip Sync & Avatar

`"speech": {"text": "Welcome back, everyone. Today we test three hiking boots.", "voice": "oversea_male1", "language": "en", "speed": 1.0}`
- **Limits:** `text` ≤ **1000 chars** (moderated); `language` ∈ `{zh, en}` (**no German**; must match voice); `speed` `0.8–2.0` (1 decimal). Separate namespace from Video Voices (`asset-kling-voice-*`) and Commerce Voices.
- **Unverified third-party (ComfyUI) sample IDs** *(test before prod; official qingque list unread)*: `en`: `oversea_male1`, `uk_boy1`, `uk_man2`, `calm_story1`, `reader_en_m-v1`, `commercial_lady_en_f-v1`, `chat1_female_new-3`, `cartoon-girl-01`; `zh`: `zhinen_xuesheng`, `ai_shatang`, `tianmeixuemei-v1`.
- **Scripting:** Punctuation controls pauses; lowercase normal English words, UPPERCASE acronyms/proper nouns (`KLING`, `USB-C`); spell out numbers/prices (`"twenty-nine ninety-nine"`). 1000 EN chars at `1.0` ≈ `60–70s` → keep Lip Sync well under 1000 chars (`≤ 60s`).

---

## 3. Lip Sync (`kling-lip-sync`) & Avatar (`kling-avatar`)

### Lip Sync (`kling-lip-sync`) — `prompt` ignored
Proxy runs billable Face Identification + **single-face** lip sync automatically.
- **`base_video`:** Kling video (≤ 30d) or upload: `mp4`/`mov`, ≤ `100 MB`, **`2–60s`**, `720p`/`1080p`, edges `512–2160 px`.
- **`speech` audio:** `mp3`/`wav`/`m4a`/`aac`, ≤ `5 MB`, **`2–60s`** (or `speech.text`).
- **`audio` fields:** `start_ms`/`end_ms` (clip ≥ `2s`, `end_ms` ≤ audio length); `insert_at_ms` (inside video, overlaps face ≥ `2s`; default = face start); `volume`/`original_volume` (`0–2`, def. `1`; set `original_volume` `0–0.3` if source has speech); `face_id` (default = longest visible face; set explicitly for multi-person shots).
- **Upload caveat:** For uploaded audio without `end_ms`, proxy sets `min(face_interval, 60s)` — **always set `audio.end_ms` explicitly if audio is shorter**, else Kling rejects. Use frontal unobstructed face and clean voice without BGM.

```json
{"model":"kling-lip-sync","references":[{"type":"video","role":"base_video","url":"https://.../presenter.mp4"},{"type":"audio","role":"speech","url":"https://.../line.mp3"}],
 "audio":{"start_ms":0,"end_ms":6200,"insert_at_ms":500,"volume":1.0,"original_volume":0.3}}
```

### Avatar (`kling-avatar`)
Animates 1 image (`subject` = start frame: `jpg`/`png`, ≤ `10 MB`, ≥ `300 px`, `1:2.5–2.5:1`) from audio (`mp3`/`wav`/`m4a`/`aac`, ≤ `5 MB`, **`2–300s`**) or `speech.text` (≤ 1000 chars, `zh`/`en`). Duration = audio length; `720p` (`std`) / `1080p` (`pro`). Avatar 2.0 handles up to 5 min, hands, singing/rap, real/cartoon/animal subjects, multilingual uploaded audio (`en`/`ja`/`ko`/`zh`).
- **`prompt` (≤ 2500 chars) = performance ONLY** (not words): `[Emotion/posture], [gaze], [1–2 gestures with "then/finally"], [motion quality: natural/subtle/energetic], [camera: stationary / slow zoom in / subtle handheld].` For multi-minute clips, prompt baseline demeanor + recurring gestures.
- **Image:** Single frontal unobstructed face/mouth, even light, no sunglasses/heavy filters; half-body with visible hands for gestures.

---

## 4. Video Effects, Multi-Elements & Video-to-Audio

### Video Effects (`kling-effects`) — no `prompt`, `seconds`, or `resolution`
- Query `GET /v1/providers/kling/effects` (~219 templates: ~204 single-image, ~15 dual-image e.g. `hug_pro`, `kiss_pro`, `fight_pro`, `heart_gesture_pro`, `daily_ootd`, `smooth_transition`, `pet_skateboard`). Templates deprecate often (`magic_match_tree`, non-`_pro` `kiss`/`hug`/`fight`).
- `subject` images: `jpg`/`png`, ≤ `10 MB`, ≥ `300 px`, `1:2.5–2.5:1`. Exact 1 (single) or 2 (dual: **image 1 left, image 2 right**). Match subject framing to template (`pet_*` → pet, dance → full body), centered, clean bg; matching portraits for dual effects.

### Multi-Element Editing (`kling-multi-elements`)
Tracks point-selected objects to add, swap, or remove.
- **`base_video`:** `mp4`/`mov`, **`2–5s` OR `7–10s`** (proxy rejects `5–7s`!), `720–2160 px`, `24`/`30`/`60 fps`, Kling video ≤ 30d or upload. Output: `5s` (from 2–5s) or `10s` (from 7–10s); `720p`/`1080p`.
- **`selections`:** `1–10` frames (`frame_index`, e.g., sec 2 @ 24 fps = 48), `1–10` `{x, y}` in `[0, 1]` *(origin likely top-left `(0, 0)`, doc wording ambiguous)*. Click object center/multiple parts (not edges); add frames across occlusion/rotation. Interactive mask routes: `/v1/providers/kling/v1/videos/multi-elements/{init,add,delete,clear,preview}-selection`.
- **`edit_mode`:** `addition` (`1–2` refs), `swap` (`1` ref), `removal` (`0` refs). **Pre-crop `reference` images (≤ 10 MB) tightly to object** (no auto-crop).
- **`prompt` / `negative_prompt` (≤ 2500 each):** Must cite `<<<video_1>>>` and required `<<<image_n>>>`. `negative_prompt`: `blurry edges, duplicate object, flicker`.
  - Templates: `addition`: `Using the context of <<<video_1>>>, seamlessly add [x] from <<<image_1>>>` (+ placement/light) · `swap`: `swap [x] from <<<image_1>>> for [x] from <<<video_1>>>` · `removal`: `Delete [x] from <<<video_1>>>`.

### Video-to-Audio (`kling-video-to-audio`)
Scores silent clips (`2.5-turbo`, `2.6` First+Last, Omni Edit); returns video + separate audio files.
- **`base_video`:** `3–20s` (Kling video ≤ 30d or `mp4`/`mov` ≤ `100 MB`).
- **`prompt` → `sound_effect_prompt` (≤ 200 chars):** Chronological SFX tied to visible actions.
- **`audio.bgm_prompt` (≤ 200 chars):** Music bed; leave empty if unwanted *(strict silence undocumented)*.
- **`audio.asmr` (`bool`):** Amplifies close-up tactile sounds (slicing, pouring, scratching).

```json
{"model":"kling-video-to-audio","references":[{"type":"video","role":"base_video","task_id":"vid-kling-..."}],
 "prompt":"knife slicing crisp vegetables on wood, pan sizzling, soft kitchen room tone","audio":{"bgm_prompt":"light bossa nova, relaxed, low volume","asmr":true}}
```

---

## 5. Video Commerce (`kling-commerce`)

Shared limits: images `jpg`/`png`/`webp` ≤ **50 MB**, ≥ `300 px`, `1:2.5–2.5:1`; `resolution`: `720p`/`1080p`.

### 5.1 Talking Agent (`task: "commerce_talking_agent"`)
Long-script (>15s) multilingual sales avatar with lip-repair post-processing. **Script length sets duration & cost** (~130–150 words ≈ 1 min).
- **Auto modes:** **Creator Voiceover** (no product fields → avatar always on screen; `commerce.speech_rate` ∈ `{0.8, 1.0, 1.2}`) vs **Product Voiceover** (any product image/title/price/audience/selling point → avatar + avatar-with-product + close-ups; **`speech_rate` forbidden**).
- **Fields:** Exactly one of `avatar` image OR `commerce.avatar_id`. `speech.voice`/`commerce.voice` **required** with `avatar` image, **forbidden** with `avatar_id`. `product` images `0–5` (≥ 1 in Product mode), `commerce.title` (≤ 500, req. in Product mode), `price` (≤ 256), `audience[]` (≤ 20 × 200), `selling_points[]` (≤ 20 × 500), `script` (**req.**, ≤ 2000), `allow_polish` (def. `false` = verbatim), `bgm` (`bool`), `prompt` → `action_prompt` (≤ 2500), `aspect_ratio` (`9:16` def. or `16:9`).
- **Library Avatars (`commerce.avatar_id`):** `avatar_eva_female`, `avatar_oliver_male`, `avatar_elena_female`, `avatar_adam_male`, `avatar_anna_female`, `avatar_rajput_male`, `avatar_mia_female`, `avatar_river_male`, `avatar_marcus_male`, `avatar_vivian_female`, `avatar_lee_male`, `avatar_toto_cartoon`.
- **Voices (custom `avatar` image only; no custom voices):** `male_calm_informative`, `female_clear_rational`, `female_gentle_soothing`, `female_bright_engaging`, `male_crisp_persuasive`, `female_intelligent_narrative`, `male_clear_professional`, `male_energetic_sporty`, `female_warm_rich`.
- **Craft:** Pure spoken colloquial script (no brackets, emojis, stage directions, bullets): Hook → Product + benefit → 2–3 proof points aligned with `selling_points` (`"IP67 dust and water resistance"`) → Price → CTA. Test non-English before prod. Frontal unobstructed avatar; clean multi-angle product photos without text overlays.

```json
{"model":"kling-commerce","task":"commerce_talking_agent","aspect_ratio":"9:16","resolution":"1080p",
 "references":[{"type":"image","role":"avatar","url":"https://.../host.png"},{"type":"image","role":"product","url":"https://.../lantern.png"}],
 "speech":{"voice":"female_bright_engaging"},
 "commerce":{"title":"Trailbeam Lantern","price":"39 USD","audience":["Campers"],"selling_points":["IP67 dust and water resistance","30-hour battery"],"script":"Ever had your lantern die on night two? Meet Trailbeam: waterproof, thirty hours per charge, warm and bright modes. Grab yours for thirty-nine dollars.","allow_polish":false,"bgm":true},
 "prompt":"Cheerful and natural, holding lantern at chest height, pointing at switch on light modes, smiling to camera."}
```

### 5.2 Goods Studio (`task: "commerce_goods_studio"`)
`15`/`30`/`60`s product videos (`aspect_ratio`: `9:16`, `1:1`, `16:9`). **No `prompt` field.**
- **Inputs:** `1–5` `product` images (long edge ≥ `1000 px`, clean bg, multi-angle), `commerce.title` (req., ≤ 200), `commerce.description` (≤ 2000).
- **Description formula:** `[Product, material, color]. [Audience & use]. [3–5 concrete features]. [Setting/mood].` Omit prices/codes if on-screen text is unwanted; `15s` for 1 view, more views/features for `60s`.

### 5.3 AI Apparel Replicator (`task: "commerce_apparel"`)
Swaps garment onto reference apparel video (`5–180s`, output = input duration), preserving camera, pacing, motion, and scene.
- **Inputs:** `base_video` (`mp4`/`mov`, ≤ `100 MB`, `5–180s`, edges `576–4553 px`, area ≤ `8,294,400 px`, ratio `0.4–2`, `24–60 fps`, output `24 fps`); `1–5` `product` images (≥ `1000 px`, clean bg, no watermarks); `0–5` `model` images (omit to keep video model); `0–1` `bgm` (`mp3`/`m4a`/`wav` ≤ `50 MB`, looped/trimmed; omit for auto BGM); `speech.voice`/`commerce.voice` (**present = TTS voiceover; omitted = talking-head native audio**); `commerce.product_info` (≤ 2500); `aspect_ratio` (`9:16`, `2:3`, `3:4`, `1:1`, `4:3`, `3:2`, `16:9`, `21:9`).
- **Apparel Voices:** `energetic_sales_girl`, `gentle_sales_woman`, `crisp_sales_girl`, `mature_sales_woman`, `calm_sales_woman`, `soft_sales_woman`, `energetic_sales_boy`, `enthusiastic_sales_man`, `steady_sales_man`, `calm_sales_man`.
- **Craft:** Match garment category to source video (dress↔dress, jacket↔jacket). Write `product_info` strictly about the **garment** (cut, length, fabric, color, pattern, details, fit)—not the scene.

---

## 6. Failure Modes & Fixes

| Tool | Symptom | Cause | Fix |
|---|---|---|---|
| Lip Sync | `"no face"` / wrong speaker / double voice / timing `400` | Occluded face; longest-face def.; source speech; clip/overlap <2s or `end_ms` > audio | Frontal face; `audio.face_id`; `original_volume` `0–0.3`; set explicit `audio.end_ms` on uploads |
| Avatar / TTS | Stiff avatar / bad pronunciation | No performance prompt; lang/voice mismatch or lowercase acronym | Prompt emotion+gestures+camera; match `zh`/`en`; UPPERCASE acronyms |
| Effects | `400` image count / missing template | Wrong 1 vs 2 count or deprecated template | Query live catalog; match exact count |
| Multi-Elements | `400` duration / bad mask / halo | `5–7s` or `>10s`; edge points; uncropped ref | Trim to `2–5s` or `7–10s`; click center/parts; pre-crop ref tightly |
| Video-to-Audio | Unwanted music | BGM added anyway | Leave `audio.bgm_prompt` empty; omit music terms |
| Talking Agent | `400` voice / `speech_rate` / high cost | Voice with `avatar_id` (or missing with image); `speech_rate` in Product mode; long script | Enforce conditional rules (§5.1); shorten `commerce.script` |
| Goods / Apparel | Repetitive `60s` / warped garment | Too few views; mismatched source garment type | Add views or use `15`/`30s`; match garment category to video |
