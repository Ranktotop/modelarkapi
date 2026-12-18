# Seedance 2.5 Prompting Guide

**Scope:** ByteDance/Dreamina Seedance 2.5 (`dreamina-seedance-2-5-260628`) — T2V, first/last frame, multi-keyframe, multimodal refs (up to 50 assets), storyboards, 3D blockouts, video/audio editing, forward/backward extension, transitions, and native audio.

> **Core Rule:** Write a compact **production plan**, not cinematic adjectives. Lock **one primary task**, bind every asset with explicit role + exclusions, express beats as causal **state transitions** (`start → one main change → verifiable end state`), and keep API parameters out of prompt text.

---

## 1. Specifications & Platform Limits

| Property | BytePlus ModelArk Verified Spec |
|---|---|
| Model ID | `dreamina-seedance-2-5-260628` (no official "Seedance 2.5 Fast" variant) |
| Duration | `4`–`30` whole seconds, or `-1` (auto) |
| Resolution & codec | `480p`/`720p` (8-bit); `1080p` (10-bit HEVC/H.265); `24 fps`; `MP4` or `MOV` (`MOV` preferred for edit/extend color & audio consistency; limited browser playback) |
| Native audio | Enabled by default (`generate_audio`); ModelArk outputs **mono** (CapCut advertises stereo — treat channels as platform-dependent) |
| Image refs | `1–30` (`JPEG/PNG/WebP/BMP/TIFF/GIF/HEIC/HEIF`, ratio `0.4–2.5`, `300–6000 px`, `<30 MB` each; total body `≤64 MB`) |
| Video refs | Up to `10`, `≤30 s` combined (`MP4/MOV`, `480p–4K`, `24–60 fps`, `2–30 s` ref / `4–30 s` edit, `≤200 MB` each) |
| Audio refs | Up to `10`, `≤30 s` combined (`WAV/MP3`, `2–30 s`, `≤15 MB`). Audio-only ref supported on ModelArk (some third-party providers still require image/video) |
| Total asset cap | **50 assets max** (capacity ceiling, NOT a quality goal) |
| Prompt length & language | Max `1,000` English words / `500` Chinese chars. 11 listed languages: ZH, EN, ES, ID, PT, JA, MS, TH, AR, VI, KO (**German not listed** — write instructions in English; explicitly attribute non-English dialogue) |
| Unsupported / restricted | No `seed` on ModelArk (Replicate wrapper seed is non-deterministic). Direct real-human-face uploads are restricted on ModelArk — use platform portrait/digital-character asset libraries |

- **Platform differences:** ModelArk (`480p/720p/1080p`, `24 fps`); BytePlus LAS / fal (`480p/720p`); Dreamina/CapCut (`4K`/`60 fps`/beta `180 s` via product upscaling/post-processing — NOT ModelArk params; never write `4K`/`60 fps` in prompts).
- **Stability sweet spots:** `1–8` image subjects (`9–12` degraded), `1–5` audio/video subjects (`6–10` degraded), `5–10 s` per subject video ref, `<20 s` editing master (`20–30 s` allowed), `1–5` extra edit images, `≤15` storyboard panels. Multi-view refs work for `≤5` subjects (`>5`: use separate single-view files).

---

## 2. Primary Task & Parameter Locks

Pick **one** primary task per call (split compound ops: edit first, then extend edited master).

| `omni_reference_task_type` | Intent | Allowed `ratio` | Allowed `duration` |
|---|---|---|---|
| `reference` | New video from semantic references | Fixed or `adaptive` | `4–30` or `-1` |
| `edit` | Modify master video in place (timeline-locked) | **`adaptive` only** | **`-1` only** (inherits ratio & ~duration; may be slightly shorter) |
| `extend` | New footage forward or backward | **`adaptive` only** | `4–30` or `-1` |
| First / Last Frame | Dedicated `first_frame` / `last_frame` roles | **`adaptive` only** | `4–30` or `-1` |
| `auto` | Model infers from prompt & assets | Task-dependent | Task-dependent |

- **Task mismatch:** Contradictory prompt verbs or ratio/duration changes trigger `InvalidParameter.TaskTypeMismatch`. Changing a `16:9` 8s clip to `9:16` 20s is `reference`, not `edit`.
- **Keep API params out of prose:** Set `ratio`, `duration`, `resolution`, `output_format`, `generate_audio`, `watermark`, `return_last_frame` in request fields only.

---

## 3. Master Formula, Contracts & Rules

**Priority order:** `[Subject] + [Action/Event] + [Scene/Environment] + [Visual Style] + [Camera/Cut] + [Audio]`

1. **Story Contract & State Machine:** Lock constant names, exact counts (`"exactly one green bottle and two people"`), explicit handovers (`"after handover, only the customer holds the cup; both of the barista's hands have released it"`), fixed spatial landmarks (not camera-relative left/right), cause before reaction, and 2–4 observable cues for emotion instead of abstract adjectives. One main state change per stage. Never hallucinate unseen story facts from images.
2. **Asset Contract (`@Image1`, `@Video1`, `@Audio1`):** For every used asset specify `Asset → Role → Allowed traits → Explicit exclusions`.
   - Map individually — **never range-map** (`"Images 1–4 show the characters"`).
   - Bind multi-view images as one instance (`"@Image1 front, @Image2 side, @Image3 rear define the same single motorcycle; do not duplicate it."`).
   - Explicitly deactivate unused uploaded assets in context (`"Do not use @Image7 or @Audio3."`).
3. **Timing & Timestamps (new in 2.5):** Default to narrative **stages** (`Stage 1 → Stage 2 → Stage 3`) — do NOT back-calculate parameter duration into artificial timestamps. Use timestamps only when timing matters:
   - Intervals (`0–4s: ...; 4–9s: ...` — contiguous, non-overlapping whole seconds), point cues (`At second 5...`), or relative cues (`3 seconds after button press...`).
   - Treat as approximate **event budgets** (not frame-exact cuts); avoid high-frequency cues (`"3x/sec"`); end every segment with a visible state.
4. **Camera & Visuals:** Formula `Shot size + Target + Start + Path + Speed + End`. Vocab: `Extreme Wide..ECU`, `Push-in`, `Pull-out`, `Pan`, `Lateral Tracking`, `Follow`, `Orbit`, `Dive`, `Tilt-up`, `Handheld`, `Low Angle`, `Overhead`, `FPV`, `One Take`, `Dolly Zoom`, `Bullet Time`, `Speed Ramp`.
   - Pair jargon with visible result (`"Rack focus: foreground teacup blurs as her face becomes sharp"`). Give `One Take` spatial waypoints + `"No cuts."`. Dose handheld (`"subtle drift, no heavy shake"`). Transitions need explicit trigger + occlusion/morph + target state.
   - Light formula: `Source + Direction + Hardness + Color temp + Affected surfaces + Temporal change`. If converting a photoreal ref to 2D/3D style, explicitly exclude photoreal skin/fabric textures. Skip generic quality/negative packs (`8K, masterpiece, no bad hands`); use only targeted task-specific exclusions.
5. **Audio, Dialogue & Text:** Natural prose works; optional markers: `(music)`, `<SFX>`, `{dialogue}`, `【subtitles/text】` (or `〖...〗`).
   - Formula: `Speaker + delivery + language (+ accent) + {exact line}` — e.g. `The mechanic says calmly in British English: {The pressure is stable now.}` / `She says quietly in German: {Ich verstehe.}`
   - State listeners keep mouths closed; never invent extra dialogue; separate `Dialogue / Ambience / SFX / Music`; negative controls (`No background music`, `No dialogue or narration`, `No audio`, `No subtitles`). Exact logos/typography remain unreliable — supply prepared keyframe or add in post.

---

## 4. Workflow Templates

### 4.1 Text-to-Video (Multi-Stage)
```text
Goal: Quiet documentary vignette of a watchmaker restarting a pocket watch.
Subjects: One watchmaker at a wooden bench; exactly one open pocket watch, tweezers, and one small gear.
Events:
- Stage 1: Inspects stopped movement, lifts the single gear with tweezers over the axle.
- Stage 2: Seats the gear and withdraws tweezers; movement begins ticking steadily.
- Stage 3: Closes lid, places watch at table center, listens; no hands touch the watch at end.
Visuals & Camera: Warm morning workshop, soft left window side light, shallow DoF. Medium shot pushing slowly to hands, ending in macro on ticking gears.
Audio: Room tone, tweezer click, steady ticking. No music, no dialogue, no subtitles.
```

### 4.2 Multimodal Reference Generation
```text
Goal: Commercial clip of Mira pouring pour-over coffee.
Refs: @Image1 = Mira's face, short black hair, brown apron only (exclude background/bystanders). @Image2 = matte-black gooseneck kettle only. @Video1 = hand motion, pouring rhythm, camera arc only (exclude actor, wardrobe, cafe, light, audio). @Audio1 = Mira's voice timbre only.
Flow: Strictly follow @Video1's timing and camera path. Mira pours into one ceramic dripper in a sunlit minimalist kitchen, sets kettle down, and says warmly: {First cup is ready.}
Lock: Exactly one Mira, one kettle, one dripper; fixed spatial axis; no subtitles.
```
*(Do not re-describe motion already shown verbatim in `@Video1`.)*

### 4.3 First/Last Frame, Multi-Keyframe, Storyboard & 3D Blockout
- **First/Last Frame** (matching aspect ratios prevent last-frame stretching; dedicated roles are stricter than semantic `reference_image`):
  `"Use @Image1 as first frame (start composition/poses/props/camera). Use @Image2 as last frame (end state). @Image3 defines protagonist identity without overriding @Image1/@Image2 framing. Transition continuously from @Image1 through [action] to @Image2 with no jump cuts."`
- **Multi-Keyframe:** `"Use @Image1–@Image5 sequentially as semantic state anchors (Start → Stage 1 → Turning Point → Stage 3 → Final Frame); transition continuously without static holds."`
- **Storyboard Grid (`≤15` panels, clean line art, minimal text):** `"@Image1 gives shot order and rough framing for an 8-panel storyboard, read left-to-right, top-to-bottom. Exclude sketch style, arrows, labels, placeholders. @Image2 = protagonist; @Image3 = product. Shot 1..Shot 8: ... Final style: [style]."` *(Use individual keyframes for strict fidelity.)*
- **Blockout / Clay Render (reference generation, NOT edit):**
  - *Coarse:* `"@Video1 is a coarse blockout. Inherit only blocking, timing, entrances/exits, camera, cuts, lighting cues; exclude grey geometry, axes, markers. Cylinder = [Char A] (@Image1); box = [Prop] (@Image2); @Image3 = scene/lighting."`
  - *Fine:* `"Preserve geometry, motion, camera, and cuts from @Video1; re-render grey clay using @Image1 (brushed brass), @Image2 (blue glass), @Image3 (gallery lighting)."`

### 4.4 Video & Audio Editing (`omni_reference_task_type: "edit"`, `ratio: "adaptive"`, `duration: -1`)
```text
Edit @Video1 (sole master defining scene, people, motion, framing, camera, occlusions, audio, timeline).
Replace ONLY the red delivery van with the white electric van from @Image1 (exclude @Image1's background).
Scope: Exactly one white electric van inherits the red van's exact entry, path, speed, occlusions, and exit; red van never appears.
Scope Closure: Except for the explicitly replaced van, all other visible people, props, backgrounds, actions, camera moves, cuts, and audio from @Video1 remain completely unchanged.
```
- **Local timestamp edit:** Change only a specified window (`4–7s`: blue wall light → warm orange with realistic skin bounce); keep outside window unchanged.
- **Green-screen swap:** Replace only green area outside subject contour with `@Image1`; adapt only reflections and wind.
- **Camera rewrite:** Keep characters/actions/light/audio/timeline from `@Video1`; replace only camera path.
- **Audio edit:** `"Edit @Video1. Remove ONLY background music; preserve dialogue, lip-sync timing, room tone, SFX, and all visuals."` Or translate dialogue + adapt lip movements (`No subtitles.`).

### 4.5 Extension, Seamless Transition & Multi-Image Montage
- **Forward (`extend`, `ratio: "adaptive"`, `duration: 4–30`):** `"Extend @Video1 forward. Frame 1 joins @Video1's last frame seamlessly — preserve pose, gaze, props, geometry, camera vector, exposure, color temp, wind/particles, audio phase, and momentum. Then [new action]. Same single character instance, no duplication."` Use `MOV` for cleaner seams.
- **Backward (`extend`):** `"Extend @Video1 backward. Prior to @Video1, [prelude action], ending at @Video1's exact opening state. Elements that first appear later in @Video1 must not appear prematurely."`
- **Transition (`@Video1 → @Video2`):** Specify end trigger (full-frame occlusion, morph, spin, dive, geometric match) + continuous camera vector + audio crossfade into `@Video2`'s opening frame.
- **One-Click Multi-Image Montage:** Map every image (`@Image1` opener → `@Image5` closer), optional `@Video1` for cut rhythm only (exclude people/places), motion budget per type (environments: slow push-in/parallax; portraits: subtle blink/head turn; products: locked geometry/text), edit rhythm, and audio.

---

## 5. Troubleshooting

| Failure | Fix |
|---|---|
| Character drift / duplicates | 1 line/character; bind multi-views as 1 instance; constant names; cardinality lock; close handovers |
| Wrong order / dropped actions | Stages with verifiable end states; cause before reaction; 1 main change/stage; contiguous integer timestamps |
| Ref video contaminates scene | Explicit positive role + exclusions (`"exclude actors, wardrobe, location, light, audio"`) |
| Over-editing / task mismatch | Lock 1 master `@Video1`, A→B scope, timeline inheritance, Scope Closure; match `omni_reference_task_type` & `ratio/duration` locks |
| Extension seam jump / backward spoiler | Specify full boundary checklist; use `MOV`; explicitly forbid later elements in backward prelude |
| Audio mismatch / `1080p` / real face error | Bind speaker + closed-mouth listeners; separate tracks; check ModelArk vs. 720p wrappers (fal/LAS); use platform portrait library for real faces |
