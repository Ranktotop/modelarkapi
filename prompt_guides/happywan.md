# HappyWan Prompting Guide

**Updated: 2026-12-18**  
**Scope:** Alibaba Cloud Model Studio `happywan` and `happywan-prime` for text-to-video, first/last-frame animation, multimodal references (up to 70 assets), video editing, and video extension up to 45 seconds in a single pass.

> **Core Rule:** Write a clear directorial brief rather than a keyword list: explicitly assign **reference roles**, describe **action in chronological order**, define **camera & lighting**, and specify **audio/dialogue**.

---

## 1. Key Specifications (Alibaba Cloud Model Studio, `eu-central-1`)

| Property | Value |
|---|---|
| Models | `happywan` (standard queue) and `happywan-prime` (priority lane, identical quality & features) |
| Duration | `2` to `45` seconds or `auto` (`-1`), 24 fps |
| Resolutions | `480p`, `720p`, `1080p` |
| Aspect ratios | `adaptive`, `16:9`, `9:16`, `1:1`, `4:3`, `3:4`, `21:9` |
| Output formats | `mp4` (default), `mov` |
| Native audio | Enabled by default (`generate_audio: true`), no extra charge — speech, SFX, and music in one pass |
| References (max 70 total) | up to 50 images (≤ 30 MB), up to 10 videos (≤ 200 MB, 2–45 s each, ≤ 45 s total), up to 10 audio files (≤ 15 MB, 2–45 s each, ≤ 45 s total) |
| Not supported | no `seed`, no `negative_prompt`, no `enhance_prompt`/`prompt_extend`, no `return_last_frame` |

---

## 2. Modes & Hard Constraints

1. **Text-to-Video (`text_to_video`):** Free choice of resolution, aspect ratio, and duration (`2–45` s or `auto`).
2. **First / First+Last Frame (`image_to_video`, `first_last_frame`):** Keyframe images are strictly mutually exclusive with multimodal references (`reference_image`, `reference_video`, `reference_audio`) in the same request.
3. **Reference-to-Video (`reference_to_video`):** Up to 70 references (50 images, 10 videos, 10 audios). Address references **1-indexed per media type** in the prompt:
   - `Image 1`, `Image 2`, …
   - `Video 1`, `Video 2`, …
   - `Audio 1`, `Audio 2`, …
4. **Video Editing (`edit`):** Requires a base video (`base_video`, passed as `Video 1`) plus optional additional references. Forces `aspect_ratio: "adaptive"` and `seconds: "auto"`.
5. **Video Extension (`extend`):** Accepts **only** `base_video` and forces `aspect_ratio: "adaptive"`. Combined length (input + extension) must not exceed 45 seconds.

---

## 3. Prompt Structure

### 3.1 Short & Standard Scenes
```text
[Scene & Subject] + [Chronological Action] + [Camera & Shot Size] + [Lighting, Look & Setting] + [Audio, Dialogue & Music]
```

**Example (10s):**
> Medium tracking shot following a barista in a sunlit Berlin café as she pours latte art into a ceramic cup, then smiles and slides it across the wooden counter toward the camera. Warm morning window light, shallow depth of field, natural handheld motion. Soft espresso machine hiss, clinking porcelain, quiet acoustic background ambience, no narration.

### 3.2 Long Single-Pass Scenes (15–45s)
Use 30–45 seconds only for scenes with a real narrative arc, structured into explicit timed beats:
```text
0–8s:   Establishing wide shot ...
8–20s:  Camera pushes into a close-up as ...
20–35s: Cut to over-the-shoulder angle ...
35–45s: Slow pull-back to resolve the scene ...
```
- State explicitly **what stays constant** (wardrobe, lighting, props, location) across angle changes.
- Avoid disconnected scene jumps without spatial continuity.

### 3.3 Multimodal Reference Assignment
Assign every attached asset a clear, non-overlapping role (identity, wardrobe, environment, camera motion, voice/music):
> The protagonist from Image 1 wearing the jacket from Image 2 walks through the rainy neon alley shown in Image 3. Match the dynamic Steadicam movement of Video 1. Use the voice tone from Audio 1 for her short spoken line in German: "Wir sind fast da." Keep her face and jacket consistent throughout all camera angles.

### 3.4 Editing (`edit`) & Extension (`extend`)
- **Edit:** State clearly **what changes**, **what stays untouched**, and the time range if applicable:
  > Keep the camera motion, lighting, and background of Video 1 unchanged. Replace the red coffee mug on the table with the glass bottle from Image 1, and change the soundtrack to subtle rain ambience from 0s to the end.
- **Extend:** Describe seamlessly how motion, camera movement, and audio continue immediately after the final frame of `Video 1`.

---

## 4. Cost Note
HappyWan bills **input reference videos per second** as well (`input_video_seconds × input_rate + output_seconds × output_rate`). Trim reference videos to the exact needed segment before uploading. Images, audio references, and native output audio add no extra cost.
