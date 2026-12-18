# Kling 4.5 Preview Prompting Guide

**Updated: 2026-12-18**  
**Scope:** Kling AI `kling-4.5-preview` for long single-pass videos (3–45 seconds), first/last-frame animation, and the cost-saving **480p Draft → 1080p Final Cut** workflow.

> **Core Rule:** For longer or complex scenes (10–45s), generate a cheap **`480p` draft** first ($0.049/s vs. $0.197/s), verify timing and motion, then render only the winning draft to **`1080p`** via `draft_task_id`.

---

## 1. Key Specifications (`kling-4.5-preview`)

| Property | Value |
|---|---|
| Model ID | `kling-4.5-preview` (aliases: `kling-4.5`, `kling-v4-5-preview`) |
| Duration | `3` to `45` whole seconds, or `auto` (inferred from prompt; defaults to `30`s if unmentioned — Studio defaults safely to `5`s) |
| Resolutions | **`480p`** (Draft Mode) and **`1080p`** (Final) — no 720p, no 4K |
| Aspect ratios (T2V) | `adaptive` (default; reads prompt hints like "9:16", else `16:9`), `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` |
| Modes | Text-to-Video, Image-to-Video (`first_frame`), First+Last Frame (`first_frame` + `last_frame`), Draft-to-Video (`draft_task_id`) |
| Keyframe images | JPG/PNG, ≤ 30 MB, ≥ 300 px per side, aspect ratio `2:5` to `5:2`; `last_frame` requires `first_frame` |
| Prompt length | up to **52,000 English chars** or 22,000 non-English chars (`E/52000 + N/22000 <= 1`); combine positive & negative directives in the main prompt |
| Native audio | Always integrated (dialogue, SFX, ambience — no mute toggle) |
| Not in 4.5 Preview | no Omni/multi-reference, no Motion Control, no separate `negative_prompt` field |

---

## 2. Draft-Mode Workflow (`480p` → `1080p`)

1. **Generate draft:** Run Text-to-Video or Image-to-Video with `resolution: "480p"`.
2. **Inspect:** Verify framing, pacing, transitions, and audio in the 480p output.
3. **Render final cut (within 14 days):** Submit a new `kling-4.5-preview` request with `draft_task_id: "<480p-job-id>"` and `resolution: "1080p"` (omit `prompt`, `references`, `seconds`, and `aspect_ratio` — inherited 1:1 from the draft).
4. **Billing:** Draft (`480p`: $0.049/s promo) and Final Cut (`1080p`: $0.197/s promo) are billed separately.

---

## 3. Prompting Long Scenes & Keyframes

### 3.1 Text-to-Video (3–45s)
- **Chronological beats over keywords:** Describe location, main subject, sequential actions, camera movement, lighting, and desired audio/dialogue.
- **Length & ratio control:** Explicit `seconds` and `aspect_ratio` parameters override prompt text. When using `seconds: "auto"` or `aspect_ratio: "adaptive"`, include explicit cues (e.g., *"15-second 9:16 vertical clip"*).
- **Inline avoidances:** Because there is no separate `negative_prompt` field, place clear avoidances at the end of the prompt (e.g., *"Avoid abrupt cuts, distorted limbs, and text overlays."*).

### 3.2 First Frame & First+Last Frame
- A text prompt is **mandatory** for Image-to-Video in Kling 4.5 Preview.
- Explicitly describe **how** the scene transitions from the opening frame into action (and smoothly into the `last_frame` pose), preserving face, wardrobe, lighting, and camera continuity:
  > Photorealistic fashion commercial. Start from the model in the opening frame, keeping her facial features, outfit, and warm studio light consistent as she turns smoothly toward the window and settles naturally into the closing pose. Slow dolly-in, subtle fabric rustle and soft room ambience. Avoid abrupt cuts or unnatural motion.

---

## 4. Cost Note
- **480p Draft:** $0.049/s promo (list $0.066/s) → 10s = **$0.49**
- **1080p Final:** $0.197/s promo (list $0.246/s) → 10s = **$1.97**, 45s = **$8.87**
- When using `seconds: "auto"`, always specify a duration in the prompt — otherwise Kling 4.5 Preview defaults to **30 seconds**.
