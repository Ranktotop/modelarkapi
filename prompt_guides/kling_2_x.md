# Kling 2.x Prompting Guide

**Scope:** `kling-2.6` (`kling-v2-6`: native audio, I2V Voice Control `<<<voice_n>>>`, Motion Control) & `kling-2.5-turbo` (`kling-v2-5-turbo`: fast silent T2V/I2V).

> **Core Rule:** Kling 2.x renders **one continuous take of exactly `5` or `10` seconds** (no Multi-Shot, no Elements, no 4K). Keep each take to one location, 1–2 characters, and one clear beat. On `kling-2.6`, **native audio, Voice Control, and First+Last Frame all require `1080p`** (and First+Last Frame is always silent).

---

## 1. Specs & Mandatory 1080p Rules

Both models route through Kling's **Legacy API** via the proxy.

| Feature | `kling-2.6` (`kling-v2-6`) | `kling-2.5-turbo` (`kling-v2-5-turbo`) |
|---|---|---|
| Duration (`seconds`) | **`5` or `10`** only | **`5` or `10`** only |
| Resolution (`quality`) | `720p` (`standard`/`std`), `1080p` (`pro`) | `720p` (`standard`/`std`), `1080p` (`pro`) |
| Aspect ratio | T2V: `16:9`, `9:16`, `1:1`; I2V: from `first_frame` | Same |
| Native audio (`generate_audio`) | Yes — **`1080p` only** (default off) | No (silent only) |
| Voice Control (`<<<voice_n>>>`) | **I2V (`first_frame`) only**, `5`/`10`s, **`1080p`**, audio on, max **2** voices | No |
| Keyframes | `first_frame`; `first_frame`+`last_frame` (**`1080p` & silent only**) | `first_frame`; `first_frame`+`last_frame` (**`1080p` only**) |
| Motion Control | Yes (no Elements/face-binding; cheaper than 3.0) | No |
| Multi-Shot / Elements / 4K | No | No |
| Prompt / `negative_prompt` | ≤ **2500 chars** each | ≤ **2500 chars** each |
| Dialogue languages | **Chinese (`zh`) & English (`en`) ONLY** (others auto-translate to English) | — |

- **Proxy `parameter_policy`:** `strict` returns `400` on 1080p/silent-First+Last violations; `adapt` auto-upgrades to `1080p` and disables audio on First+Last Frame (reporting the change).
- **`std` (`720p`) vs `pro` (`1080p`):** `std` is faster/cheaper with softer colors (portraits, animals, heavy motion); `pro` gives sharper detail, steadier camera, richer composition (architecture, landscapes) and is mandatory for 2.6 audio and First+Last Frame.
- **Model choice:** `kling-2.5-turbo` for cheap silent drafts/moodboards; `kling-2.6` (`1080p`) for 5/10s audio/dialogue/singing/SFX or persistent I2V Voices; `kling-3.0` (`kling_3_0.md`) for multi-shot, >10s, Elements, 4K, or `ja`/`ko`/`es` dialogue.
- **Deprecated (never emit):** `camera_control`, Motion Brush, `cfg_scale`, Video Extension, `last_frame` alone.

---

## 2. Proxy Tasks & Prompt Formulas

- **Tasks:** `text_to_video`, `image_to_video`, `first_last_frame`, `motion_control` (2.6 only).
- **Fields vs. prompt:** Set `seconds` (`5`/`10`), `resolution`/`quality`, `aspect_ratio` (T2V only), `generate_audio` (`sound: on/off`), `negative_prompt`, Voice refs (`{"type":"voice","asset_id":"asset-kling-voice-<id>"}` → `voice_list`). Never write unsupported durations (`"7-second clip"`), `"4K"`, aspect ratio text, or cut cues (`"cut to"`) in `prompt`.
- **Pacing:** `5s` = 1 simple movement; `10s` = 1 movement with resolution or 2 brief beats. **Always use `10s` for dialogue or singing** for complete, stable output.
- **Official Formulas:**
  - **Silent T2V (`2.5-turbo` & silent `2.6`):** `Subject (short sentences: hair, clothes, pose) + Movement (fits 5–10s) + Scene (fg/bg) + (Camera + Lighting + Atmosphere)`
  - **I2V (`first_frame`):** `Subject + Movement, Background + Movement …` — Image supplies scene/ratio; prompt **motion only** (+ audio on 2.6). Always name subject + action (`"Mona Lisa puts on sunglasses with her hand, and a ray of light appears in the background"` — bare `"Put on sunglasses"` causes random pans or static clips). Contradicting the image triggers cuts.
  - **Audio (`2.6`):** `Scene + Element (Subject) + Movement + Audio (Dialogue/Singing/SFX/Pure Music) + Other (Style/Emotion/Camera)`. Focus on **one core audio theme** (avoid stacking dense ambiences + complex speech).
  - **Voice Control (`2.6` I2V):** `Scene + [Element (desc)<<<voice_n>>>] + Motion + Audio + Others`
- **Camera, lighting & limits:** One natural-language camera move per take (`ultra-wide`, `close-up`, `telephoto`, `low-angle`, `high-angle`, `aerial`, `bokeh`, `slow subtle zoom in`, `circling shot`, `slowly advances forward`). Light: `Source + Direction + Color + Target` (`ambient`, `morning light`, `sunset`, `Tyndall effect`, `artificial`). Regional words (`Oriental mood`/`China`/`Asia`) bias style heavily; split-screen works (`"4 camera angles, representing spring, summer, autumn, and winter"`). Weak on exact counts and complex bounce/projectile physics.

---

## 3. Native Audio & Dialogue (`kling-2.6`, `1080p`)

Requires `generate_audio: true` + `resolution: "1080p"`. Supports on-camera speech, voiceover (`(No characters, just narration)`), multi-person dialogue, singing/rap, instrumental music, SFX, ambience.
- **Language & casing:** `zh` & `en` ONLY. Lowercase normal English words; **UPPERCASE acronyms and proper nouns** for accurate pronunciation.
- **Dialogue formula:** `"Sentence" + Emotion + Speech Speed + Tone + Character Label` (use quotes to delimit spoken/audio content).

### Four Official Dialogue Rules (P1–P4)
| Rule | Correct | Wrong |
|---|---|---|
| **P1 Structured Naming** | `[Character A: Black-suited Agent]` / `[Character B: Female Assistant]` throughout | `[Agent] says … Then he says …` |
| **P2 Visual Anchoring** | `The agent slams his hand on the table. [Black-suited Agent, angrily shouting]: "Where is the truth?"` | Speech with no visible action |
| **P3 Audio Details** | `[Agent, raspy, deep voice]` vs `[Assistant, clear, fearful voice]` | `[Man]` … `[Woman]` |
| **P4 Temporal Control** | `[Agent]: "Why?" Immediately, [Assistant]: "Because it's time."` (+ optional `this is when the speaker switches`; listener: `During this, [Name] remains silent.`) | Consecutive lines without turn cue |

### Trigger Vocabulary & Audio Formulas
- **Speaking:** `speaking`, `asking`, `telling`/`narrating`, `explaining` · **Volume/Clarity:** `whispering`, `softly speaking`, `clearly speaking`, `crisp voice` · **Timbre:** `hoarse voice`, `deep voice`.
- **Singing (`10s`):** `"Lyrics" + Singing Style (pop, opera, country) + Accompaniment + Emotion`; triggers: `singing`, `loud singing`, `vibrato`, `falsetto`, `high-pitched`, `gentle singing`.
- **SFX:** `[Object: Wooden Door] suddenly [Action: Slams] + [Sound Effect: Bang]` · **Music:** `Instrument + Genre + Emotion` (`Piano performance + jazz + melancholy`) · **Background:** `Background: Soft beauty BGM playing.`
- **Excluding audio:** `generate_audio: false` for silent output; with audio on, append `"No background music, only [ambience]."` or `"No dialogue, no voice-over."`

---

## 4. Voice Control (`kling-2.6` I2V Only)

Binds a Custom Voice (5–30s clean single-speaker audio or Kling 2.6 audio video) or Preset Voice via `/v1/assets` → `{"type":"voice","asset_id":"asset-kling-voice-<id>"}`.
- **Hard rules:** **I2V (`first_frame`) only** (no T2V), `5`/`10`s, **`1080p`**, `generate_audio` auto-enabled by proxy, max **2 voices** (3+ degrades quality), `zh`/`en` only, weaker consistency in singing. TTS/Lip-Sync IDs (`oversea_male1`) are **invalid** (separate namespace).
- **Proxy syntax (Legacy):** `<<<voice_1>>>`, `<<<voice_2>>>` in reference order (**NOT** `@VoiceName`). Simpler is better: `The man<<<voice_1>>> said: "Hello"`. Passing + referencing a voice bills as "with specified voice".
- **Placement:** Directly after `[Character]` and before `:` → `[Teacher]<<<voice_1>>>: "Turn to page 20." [Student]<<<voice_2>>>: "Okay, teacher."`

### Forbidden Voice Patterns (Never Output)
| Error | Invalid Pattern |
|---|---|
| No character | `[<<<voice_1>>>] calmly says: "Welcome..."` |
| Shared voice | `[Guard A]<<<voice_1>>> ... [Guard B]<<<voice_1>>>` |
| After dialogue | `[A]: "Line A." [B]: "Line B." <<<voice_1>>>` |
| Detached before character | `<<<voice_1>>>. [Character]: "Dialogue"` |
| Inside quoted speech | `[Protagonist]: "I've decided <<<voice_1>>> to leave."` |
| Bound to SFX/object | `[police siren]<<<voice_1>>> wailing` |
| Bound to silent character | Tagging a non-speaking character |
| Timbre conflict | Contradicting the bound voice's age/gender/pitch in text (prompt emotion/pace only) |

---

## 5. First/Last Frame, Motion Control & Negative Control

- **First+Last Frame:** `1080p` only (`2.6` silent). Pick two visually similar images with the same theme so 5–10s motion stays smooth without a shot switch; prompt only the transition (`"Camera zooms out slowly, the girl smiles"`).
- **Motion Control (`2.6`):** Same rules as `kling-3.0` (`kling_3_0.md` §6) without Elements/face-binding and cheaper: full-body↔full-body / half-body↔half-body, uncut static-cam motion video (`3–30s`, or `≤ 10s` with `character_orientation: "image"` — **proxy default `"image"`, app default `"video"`**), 1 person (largest chosen), min 3s output. Prompt adds scene/extra objects (`"A corgi runs in, circling a girl's feet."`).
- **Negative control:** `negative_prompt` (≤ 2500) as short nouns (`blurry, distorted hands, extra fingers, watermark, subtitles`) + official Legacy recommendation to supplement with negative sentences in `prompt` (`"No subtitles, no background music."`).

---

## 6. High-Signal Examples

**Silent T2V (`kling-2.5-turbo`, 5s, 720p):**
```json
{"model":"kling-2.5-turbo","seconds":5,"resolution":"720p","aspect_ratio":"16:9",
 "prompt":"A medieval sailing ship cuts through dark water on a foggy night. Bright moonlight breaks through clouds onto wet sails. Camera slowly advances toward the bow. Cold blue palette, eerie atmosphere.",
 "negative_prompt":"blurry, text, watermark"}
```

**Two-Speaker Dialogue P1–P4 (`kling-2.6`, 10s, 1080p):**
> Dialog: [Caucasian male host] sits before a microphone, leaning forward. [Caucasian male host, steady voice] says: "today we welcome dr. SARAH MILLER from STANFORD AI lab. sarah, your neural network research is groundbreaking." During this, [African-American female guest] remains silent. Immediately, [African-American female guest] lifts her chin, holding her mic. [African-American female guest, gentle voice] says: "thank you for having me." Medium two-shot, subtle zoom-in, quiet studio ambience, no background music.

**Voiceover (`kling-2.6`, 10s, 1080p):**
> At a stadium final under dazzling floodlights, stands roar. (No characters, just narration) [Narrator, excited male voice] as the ball hits the net: "the game is over!" Background: fans erupt in cheers, goalkeeper POV.

**I2V + Two Bound Voices (`kling-2.6`, 10s, 1080p):**
```json
{"model":"kling-2.6","task":"image_to_video","seconds":10,"resolution":"1080p",
 "references":[{"type":"image","role":"first_frame","url":"https://.../platform.png"},{"type":"voice","asset_id":"asset-kling-voice-111"},{"type":"voice","asset_id":"asset-kling-voice-222"}],
 "prompt":"Family farewell on a train platform. [Father]<<<voice_1>>> lowers his head and says, \"the train is about to depart.\" Immediately, [Daughter]<<<voice_2>>> wipes away tears and replies, \"dad, please don't go.\" Sorrowful tone, medium shot, quiet station ambience."}
```

**First+Last Frame (`kling-2.6`, 5s, 1080p, Silent):**
```json
{"model":"kling-2.6","task":"first_last_frame","seconds":5,"resolution":"1080p",
 "references":[{"type":"image","role":"first_frame","url":"https://.../girl_close.png"},{"type":"image","role":"last_frame","url":"https://.../girl_wide.png"}],
 "prompt":"The camera zooms out slowly, the girl smiles and tucks her hair behind her ear."}
```

---

## 7. Failure Modes & Fixes

| Symptom | Cause | Fix |
|---|---|---|
| `400` on duration (e.g., `7s`) | Only `5` or `10` allowed | Set `seconds` to `5` or `10` |
| `400` / adapted on audio or First+Last | Both require `1080p`; 2.6 First+Last is silent | Use `1080p`; dub First+Last with `kling-video-to-audio` or use 3.0 |
| Voice rejected / wrong speaker | No `first_frame`, `720p`, >2 voices, TTS ID, or bad tag placement | I2V + `1080p` + ≤ 2 `asset-kling-voice-*`; place `[Name]<<<voice_n>>>:` |
| Speech translated to English | Non-`zh`/`en` language | Use `zh`/`en` or `kling-3.0` |
| Clipped speech / unstable singing | `5s` too short | Switch to `10s`; shorten lines |
| One speaker delivers both lines | Missing P4 turn cue | Add `"Immediately,"` / `"this is when the speaker switches"` |
| Static I2V / cut / wrong count | Missing subject, image conflict, count insensitivity | Prompt `Subject + Movement` matching image; fix count in `first_frame` |
