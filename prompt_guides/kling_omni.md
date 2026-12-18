# Kling Omni Prompting Guide

**Scope:** `kling-3.0-omni` (`kling-v3-omni`) & `kling-o1` (`kling-video-o1`) — multi-reference generation (images + Elements), Feature-Video referencing (next/prev shot, camera/motion transfer), Base-Video editing, First/Last Frame, Multi-Shot (3.0 Omni).

> **Core Rule:** Every uploaded image, video, element, and text is treated as part of the prompt. Cite **every** reference via Legacy proxy syntax (`<<<image_1>>>`, `<<<element_1>>>`, `<<<video_1>>>`) and explicitly assign its role (subject, setting, wardrobe, style, base video to edit, or feature video to follow).

---

## 1. Model Comparison (`kling-3.0-omni` vs `kling-o1`)

Proxy routes both models via Legacy `/v1/videos/omni-video`.

| Feature | `kling-3.0-omni` (`kling-v3-omni`) | `kling-o1` (`kling-video-o1`) |
|---|---|---|
| Duration (`seconds`) | `3–15` whole seconds | `3–10`s (**`first_frame`-only with no other refs: `5` or `10`s only**) |
| Resolution | `720p`, `1080p`, `4k` (*4K + ref video unverified—conflicting changelogs*) | `720p`, `1080p` |
| Aspect ratio | `16:9`, `9:16`, `1:1` (**required** without `first_frame` or `edit`; proxy def. `16:9`) | Same |
| T2V | Yes (native audio + multi-shot) | Yes (silent only) |
| First / First+Last Frame | Yes (+ ≤ 3 Elements) | Yes (**0 Elements**; forbidden with >2 images) |
| Elements | Multi-Image + Video Character (3–8s video, look + voice) | Multi-Image Elements only |
| Feature Video (`reference`) | Yes, `3–15`s | Yes, `3–10`s |
| Base Video (`edit`) | Yes (output length = input length) | Yes (output length = input length) |
| Multi-Shot | 1–6 shots (`customize` or `intelligence`) | No |
| Native audio | `generate_audio: true` (**forbidden whenever any video is attached**) | No (original video sound only) |
| Element bound voice | Yes (5–30s clean audio rec.; 3.0 Omni guide notes ≥3s for Multi-Image) | No |
| Prompt / `negative_prompt` | ≤ **2500 chars** (shots ≤ 512); **no `negative_prompt` field** — write avoidances in `prompt` | Same |

**Routing:** Animate `first_frame` (+ visible element) → `kling-3.0` (`kling_3_0.md`) · Subjects/products in **new scene without `first_frame`** → **Omni** (`reference_to_video`) · Semantic video edit → **Omni `edit`** (point-masked edits → `kling-multi-elements` in `kling_tools.md`) · Next/prev shot or camera style reference → **Omni Feature Video** · Precision body motion transfer → `kling-3.0` `motion_control`. O1 edit templates apply identically to 3.0 Omni; 3.0 Omni adds stronger fidelity, audio, multi-shot, 15s, and Video Character Elements.

---

## 2. Hard File, Count & Combination Limits

- **Images (Legacy/Proxy):** `jpg`/`jpeg`/`png`, ≥ `300 px`, ratio `1:2.5–2.5:1`, **≤ 10 MB** (new API: 50 MB).
- **Video:** `mp4`/`mov`, ≤ `200 MB`, max **1 video**, URL only. `kling-3.0-omni`: `3–15.5s` (proxy `3–15s`), edges `700–4553 px`, area ≤ `8,294,400 px`, `24–60 fps` (output `24 fps`). `kling-o1`: `3–10s`.

| Scenario | `kling-3.0-omni` | `kling-o1` |
|---|---|---|
| With `first_frame` or `first_frame`+`last_frame` | Max **3** Elements | **0** Elements (no frames if >2 images) |
| No video, Multi-Image Elements only | Images + Elements ≤ **7** | Images + Elements ≤ **7** |
| No video, Video Character Elements only | ≤ **3** | No |
| No video, mixed Elements | Video Character ≤ **3** AND Images + Multi-Image ≤ **4** | No |
| With video, Multi-Image Elements only | Images + Elements ≤ **4** | Images + Elements ≤ **4** |
| With video + Video Character Elements | **Avoid:** conflicting docs (`≤ 1` vs unsupported); cannot mix with images | No |

**Combination rules:**
- **`edit` (`role: "base_video"`):** No `first_frame`/`last_frame`, no `multi_shot`, no `generate_audio`. Output length = input video length (`seconds` ignored; billed on rounded input length); ratio from video.
- **Feature Video (`reference_to_video` + video `role: "reference"`):** Audio must be off. `kling-3.0-omni` Multi-Shot works **only in `shot_mode: "intelligence"`** (describe shots in `prompt`). `kling-o1`: start frame only (no end frame).
- **Any video attached:** Proxy rejects `generate_audio`. Keep source audio via `provider_options.kling.keep_original_sound: "yes"` (proxy default `"no"`).
- **`last_frame` alone:** Never allowed.

---

## 3. Proxy Tasks & Legacy Reference Syntax

| Proxy `task` | Inputs | Use |
|---|---|---|
| `text_to_video` | `prompt`, `aspect_ratio` | Pure T2V |
| `image_to_video` / `first_last_frame` | `first_frame` (+ `last_frame`, + ≤ 3 Elements on 3.0 Omni) | Keyframe animation |
| `reference_to_video` | 1–8 refs (images, Elements, ≤ 1 Feature video `role: "reference"`) | Multi-ref gen / Next-shot / Camera transfer |
| `edit` | `base_video` (+ ≤ 4 images/Elements) | Modify existing footage |
| `multi_shot` (`kling-3.0-omni`) | `shots[]` or `prompt` + `shot_mode: "intelligence"` | Multi-cut scene (Elements allowed **without** `first_frame`) |

*Decision test:* Same footage modified → `edit` (`base_video`). New footage inspired by/continuing video → `reference_to_video` (`reference`).

### Syntax & Indexing (CRITICAL)
- **Use Legacy proxy syntax:** `<<<image_1>>>`, `<<<element_1>>>`, `<<<video_1>>>` — **NOT** app/new-API `@image_1`, `@Name`, `@video_1`.
- 1-based indexing follows `references` order (`image_list`, `element_list`, single video).
- **Frame-indexing caveat:** Whether `first_frame`/`last_frame` increment `<<<image_n>>>` is undocumented. Place `reference` images **before** frame images in `references`, do **not** index `first_frame`/`last_frame` via `<<<image_n>>>`, and add parenthetical anchors: `<<<image_1>>> (the red sofa)`.
- Mention **every** reference at least once with its role. Element naming hygiene: ≤ 20 chars, desc ≤ 100 chars, no substring/token collisions (`@Zhang`/`@ZhangSan`, `@gmail`).

---

## 4. Reference Generation & Video Edit Templates

### Reference Generation (Images & Elements)
**Formula:** `[Detailed Elements] + [Interactions/Actions between Elements] + [Environment/Background] + [Camera, Lighting, Style]`
- **Explicit roles:** Subject (`<<<image_1>>> (the banana cat) walks...`), Setting (`sits on the sofa from <<<image_2>>>`), Style (`The video style matches that of <<<image_3>>>`), Wardrobe (`<<<element_1>>> wears the coat from <<<image_2>>>`).
- Describe **physical interaction** between references (prevents collage staging). Never re-describe fixed Element appearance (state/action only). Put avoidances as sentences in `prompt` (no `negative_prompt` field).

### Video Editing (`base_video`) — Official O1 / 3.0 Omni Templates
| Edit Type | Template (Legacy Proxy Syntax) |
|---|---|
| **Add** | `Add [desc] from <<<image_1>>> to <<<video_1>>>` · `Add [desc] / <<<element_1>>> to <<<video_1>>>` · `Put the crown from <<<image_1>>> on the girl in blue from <<<video_1>>>.` |
| **Remove** | `Remove [desc] from <<<video_1>>>` *(e.g. `Remove bystanders...`; background auto-reconstructs)* |
| **Angle / Shot** | `Generate [another angle/composition, e.g. close-up, wide shot] in <<<video_1>>>` |
| **Swap Subject** | `Change [subject] in <<<video_1>>> to [target] (from <<<image_1>>> | <<<element_1>>>)` |
| **Swap Background** | `Change the background in <<<video_1>>> with [desc | <<<image_1>>>]` |
| **Local Edit** | `Change [content] in <<<video_1>>> to [target] (from <<<image_1>>>)` |
| **Restyle** | `Change <<<video_1>>> to [style] style` · `...to the style of <<<image_1>>>` *(official: American cartoon, Japanese anime, cyberpunk, pixel art, ink wash painting, watercolor, clay, figure, Monet-inspired, wool felt)* |
| **Color / Weather / Chroma** | `Change the [object] in <<<video_1>>> to [color] (from <<<image_1>>>)` · `Change <<<video_1>>> to [weather]` · `Change the background in <<<video_1>>> to a green screen, and keep [subject]` |

**Edit discipline:** ≤ **2 changes per pass**; always close scope (`"Keep everything else in <<<video_1>>> unchanged: camera movement, timing, the woman's face, and lighting."`). Semantic edit (not pixel-exact compositing); `keep_original_sound: "yes"` can desync altered mouth motion.

---

## 5. Feature Video, Keyframes, Multi-Shot & Audio

- **Feature Video templates (`reference_to_video` + video):**
  - Next / Prev shot *(replaces discontinued video extension)*: `Based on <<<video_1>>>, generate the next [or previous] shot: [new camera angle, subjects, single action, matching lighting/grade/grain].`
  - Camera transfer: `Referring to the camera movement style in <<<video_1>>>, generate a video: [scene].` OR `Take <<<image_1>>> as the start frame. Generate a new video following the camera movement of <<<video_1>>>.`
  - Motion transfer: `Animate the character in <<<image_1>>> with the same motion as the character in <<<video_1>>>` *(less precise than 3.0 Motion Control)*.
- **First/Last Frame:** Set via proxy roles `first_frame`/`last_frame`; prompt only the transition path; keep frames visually close.
- **Multi-Shot (3.0 Omni):** 1–6 shots, ≥ `1s` each, sum = `seconds`, ≤ `512 chars`/shot. Works with Elements **without** `first_frame` (set `aspect_ratio`).
- **Audio (3.0 Omni without video):** `generate_audio: true`; same 5 languages (`zh`/`en`/`ja`/`ko`/`es`) and P1–P4 dialogue rules as `kling_3_0.md`. Omit vocal timbre when an Element has a pre-bound voice.

---

## 6. High-Signal Examples

**Product Element + Scene Ref (`kling-3.0-omni`, 8s, Audio):**
```json
{"model":"kling-3.0-omni","task":"reference_to_video","seconds":8,"aspect_ratio":"9:16","resolution":"1080p","generate_audio":true,
 "references":[{"type":"element","asset_id":"asset-kling-element-333"},{"type":"image","url":"https://.../marble_bath.png"}],
 "prompt":"<<<element_1>>> (the amber perfume bottle) stands on a wet marble shelf in the bathroom from <<<image_1>>>. Slow macro push-in, water droplets slide down the glass, warm morning light from a frosted window on the left. Soft water drips and quiet room tone, no music, no on-screen text."}
```

**Video Edit: Background Swap + Scope Lock (`kling-o1`):**
```json
{"model":"kling-o1","task":"edit","provider_options":{"kling":{"keep_original_sound":"yes"}},
 "references":[{"type":"video","role":"base_video","url":"https://.../interview.mp4"},{"type":"image","url":"https://.../library.png"}],
 "prompt":"Change the background in <<<video_1>>> with <<<image_1>>>. Keep the man, his gestures, framing, and timing unchanged, and match the warm side light of <<<image_1>>> on his face."}
```

**Feature Video: Next Shot (`kling-3.0-omni`, 5s):**
```json
{"model":"kling-3.0-omni","task":"reference_to_video","seconds":5,"aspect_ratio":"16:9",
 "references":[{"type":"video","url":"https://.../car_scene.mp4"}],
 "prompt":"Based on <<<video_1>>>, generate the next shot: close-up through the windshield of the driver, a middle-aged man in a black suit, gripping the wheel and glancing at the rear-view mirror. Same muted olive-green and brown grade with light film grain, soft overcast light."}
```

**Multi-Shot + 2 Elements, No Start Frame (`kling-3.0-omni`, 13s):**
```json
{"model":"kling-3.0-omni","task":"multi_shot","seconds":13,"aspect_ratio":"16:9",
 "references":[{"type":"element","asset_id":"asset-kling-element-111"},{"type":"element","asset_id":"asset-kling-element-222"}],
 "shots":[
   {"seconds":2,"prompt":"Wide shot, <<<element_1>>> (boxer A) and <<<element_2>>> (boxer B) face off on a dusk rooftop in boxing stances."},
   {"seconds":2,"prompt":"Medium shot, <<<element_1>>> throws a quick jab, <<<element_2>>> sidesteps and blocks."},
   {"seconds":3,"prompt":"Close-up, <<<element_1>>> lands a punch on <<<element_2>>>'s head, <<<element_2>>> retaliates."},
   {"seconds":4,"prompt":"Wide handheld shot, both boxers continue the intense fight against city lights."},
   {"seconds":2,"prompt":"Bird's-eye view, both boxers step apart and stop fighting, chests heaving."}
 ]}
```

---

## 7. Failure Modes & Fixes

| Symptom | Cause | Fix |
|---|---|---|
| Image used as background, not subject | Role omitted in prompt | Assign explicit role (`walks`, `from <<<image_n>>>`, `style matches`) |
| Wrong image indexed | Reference order / frame shift | Put ref images before frames; add `(descriptor)` anchors |
| `400`: count limit / `generate_audio` | >7 refs (no video), >4 (with video), or audio+video | Enforce 7/4/1 limits; disable `generate_audio` with video |
| Edit changes too much / wrong length | No scope lock, >2 edits; output = input length | Add `"Keep ... unchanged"`, ≤ 2 edits; pre-trim input video |
| Element drifts | Appearance re-described in text | Remove static appearance text; prompt action/state only |
| O1 rejects First+Last+Elements or 7s I2V | O1 forbids Elements on frames; I2V-only is 5/10s | Use `kling-3.0-omni`, or `5`/`10`s on O1 |
| Multi-Shot + Feature Video fails | Custom mode forbidden with Feature Video | Use `shot_mode: "intelligence"` + shot beats in `prompt` |
| `@Name` ignored / video rejected | Proxy uses Legacy syntax; video < 700px or > 200MB | Use `<<<element_n>>>` / `<<<image_n>>>` / `<<<video_1>>>`; check §2 limits |
