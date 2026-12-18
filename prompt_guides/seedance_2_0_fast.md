# Seedance 2.0 Fast Prompting Guide

**Scope:** ByteDance/Volcengine Doubao Seedance 2.0 Fast (`doubao-seedance-2-0-fast-260128`) — T2V, I2V, first/last frame, multimodal refs, video editing, and extension with native synchronized audio.

> **Core Rule:** Fast uses the **exact same prompt logic as the Seedance 2.0 series** (no special Fast keywords, weights, or negative syntax). Direct with **one visible main action + one camera move per shot**, use `Shot 1 / Shot 2 / Shot 3` instead of exact second timestamps, and lock each reference asset to one property.

---

## 1. Specifications & Hard Limits (Volcengine / ModelArk)

| Property | Verified Specification |
|---|---|
| Model ID | `doubao-seedance-2-0-fast-260128` |
| Resolution & fps | `480p` or `720p` (8-bit), `24 fps` — **no native 1080p/4K on Fast** |
| Duration | `4`–`15` whole seconds, or `duration: -1` (auto) |
| Aspect ratios | `16:9`, `4:3`, `1:1`, `3:4`, `9:16`, `21:9`, `adaptive` |
| Native audio | Enabled by default (`generate_audio: true`); Volcengine API outputs **mono** (despite dual-channel marketing — treat channel count as platform-dependent) |
| Reference caps | Up to `9` images, `3` videos (`≤15 s` combined), `3` audios (`≤15 s` combined). **Audio-only input is NOT allowed** — requires ≥1 image or video |
| Optimal asset budget | **4–5 functional assets** (1–2 character refs [headshot + full-body], 1 scene, 1 short motion/camera video, 1 audio). Maxing slots causes conflicts |
| Mutually exclusive modes | Dedicated `first_frame`, `first_frame + last_frame`, and multimodal `reference_*` cannot be arbitrarily mixed in the API |
| Prompt length & language | Max `1,000` English words / `500` Chinese chars (wrapper limits vary, e.g., Leonardo 5,000 chars). Official languages: ZH, EN, ES, ID, PT, JA (**German not officially supported** — write directions in English; attribute German dialogue explicitly) |
| `seed` & web search | No `seed` on Volcengine (third-party wrapper seeds are non-deterministic → plan Best-of-N). Optional `tools: [{"type": "web_search"}]` adds latency and does not replace visual specs |
| Fast-to-Final workflow | Iterate framing, action, and camera at `480p`/`720p` on Fast (change 1 variable/pass); finalize on Fast (`720p`) or run the winning directing plan on Seedance 2.0 Standard for higher resolution |

---

## 2. Master Formula & Task-Mode Phrasing

Separate **Space** (subjects, setting, props, light, palette, style) from **Time** (causal actions, reactions, camera move, cuts, rhythm, audio).

**Recommended order:** `Mode & Ref Manifest → Precise Subject → Visible Action → Scene & Spatial Relations → Shot Size/Angle + ONE Camera Move → Light & Palette → One Dominant Style → Audio/Dialogue (separate tracks) → Concrete Quality Goals → Targeted Constraints (3–6 failures max)`

- Set `model`, `resolution`, `ratio`, `duration`, `generate_audio`, `watermark` (`false` to remove API watermark), and asset `role` in API fields — never write `4K`, `8K`, or `60 fps` in prose.

### Critical Semantic Triggers
| Mode | Required Phrasing | Trap |
|---|---|---|
| **Ref Generation** | `Reference Image 1 for [property only]. Reference Video 1 for [motion/camera only]. Generate a new video...` | Explicitly exclude unwanted elements from video/audio refs |
| **Video Edit** | `Strictly edit Video 1. Replace / Add / Remove [X]... Preserve [all unmentioned regions, hand motion, camera, lighting, audio].` | **Never** write `"Reference Video 1"` when editing — it degrades into loose inspiration |
| **Extension** | `Extend Video 1 forward [or backward]. Continue same character, environment, camera, style, motion vector, and ambience. Then...` | Name Video 1 directly as target |
| **Combined** | `Reference Video 1 for [effect only]. Strictly edit Video 2: apply [effect] while preserving Video 2's character, wardrobe, camera, and dialogue.` | Clearly separate `Reference` (source) from `Strictly edit` (target) |

---

## 3. Subjects, Identity & References

- **Addressing:** Volcengine maps by array order (`Image 1`, `Video 1`, `Audio 1`); Dreamina uses `@Image 1`; wrappers vary (`[Image1]`/`@Image1`).
- **Binding:** Simple scenes: repeat asset with subject (`the woman in a red dress from Image 1`). Complex scenes: define uppercase labels once (`Define the tall man in Video 1 as POLICE OFFICER`) and reuse strictly — never swap between `man`/`he`/`officer`. Use 2–3 static non-conflicting traits.
- **Humans — Headshot + Full-Body, NO Collages:** Pass a clean, neutral frontal headshot (`Image 1` = face only) + separate full-body shot (`Image 2` = wardrobe/silhouette only), assigned separately and placed early. **Never use multi-view collages for humans** (causes duplicate/twin people; separate multi-angle images work for products).
- **>4 reference people:** Stability degrades above 4. Workaround: split into groups of `≤4`, pre-generate clean group images, and reference those.
- **Priority resolver** (linguistic tie-breaker, not weight syntax): `Priority: face identity > action continuity > camera path > set decoration.`

---

## 4. Action, Shots vs. Timestamps, Camera & Audio

### Action & Causality
- Formula: `Body part/object + concrete motion + speed + amplitude + force + transition + visible result`.
- **Small, smooth micro-motions** (`slow walk`, `slight head tilt`, `gentle hand raise`, `subtle breathing`) are most reliable. For explosive stunts, attach a short motion-ref video, split shots, describe causal physics (`push-off → airborne → contact → landing`), and simplify camera.
- Externalize emotions (`gaze drops, shoulders tremble slightly, fingers grip coat hem` vs. `sad`). State cause strictly before reaction.

### Shots vs. Timestamps (Crucial 2.0 Rule)
- **Use `Shot 1 / Shot 2 / Shot 3` chronologically**, NOT hard second ranges (`0–3s`). Volcengine's updated 2.0 guide warns exact timestamp enforcement is **unstable** and causes artifacts. Use soft timing (`briefly`, `after a short pause`, `on the next beat`, `near the end`); use ref audio/video + post-production for exact beat-sync.
- **Complexity budget:** `4–5 s` = 1 subject, 1 action, 1 camera move; `6–9 s` = 1–2 beats or 2 simple shots; `10–15 s` = 2–4 clear shots.
- **Extend vs. Cut:** Extend for continuous dialogue/motion in one place; generate separate clips + NLE cut for location swaps, chases, fights, or montages.

### Camera, Lighting, Style
- **One camera move per shot** (`Shot size + Angle + Start + ONE move + Speed + Endpoint/Focus`). Vocab: `extreme wide..macro`, `eye/low/high/overhead/aerial/OTS/POV/profile/underwater/ground-level`, `slow push-in`, `pull-back`, `pan`, `tilt`, `lateral tracking`, `follow`, `crane`, `orbit`, `locked-off`, `subtle handheld`, `rack focus`, `whip pan`, `dolly zoom`. Never stack conflicting moves. (Leave camera open only for ideation.)
- Specify physical light sources (`soft window light from camera left`, `warm tungsten practicals`, `hard top light`) and **one dominant style** + 1–2 material cues. Pre-stylize photoreal refs when targeting 2D/3D animation to prevent style drift. Use concrete quality targets (`clear facial structure, coherent object geometry, smooth motion`) instead of `masterpiece`/`8K`.

### Audio, Dialogue, Text & Constraints
- Separate tracks: `Dialogue`, `Foley`, `Ambience`, `Music`.
- **Dialogue:** Put lines in double quotes (Volcengine API recommendation). Name speaker, tone, volume; short speakable lines; 1 language/scene; separate shots for speaker switches. Non-English example: `The woman speaks in German, calmly and without subtitles: "Ich wusste, dass du kommen würdest."`
- **Voice ref:** `Reference Audio 1 for vocal timbre, pace, and restraint. Do not copy its words. New dialogue: "..."` (Also describe timbre/pitch/energy in words.)
- Optional Volcengine markers: `(music)`, `<SFX>`, `{dialogue}`, `【on-screen text】` (labeled blocks + quotes are more portable).
- **On-screen text:** State exact wording, font, placement, animation, and `no other text`; still imperfect → add final typography in post. Unwanted subtitles occur less often in landscape than portrait.
- **Constraints:** Only 3–6 failures that would ruin this shot; bloated negative lists dilute attention.

---

## 5. Mode Templates

- **T2V:** `"A matte-black espresso machine with brushed steel controls pours one slow espresso stream into a clear glass cup; steam curls upward as amber crema forms. Minimal modern cafe at dawn. Macro close-up at counter height, slow stable push-in ending sharp on crema and steel. Soft left window light, warm neutral palette, observational product film. Audio: quiet machine hum, liquid pour, soft cup resonance; no music. Constraints: stable geometry, no extra controls, no text, no logo, no watermark, no camera shake."`
- **I2V (image = look, prompt = motion):** `"Use Image 1 as exact character and composition reference. She blinks once, slowly glances toward the window, takes a quiet breath, and lightly tightens her fingers on the cup; soft breeze moves loose hair strands and curtain. Locked medium close-up, very subtle dolly-in, no cut. Preserve face, wardrobe, cup, room, and palette. No new objects, no text."`
- **First/Last Frame (separate API mode):** `"Begin exactly from first-frame image. The paper sculpture unfolds continuously from center outward with locked camera, settling into the exact last-frame composition. Preserve texture and lighting. No cut, no extra folds, no text."`
- **Motion / Camera / VFX Ref:**
  - *Motion:* `"Reference Video 1 for choreography, acceleration, pauses, and rhythm only; apply to the woman from Image 1. Exclude Video 1's dancer, wardrobe, room, camera, and text. Quiet concrete studio, medium-wide lateral tracking shot, soft overhead light. No duplicates, no subtitles."`
  - *Camera:* `"Reference Video 1 for camera height, path, speed, framing, and cut rhythm only. Subject: Image 1. Set: Image 2. Exclude Video 1's people, wardrobe, text, logos, location."`
  - *VFX:* `"Reference Video 1 for golden particle shape, density, trajectory, and dissipation only; apply around the flute player from Image 1, emerging on first note, orbiting once at shoulder height, then dissolving upward."`
- **Edit:** `"Strictly edit Video 1. Replace the perfume bottle with the cream jar from Image 1. Preserve exact hand contact, fingers, timing, camera path, background, lighting, shadows, audio, and all unmentioned regions. Keep jar geometry and label stable. Add nothing else."`
- **Extend:** `"Extend Video 1 forward. Continue same character, wardrobe, location, lighting, camera direction, walking speed, and ambience. She takes two slow steps, notices the open door on her right, pauses, and turns only her head toward it. Camera follows at same distance and settles behind her shoulder. No cut, no new character."`
- **Multi-Shot Dialogue:**
```text
Define the woman in Image 1 as MAYA and the man in Image 2 as LEON. Reference Image 3 for the train compartment.
Shot 1: Medium two-shot, eye-level, locked camera. MAYA stares at the rainy window, thumb rubbing her cup rim; LEON sits opposite, waiting. Quiet train rumble.
Shot 2: Cut to MAYA in medium close-up. She exhales, turns to LEON, and speaks softly in German: "Ich habe dir nicht die ganze Wahrheit gesagt."
Shot 3: Cut to LEON in close-up. Silent; jaw tightens, gaze drops to table as train enters a tunnel and window light fades.
Restrained European drama, cool rainy daylight. Preserve both identities/wardrobe. No subtitles, no music, no duplicates, no camera motion within shots.
```

---

## 6. Troubleshooting & Debunked Myths

| Failure | Fix |
|---|---|
| ID drift / face swap | Neutral headshot + full-body ref; bind early; constant uppercase labels; cut minor roles; remove style conflicts |
| Duplicate / twin people | Append `"Never show duplicate people or clones; each character appears once per frame."` Remove human multi-view collages |
| >4 reference people unstable | Pre-generate clean group images (≤4 people each), then reference those |
| Unwanted subtitles / watermark | Append `"No subtitles, captions, letters, or UI."` Strip text from refs; prefer landscape; set API `watermark: false` |
| Style drift / weak text VFX | One dominant style; pre-stylize photoreal refs; attach short VFX ref video for complex particles/transitions |
| Extension seam jump | Post workaround: trim **last 6 frames** of prior clip and **first 1 frame** of extension; end extensions on a natural cut |
| Extension quality decay | Limit chain; re-attach high-res image ref; split into independent shots; or use untextured 3D "White Model" motion-ref base |
| End audio click / dropped actions | Short NLE volume fade-out at end; cut subplots; 1 action + 1 camera move/shot; drop hard second timestamps |

**False myths (do NOT rely on):** `<80`-word rule for Fast; Stable Diffusion `(weight)` parentheses; deterministic `seed`; exact second timestamps; maxing 9+3+3 refs for consistency; native 1080p/4K on Volcengine Fast.
