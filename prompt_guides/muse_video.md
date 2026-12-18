# Meta Muse Video 2 Prompting Guide

**Updated: 2026-12-18**  
**Scope:** Meta Model API `muse-video-2.0` for text-to-video, image/reference-to-video (up to 20 images, 5 videos, 5 audio files), video editing, and seamless clip continuations (`extend` / `previous_video`) with native synchronized audio.

> **Core Rule:** Describe **only what is visible and audible** in the clip — positively phrased like a clear camera and directing brief. Assign every reference asset an explicit role using case-sensitive tags (`@Image1`, `@Video1`, `@Audio1`).

---

## 1. Key Specifications (Meta Model API)

| Property | Value |
|---|---|
| Model | `muse-video-2.0` |
| Duration | `4` to `30` whole seconds (default `10`; sweet spot ~10s) |
| Resolution & format | Fixed **`720p`** at **24 fps** (H.264 MP4 + AAC audio) |
| Aspect ratios & pixel sizes | `16:9` (`1280x720`, default), `9:16` (`720x1280`), `4:3` (`960x720`), `3:4` (`720x960`), `1:1` (`720x720`), `21:9` (`1680x720`) |
| Native audio | Always enabled (dialogue, SFX, ambience, and music in one pass — no mute toggle) |
| References | up to **20 images** (≤ 50 MB), up to **5 videos** (MP4/MOV, exact 24 fps, exact output pixel size, ≥ 4s each, ≤ 30s total), up to **5 audios** (MP3/WAV/OGG/FLAC/M4A, ≤ 128 MiB total) |
| Not supported | no separate `first_last_frame` slot (keyframes use `reference_images`), no `seed`, no `negative_prompt`, no `watermark`, no `return_last_frame` |

---

## 2. Modes & Hard Constraints

1. **Text-to-Video (`text_to_video`):** One clear action or a small number of beats per clip. Break longer scripts into ~10s clips chained via `extend`.
2. **Image-to-Video (`image_to_video`):** The opening image is passed as `@Image1`. Explicitly state that the clip opens directly on `@Image1`, then describe motion and camera movement.
3. **Reference-to-Video (`reference_to_video`):** Up to 20 images, 5 videos, and 5 audios.
   - Tags are **case-sensitive** and 1-indexed per media type: `@Image1`, `@Image2`, …, `@Video1`, …, `@Audio1`, ….
   - **Never reference an unattached tag** (e.g., `@Image3` when only 2 images are attached) — Meta rejects the request immediately with HTTP 400.
   - Control opening, midpoint, and closing keyframes via `reference_images` (e.g., *"Open on @Image1 ... reach @Image2 around 5 seconds ... end on @Image3"*).
4. **Video Editing (`edit`):** Base video (`base_video`) is passed as `@Video1`. Duration and ratio come from explicit request parameters — match both to the source clip for a same-length edit.
5. **Continue / Extend (`extend`):** Continues `base_video` (via `previous_video`) seamlessly from the last frame.
   - **Returns only the newly generated continuation clip** (not the stitched sequence).
   - Refer to the prior footage as **`the previous video`** and describe only what happens next.
   - Completed `muse-video-2.0` jobs can be extended directly by `task_id` without re-uploading.

---

## 3. Prompting Best Practices

```text
[Subject & References] + [Setting & Action] + [Camera & Shot Size] + [Quoted Dialogue] + [Audio/Music Direction]
```

- **Describe only sight and sound:** Omit production notes (*"add title later"*, *"cut here"*) or they may bleed into the image.
- **Use positive phrasing:** *"wearing a dark blue suit"* instead of *"not wearing scrubs"*.
- **Name characters once:** Introduce *"Maya from @Image1"*, then refer to *"Maya"*.
- **Multi-angle character sheets** (front, side, back, close-up) hold identity and wardrobe far better than a single photo.
- **Anchor environments explicitly:** Write *"The whole scene takes place in @Image2"* so a location reference is not rendered as a framed picture on a wall.
- **On-screen text:** Put exact wording in double quotes along with its physical surface (e.g., `The sign reads exactly "OPEN 24 HOURS".`).

### Dialogue, Voices & Verbatim Audio Copy
- **Dialogue:** Put spoken lines verbatim in double quotes with speaker attribution (include each spoken line only once):
  > Maya from @Image1 speaks with the voice of @Audio1 and says in German: "Wir fahren sofort los."
- **No speech / no music:** Explicitly specify `no speech` and/or `no music` when pure ambience is wanted.
- **Copy source audio 1:1 (new clips & edits only — not `extend`):** Append one of these exact final lines on its own line:
  ```text
  Copy the audio from @Audio1 as is.
  Keep @Video1's original audio unchanged.
  ```

### Strict Input-Video Requirements (`edit` / `extend`)
External input videos are **not** auto-transcoded by Meta:
- Container: **MP4** or **MOV**, **exact 24 fps**, **exact target pixel dimensions** (e.g., `1280x720`), rotation baked into pixels (no rotation metadata), **≥ 4s** per clip, **≤ 30s** total.
```bash
ffmpeg -i input.mov -vf "scale=1280:720,fps=24" -c:v libx264 -c:a aac -ac 2 out.mp4
```

---

## 4. Cost Note
`muse-video-2.0` bills **$0.08/s for output video** plus **$0.08/s for input video** (`reference_videos` and `previous_video`). Reference images, audio references, and native output audio cost nothing extra.
