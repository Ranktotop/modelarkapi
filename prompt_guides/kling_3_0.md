# Kling 3.0 Prompting Guide

**Scope:** `kling-3.0` (`kling-v3`) & `kling-3.0-turbo` — T2V, I2V, First/Last Frame, Multi-Shot, native audio/dialogue, Elements (`<<<element_n>>>`), Motion Control.

> **Core Rule:** Set structure first (unbroken take vs. custom `shots[]`), bind each character to a fixed name or `<<<element_n>>>`, sequence visible beats with subject-synced camera, and attribute every spoken line with turn cues.

---

## 1. Specs & Hard Limits

| Feature | `kling-3.0` (`kling-v3`) | `kling-3.0-turbo` |
|---|---|---|
| Proxy route | Legacy `/v1/videos/{text2video,image2video}` (`model_name=kling-v3`); Motion `/v1/videos/motion-control` | New API `/{text,image}-to-video/kling-3.0-turbo` |
| Duration (`seconds`) | `3–15` whole seconds | `3–15` whole seconds |
| Resolution | `720p` (`standard`/`std`), `1080p` (`pro`), `4k` | `720p`, `1080p` (no 4K) |
| Aspect ratio | T2V: `16:9`, `9:16`, `1:1`; I2V: from `first_frame` | Same |
| Multi-Shot | 1–6 shots (`multi_prompt` or `shot_mode=intelligence`) | 1–6 shots (`shot n, m, words;` auto-built from `shots[]`) |
| Keyframes | `first_frame`; `first_frame`+`last_frame` (never `last_frame` alone) | `first_frame` only |
| Elements | Max **3**, **requires `first_frame`** (or first+last) | No |
| Native audio | Yes (`generate_audio` → `sound: on/off`) | **Unverified:** capability map lists audio, but schema/proxy expose no toggle |
| Motion Control | Yes (no 4K, no `generate_audio`, original sound only) | No |
| `negative_prompt` | Yes (Legacy, ≤ 2500 chars) | No |
| Prompt limits | ≤ **2500 chars**; ≤ **512 chars**/shot | ≤ **3072 chars** (rec. ≤ 2500); ≤ **512 chars**/shot |
| Dialogue langs | `zh`, `en`, `ja`, `ko`, `es` + code-switching & accents (Cantonese, Sichuanese, US/UK/Indian EN); others (e.g., German) auto-translate to English | Not documented |
| Voice IDs (`voice_list`) | Not exposed for 3.0 in proxy — use an **Element with a pre-bound voice** | No |

**Non-existent (never emit):** `cfg_scale`, `camera_control`, Master Shots, >15s gen (Motion Control input ≤ 30s only), Turbo `last_frame`/Elements.
**Drafting:** Test T2V in `kling-3.0-turbo` (`720p`), then render master in `kling-3.0` (`1080p`/`4k` + `generate_audio`).

---

## 2. Mode Routing & Parameter Mapping

- **Tasks:** `text_to_video` · `image_to_video` (`first_frame`) · `first_last_frame` (3.0; combinable with `multi_shot` & ≤ 3 Elements) · `multi_shot` (+ `first_frame` & ≤ 3 Elements on 3.0) · `motion_control` (3.0). Route non-first-frame refs, off-frame Elements, video edits, or video camera/style refs to `kling_omni.md`.
- **Proxy default:** Multi-Shot activates only on `task: "multi_shot"` (`text_to_video` on `kling-3.0` is single-shot, unlike Kling's new API where `multi_shot` defaults ON).

| Proxy Field | Values → Kling (Legacy / New) | Prompt Rule |
|---|---|---|
| `seconds` | `3–15` → `duration` (str) / `settings.duration` (int) | Omit total duration from prose |
| `resolution` / `quality` | `720p`/`1080p`/`4k` (`standard`/`pro`) → `mode` (`std`/`pro`/`4k`) / `settings.resolution` | Omit "4K"/"8K"/"ultra HD" |
| `aspect_ratio` | `16:9`, `9:16`, `1:1` → `aspect_ratio` / `settings.aspect_ratio` | T2V only; omit in I2V & prose |
| `generate_audio` / `negative_prompt` | `bool` → `sound` (`on`/`off`) · ≤ 2500 chars (3.0) → `negative_prompt` | Primary avoidances go in `prompt` |
| `shots` / `shot_mode` | 1–6 × `{prompt ≤ 512, seconds ≥ 1}` → `multi_prompt` / `shot n, m, words;` · `customize` (def.) / `intelligence` → `shot_type` | `sum(shots[].seconds)` == `seconds` |
| `references` / `watermark` | `first_frame`/`last_frame`/`element`/`subject`/`motion` → `image`/`image_tail`/`element_list` · `watermark_info` | Element order = `<<<element_n>>>` |

---

## 3. Prompt Formulas, Camera & Narrative Rules

- **T2V:** `Subject (description) + Movement + Scene (description) + (Camera + Lighting + Atmosphere)`
- **I2V:** `Subject + Movement, Background + Movement …` (Image supplies scene/ratio; prompt ONLY motion + audio. Name subject + action—`"Mona Lisa puts on sunglasses with her hand"`, not bare `"put on sunglasses"`. Contradicting the image triggers cuts.)
- **With Audio:** `Scene + Element (Subject) + Movement + Audio (Dialogue/Singing/SFX/Music) + Other (Style/Emotion/Camera)`
- **Recommended order:** (1) Structure (`"one continuous long take without any cuts"` or `shots[]`), (2) Location + light (`Source + Direction + Quality + Color + Target`), (3) Cast (fixed names + 2–3 traits or `<<<element_n>>>`), (4) Chronological beats (cause → effect; externalize emotion), (5) Audio/Dialogue, (6) One style (`Oriental mood`/`China`/`Asia` bias aesthetics).
- **Craft:** 1500–2000 chars of simple chronological English sentences work well for 15s (keep only quoted speech in target language). Timestamps (`"At the 4th second…"`, `[00:00 - 00:02]`) are soft pacing cues (≥ 3s apart), not frame-exact cuts.
- **Text & limits:** Preserves `first_frame` logos/signage; quote short new text (1–3 words, ALL CAPS: `"KLING"`). Weak on exact counts (`"10 puppies"` — lock via `first_frame`) and bounce/projectile physics.
- **Camera:** `[Shot Size] + [Angle] + [One Move] + [Subject Relation] + [Reveal]`. Sync camera in long takes (`"tracks her walking, freezes when she pauses"`). Avoid `"cinematic"` alone, conflicting moves, or `"cut to"` in single-shot mode.

---

## 4. Multi-Shot & Elements

### Multi-Shot (`task: "multi_shot"`)
- `shot_mode: "customize"` (def.) = **strict** adherence to `shots[]`; `"intelligence"` = **advisory** (single `prompt`, inline `Shot 1 (2s):` hints; model may collapse to 1 shot).
- **Hard rules:** `1–6` shots, integer `seconds ≥ 1`, sum **must equal** `seconds` (omit top-level `seconds` to auto-sum; mismatch = `400`), each `prompt ≤ 512 chars`.
- **Native new-API/Turbo syntax:** `shot n, m, words;` with standard semicolons (`m` has **no** `"s"`, e.g. `shot 1, 3, wide shot...;`; ignored if `multi_shot=false`). **Via proxy, pass `shots[]`** (compiled to `multi_prompt` on 3.0 or `shot n, m, words;` on Turbo).
- **Self-contained shots:** Repeat per shot: shot size + 1 camera move, fixed name/`<<<element_n>>>`, 1 action, speaker + line, audio changes. Pacing: `1s` insert, `2s` brief beat, `3–4s` 10–12 word line + reaction, `5+s` mini-scene. Never split a line across cuts.

### Elements (`kling-3.0` Only)
- **Types** (`/v1/assets`, name ≤ 20 chars, desc ≤ 100 chars): **Video Character** (3–8s, 1080p, 16:9/9:16 realistic humanoid; look + swappable voice) or **Multi-Image** (1 frontal + 1–3 views; optional 5–30s voice). Ref: `{"type":"element","asset_id":"asset-kling-element-<id>"}`.
- **Proxy syntax (CRITICAL):** Use Legacy **`<<<element_1>>>`, `<<<element_2>>>`, `<<<element_3>>>`** in reference order (**NOT** `@Name`). Add a role anchor: `<<<element_1>>> (the courier)`.
- **Rules:** Max 3; **requires `first_frame`**; elements **must appear in `first_frame`** (else use `kling-3.0-omni`). Never re-describe static appearance (prompt state/action only). If voice is pre-bound, omit vocal timbre—prompt emotion/pace only. Avoid substring/token name collisions (`@Zhang`/`@ZhangSan`, `@gmail`).

---

## 5. Audio, Dialogue & Negative Control

- **Dialogue formula (`generate_audio: true`, 3.0):** `"Sentence" + Emotion + Speech Speed + Tone + Character Label`. Formats: `Mom (softly, surprised): "Wow..."` · `[Agent, raspy, deep voice]: "Don't move."` · `Voiceover (lazy French female voice, British accent, slow pace): "Bathe in golden hour."` (repeat as `Voiceover:`).
- **Four Official Rules (P1–P4):**
  - **P1 Fixed Names:** Reuse exact speaker label; never drift to pronouns.
  - **P2 Visual Anchoring:** Visible action before speech (`The agent slams the table. [Agent, shouting]: "..."`).
  - **P3 Distinct Timbre:** Distinct voice profile per speaker (unless pre-bound element voice).
  - **P4 Turn Markers:** Use `"Immediately,"` (+ optional `"this is when the speaker switches"`); non-speakers: `"During this, [Name] remains silent."` Supports 3+ speakers when every line is attributed.
- **Lang & casing:** Tag language/accent on speaker (`Boy (casual, Korean): "..."`, `Indian accent`). Lowercase normal English words; UPPERCASE acronyms/proper nouns.
- **SFX / Music / Ambience:** SFX = `Source (Action/Object) + State + Sound` (`[Wooden door] slams + bang`); Music = `Instrument + Genre + Emotion` (`soft French piano BGM`); Ambience = standalone sentence (`Background: faint AC hum`). Quote audio cues; write `"No background music."` if unwanted; budget ample seconds for dialogue/singing.
- **Negative control:** Put primary avoidances in `prompt` (`"No subtitles, no on-screen text, no background music."`), preferring positive phrasing (`"one continuous long take"`, `"alone in frame"`). Use `negative_prompt` (3.0) supplementally (`subtitles, watermark, extra fingers, blurry`).

---

## 6. First/Last Frame & Motion Control (`kling-3.0`)

- **First+Last Frame:** Keep start/end images visually close (dissimilar frames jump-cut); prompt only the **transition path**. Up to 3 visible Elements allowed.
- **Motion Control (`task: "motion_control"`):** `subject` image + `motion` video + optional max **1 `element`** (**face identity only**, forces `video` orientation).
  - `provider_options.kling.character_orientation`: `"image"` (**proxy default**, video ≤ `10s`, camera controllable in prompt) OR `"video"` (app default, video ≤ `30s`, copies motion, expression, orientation **and camera**). `keep_original_sound`: `"yes"|"no"`.
  - Output follows extractable motion (min `3s`, billed on output; omit `seconds`). No `4k`, no `generate_audio`.
  - **Inputs:** Match framing (full↔full, half↔half); uncut static-cam video, 1 person (largest chosen), moderate speed, unobstructed head/body, room around subject. Element faces: frontal+side (turns), neutral+smiling, or Video Element for complex expression.
  - **Prompt:** Never describe reference motion; prompt setting, added objects (`"A corgi circles her feet"`), look (if no element), and camera (only if `orientation="image"`).

---

## 7. High-Signal Examples

**Custom Multi-Shot Dialogue (`kling-3.0`, 10s):**
```json
{"model":"kling-3.0","task":"multi_shot","seconds":10,"resolution":"1080p","aspect_ratio":"16:9","generate_audio":true,"shots":[
  {"seconds":3,"prompt":"Wide shot, green train carriage in afternoon light. Mike (grey sweater) and Cindy (red scarf) sit opposite by the window. Soft train rattle."},
  {"seconds":3,"prompt":"Close-up of Cindy looking out, chin on hand. Cindy (curious, soft voice): \"Where are we going?\" During this, Mike remains silent."},
  {"seconds":3,"prompt":"Close-up of Mike smiling at Cindy. Immediately, Mike (warm, calm voice): \"Somewhere it's summer all year.\""},
  {"seconds":1,"prompt":"Wide shot of Mike and Cindy smiling across the table, train rattling on. No background music."}]}
```

**Long Take T2V (`kling-3.0`, 12s):**
> One 12-second cinematic long take with no cuts. Rainy night market alley, neon on puddles. Camera follows the courier (woman, yellow raincoat, delivery box) in a steady medium shot from behind, tracking in sync. At the 4th second she stops at a skewer stall, camera freezes in sync, vendor hands her a bag. At the 8th second she turns, camera pushes to close-up; out of breath, she says "last delivery tonight." Final seconds: she pulls up her hood and exits frame. Sizzling grill, dripping rain, distant scooters, no music.

**I2V + Element (`kling-3.0`, 8s):**
```json
{"model":"kling-3.0","task":"image_to_video","seconds":8,"generate_audio":true,
 "references":[{"type":"image","role":"first_frame","url":"https://.../office.png"},{"type":"element","asset_id":"asset-kling-element-123"}],
 "prompt":"Camera arcs in front of <<<element_1>>> (woman at desk); she looks up and smiles warmly. Quiet office ambience, keyboard clicks, no music."}
```

**Code-Switching (8s rec.):**
> Night rooftop, city lights, breeze. Girl leans on railing; boy hands her a cola can. Boy (casual, Korean): "숙제 다 했어?" Immediately, girl (sighing, English): "exams are scary." Boy (gentle, Korean): "걱정 마." Medium two-shot, slow push-in, night wind, no music.

**Motion Control (`kling-3.0`):**
```json
{"model":"kling-3.0","task":"motion_control","resolution":"1080p","prompt":"Girl in white tank top and denim skirt on a sunny rooftop. A corgi circles her feet.",
 "references":[{"type":"image","role":"subject","url":"https://.../girl.png"},{"type":"video","role":"motion","url":"https://.../dance.mp4"},{"type":"element","asset_id":"asset-kling-element-123"}],
 "provider_options":{"kling":{"character_orientation":"video","keep_original_sound":"yes"}}}
```

---

## 8. Failure Modes & Fixes

| Symptom | Cause | Fix |
|---|---|---|
| `400`: shot sum ≠ `seconds` / >512 chars | Bad shot math or length | Match `seconds` to sum (or omit); trim shot ≤ 512 |
| Multi-Shot outputs 1 take / unwanted cuts | `intelligence` collapsed; or cut words/image conflict | Use `customize` + `shots[]`; for 1 take write `"one continuous long take"`, sync cam |
| Wrong speaker / 1 speaker says both | Pronouns or missing turn cue | P1–P4: fixed names, action first, `"Immediately,"`, `"remains silent"` |
| Speech translated to English | Unsupported lang (e.g., German) | Use `zh`/`en`/`ja`/`ko`/`es`, or dub separately |
| Elements rejected / drift / bad bound voice | Missing `first_frame`, element absent, look/timbre conflict | Keep element in `first_frame` (or use Omni); delete look & timbre text |
| First/Last jump-cut / Turbo ignores channel | Frames too different; Turbo lacks `last_frame`/Elements | Closer frames + transition prompt; switch to `kling-3.0` |
| Motion Control clipped / static cam / `1301` | Fast/cut video; proxy `orientation="image"`; policy block | Slower uncut static-cam video; set `orientation:"video"`; revise prompt/image |
