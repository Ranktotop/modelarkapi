# Veo 3.1 Prompting Guide

**Scope:** Google Veo 3.1 (`veo-3.1-generate`, `veo-3.1-fast-generate`, `veo-3.1-lite-generate`) — T2V, I2V, first/last frame, reference images ("Ingredients to Video"), timestamp prompting, video extension, and native synchronized audio.

> **Core Rule:** Veo 3.1 renders **one continuous take of 4, 6, or 8 seconds with native audio**. Write a **single-shot sheet**: one camera move, one main event, one light state, one directed audio track. Multi-beat stories belong in separate shots (sharing asset refs), extensions, or timestamp blocks — not extra adjectives.

---

## 1. Specifications, Variants & API Fields

| Property | Verified Specification |
|---|---|
| Model IDs | Proxy: `veo-3.1-generate`, `veo-3.1-fast-generate`, `veo-3.1-lite-generate`. Gemini API: `veo-3.1-generate-preview` / `veo-3.1-fast-generate-preview` (preview shutdown 2026-10-22). Vertex AI: GA IDs `…-001` |
| Variants | **Generate** = final master, dialogue, skin/lip-sync, complex materials. **Fast** = iteration with identical prompt language (switch ONLY model ID for master). **Lite** = budget 720p/1080p, **no 4K**, extension Vertex-only |
| Duration (verified) | **ONLY `{4, 6, 8}` seconds.** `5` or `7` fails with `400 INVALID_ARGUMENT` (always round up) |
| Forced `8 s` lock | `1080p`, `4k`, `lastFrame`, AND `referenceImages` **all require `durationSeconds: 8`** (else `"Your use case is currently not supported"`) |
| Resolution & ratio | `720p` (default), `1080p`, `4k` (not Lite). Ratio: `16:9` (default) or `9:16` — **NO `1:1`** (render `9:16` centered and crop via `ffmpeg`) |
| Native audio | Always enabled by default on 3.1 across T2V, I2V, First/Last, Ingredients, and Extension. Vertex exposes `generateAudio` bool; Gemini API is default-on. Undirected prompts generate random music/speech |
| Batch & refs | `1` video/request on Gemini API (`1–4` via `sampleCount`/`n` on Vertex). Up to **`3`** asset refs (`referenceType: "asset"`). **NO style-reference images on Veo 3.1** (only `veo-2.0-generate-exp` — describe style in prose) |
| First/Last & Extend | `lastFrame` requires `image` + `8 s`. Extension: `+7 s`/step, up to `20` steps (`~148 s` max). **Gemini API:** Veo input only, `≤141 s`, `720p`, `16:9`/`9:16`, no Lite. **Vertex:** input `1–30 s`, `720p/1080p/4K`, max `37 s` output, Lite supported |
| Add/Remove Object | Runs on **Veo 2**, produces **NO audio** (post-step; re-render with refs when audio/brand accuracy matters) |
| Retention & limits | SynthID watermark on all outputs; **2-day** Google server retention (reset by extension; persist via `storageUri` GCS on Vertex). `1,024` tokens max; English fully supported (other languages unevaluated); latency `~11 s–6 min` |

### Keep Supported Controls in API Fields (Never in Prose)
- `aspectRatio` (`16:9`/`9:16`), `resolution` (`720p`/`1080p`/`4k`), `durationSeconds` (`4`/`6`/`8`), `generateAudio` (Vertex), `sampleCount`/`n` (`1` Gemini / `1–4` Vertex), `storageUri` (Vertex).
- `personGeneration`: `dont_allow`, `allow_adult`, `allow_all` (`allow_all` T2V/Extend only; image modes max `allow_adult`; EU/UK/CH/MENA capped at `allow_adult`).
- `seed`: increases similarity, does **NOT** guarantee reproducibility (use Best-of-N).
- `negativePrompt` (Vertex/SDK): comma-separated **nouns only** (never `"no X"`).
- Never write `"15 second clip"`, `"8K"`, frame rates, or conflicting ratios in prompt prose.

---

## 2. Mode Matrix & Contracts

| Mode | Inputs | Duration | Audio | Key Rule / Trap |
|---|---|---|---|---|
| **T2V** | Prompt | `4/6/8 s` | Yes | Specify physical location & light explicitly |
| **I2V** | Prompt + `image` | `4/6/8 s` | Yes | **Iron rule:** never introduce anything absent from the start image |
| **First/Last** | Prompt + `image` + `lastFrame` | **`8 s`** | Yes | Frames must share plausible space & light; prompt describes only path + audio |
| **Ingredients** | Prompt + `1–3` asset images | **`8 s`** | Yes | Assets set look only (not framing/pose); never re-describe asset appearance |
| **Extension** | Prompt + Veo video | `+7 s` | Yes | Describe continuation only; source must end calmly; voice must exist in last `1 s` |
| **Add/Remove** | Video + edit | — | **No** | Uses Veo 2, silent output |

Split compound jobs (`generate master → object edit → extend`) into separate calls. Define three contracts up front: **Shot Contract** (`t=0` → one change → final second), **Frame Contract** (each image's sole role), and **Sound Contract** (Dialogue / SFX / Ambience / Prohibitions).

---

## 3. Master Formula (`C-S-A-C-S`), Camera & Visuals

Google's 5-part order places **camera first** so framing locks before content placement:
```text
[Cinematography] + [Subject] + [Action] + [Context] + [Style & Ambiance]
```
- **8 s beat structure:** `0–2 s` establish → `2–6 s` one main event → `6–8 s` settle on end state.
- **Cinematography (strongest lever):** `[Shot size] + [Angle] + [ONE move + reveal target] + [Optional lens/focus]`
  - Moves: `dolly in/out`, `push-in/pull-back`, `tracking shot`, `crane up/down`, `aerial/drone`, `slow pan`, `tilt`, `orbit/arc`, `POV`, `whip pan`, `static/locked-off`. Always attach a reveal target (`"Crane shot starting low on a lone hiker and ascending, revealing a colossal mist-filled canyon at sunrise"`).
  - Framing & lens: `extreme close-up..establishing`, `low/high/eye-level/top-down/worm's eye/OTS`; `shallow DoF`, `deep focus`, `soft focus`, `rack focus`, `macro`, `wide-angle`, `telephoto`, `anamorphic flare`, `35 mm film`, `handheld`. Add **`portrait`** for measurably sharper faces.
  - Pair jargon + visible effect (`"rack focus — foreground glass blurs as face behind becomes sharp"`). Avoid cut verbs (`cut to`, `then we see`) and add `continuous take`. Never stack 2–3 moves.
- **Subject & Action:** ≥3 concrete visual traits per subject/object; never name real people (RAI block). Action formula: `[Subject] + [physical motion] + [visible anchor] + [end state]`. Externalize emotion (`taps index finger three times on mug, stills hand, looks up`); cause before reaction; 1 main event per take.
- **Context, Light & Style:** Physical geometry + material + time of day first. Light formula: `[Source] + [Direction] + [Hardness] + [Color] + [What it reveals]`. One coherent medium/grade (`film noir`, `1980s color film, slightly grainy`, `stop-motion`, `anime`). Strip buzzwords (`8K`, `masterpiece`, `award-winning`, `cinematic`) — they push outputs toward stock footage.

---

## 4. Audio Direction & Negative Control

### Official Three-Channel Audio Prefixes
- **Dialogue (double quotes):** `[Named speaker] says, in a [tone] voice, "[one sentence]."` Max **1 sentence/speaker** (≤2 short lines in 8s). Name speakers unambiguously (`the detective`, not `he`). Lip-sync needs `medium close-up` or tighter.
- **SFX:** `SFX: thunder cracks in the distance.`
- **Ambience:** `Ambient noise: low room tone, distant traffic behind glass.`
- **Music control:** `"Ambient"` alone can trigger ambient music — add `No music, no score, no soundtrack, no vocals.` When music is desired, name instrumentation & entry (`sparse solo piano entering after door closes`).
- **Subtitle prevention:** Combine `negativePrompt: subtitles, captions, text overlay, watermark` + prompt `no on-screen text, no subtitles` + quote ONLY spoken lines.
- **Extension voice lock:** A voice cannot continue reliably unless audible in the **last second** of the source clip.

### Negative Control (Two Separate Systems)
1. **`negativePrompt` field:** Comma-separated **nouns only** (`cartoon, illustration, blurry, low contrast, subtitles, captions, watermark, distorted hands, extra fingers, text overlay`). Never `"no cars"`.
2. **Main prompt:** Positive phrasing (`continuous take` not `no cuts`; `subject alone in frame` not `no other people`; `static locked-off shot` not `don't move camera`).

---

## 5. Workflow Templates

- **T2V:**
```text
Slow dolly-in, medium close-up of a steaming ceramic mug on a worn oak cafe table. Steam curls upward; dust drifts in the beam. Low morning sun rakes from camera left through a rain-flecked window. Shallow depth of field, warm cinematic grade, subtle film grain, continuous take.
SFX: soft ceramic clink, faint paper rustle off-frame. Ambient noise: low room tone, distant traffic behind glass. No on-screen text, no subtitles, no music.
```
- **I2V (`image` = look, prompt = motion/light/sound only):**
  `"Slow push-in on the scene. Her fingers tighten around the cup as warm afternoon light shifts across the tabletop. Warm natural grade, continuous take. SFX: faint ceramic scrape. Ambient noise: quiet room tone. No new subjects enter the frame. No on-screen text, no music."`
- **First/Last Frame (`durationSeconds: 8`, pre-generate matching frames with Gemini 2.5 Flash Image / Nano Banana):**
  `"The camera performs a smooth 180-degree arc shot, starting on the front-facing view of the singer and circling around her to seamlessly end on the POV shot from behind her on stage. The singer sings, \"when you look me in the eyes, I can see a million stars.\" SFX: rising crowd roar. No on-screen text, no subtitles."`
- **Ingredients / Asset Refs (`durationSeconds: 8`, `1–3` assets; reuse identical intro + refs across multi-shot dialogue):**
```text
# Shot 1
Using the provided images for the detective, the woman, and the office setting, create a medium shot of the detective behind his desk. He looks up and says in a weary voice, "Of all the offices in this town, you had to walk into mine." Ambient noise: rain on glass. No music, no subtitles.
# Shot 2
Using the provided images for the detective, the woman, and the office setting, create a medium close-up of the woman. A slight smile plays on her lips as she replies, "You were highly recommended." Ambient noise: rain on glass. No music, no subtitles.
```
*(Without refs, copy a verbatim `Look / Location / Character` block into every shot and cut on motion rest.)*
- **Timestamp Prompting (single-call multi-beat; whole seconds, contiguous, sum == `durationSeconds`, `≥2 s`/block; approximate budget; full subject desc in first block only; avoid for gentle I2V or 4s):**
```text
[00:00-00:02] Medium shot from behind a young female explorer with a leather satchel and brown ponytail pushing aside a jungle vine to reveal a hidden path.
[00:02-00:04] Reverse shot of her freckled face gazing in awe at moss-covered ruins. SFX: rustling leaves, distant bird calls.
[00:04-00:06] Tracking shot following her into the clearing as her hand brushes carved stone. Emotion: wonder and reverence.
[00:06-00:08] Wide high-angle crane shot revealing her small in the center of the vast forgotten temple. SFX: gentle orchestral score swells.
```
- **Extension (`+7 s`, source ends calmly with subject framed):**
  `"Continuing the shot: camera keeps its slow push-in as she sets the mug down and turns toward the door. Light stays the same warm afternoon side light. SFX: ceramic on wood, distant latch. Ambient noise: low room tone. No music, no on-screen text."` *(Prefer independent takes with shared refs + NLE edit over long chains to avoid cumulative drift.)*

---

## 6. API Gotchas & Troubleshooting

- **Gemini API (`:predictLongRunning`):** Poll every `10 s` (budget `20 min`). Video is at `response.generateVideoResponse.generatedSamples[0]` (`bytesBase64Encoded` or `uri` needing header `x-goog-api-key`).
- **RAI Filter Trap (non-retryable):** Job can finish with `done: true` and **NO video**, returning `raiMediaFilteredCount` / `raiMediaFilteredReasons`. Do NOT retry (not billed per docs) — change prompt, image, or ratio (common triggers: real people, minors, logos, violence, medical). Retry only network/timeout errors.

| Failure | Fix |
|---|---|
| `400 INVALID_ARGUMENT` / `"not supported"` | Use `{4, 6, 8}` only; force `durationSeconds: 8` for `lastFrame`, `referenceImages`, `1080p`, `4k` |
| Burned subtitles / unwanted music or speech | `negativePrompt: subtitles, captions, text overlay` + `no on-screen text, no subtitles`; explicit `Ambient noise:` + `No music, no score, no dialogue, no vocals` |
| Unwanted cuts / chaotic camera | 1 camera move + reveal target + `continuous take`; remove cut verbs |
| I2V break / First-Last morph | Remove unseen objects (I2V); regenerate matching frames with Nano Banana (First/Last) |
| Extension jump / lost voice | End master calmly with subject framed; ensure voice is audible in final `1 s` |
| Mushy faces / garbled text / stock look | Add `portrait`, tighter framing, render on full Generate; add text/logos in post; replace buzzwords with light/lens specs |
