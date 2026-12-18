# Kling Image Prompting Guide

Applies to Kling image models using the same **`KLING_API_KEY`** as Kling Video:
- **`kling-image-v3`** (*Kling Image 3.0*) — fast, cinematic all-rounder for text-to-image and single-image reference.
- **`kling-image-v3-omni`** (*Kling Image 3.0 Omni*) — multi-reference specialist with natural-language control and up to **4K** output.
- **`kling-image-o1`** (*Kling Image O1*) — strong at consistent character and scene compositing.

---

## 1. Prompt Structure (Cinematic Visual Language)

Kling Image responds best to **cinematic directing cues** (lighting setup, lens optics, spatial depth, atmosphere):

1. **Shot size & perspective:** Close-up, medium shot, wide shot, low-angle, aerial drone view.
2. **Subject & detail:** Wardrobe, facial expression, fabric/surface textures, posture.
3. **Environment & depth:** Foreground framing elements, midground action, atmospheric background (mist, bokeh, backlight).
4. **Lighting & color grading:** Golden hour, teal & orange, soft overhead key light, chiaroscuro, anamorphic lens flare.

**Example:**
> Cinematic medium shot of a female motorcyclist in a worn black leather jacket standing beside her café racer at an abandoned gas station in the rain, glowing red neon tubes reflecting on wet asphalt, 50mm anamorphic lens, shallow depth of field, subtle film grain.

---

## 2. Multi-Reference in Omni Models (`<<<image_1>>>`)

For **`kling-image-v3-omni`** and **`kling-image-o1`**, address multiple reference images using Kling tag syntax:

> Show the person from <<<image_1>>> wearing the outfit from <<<image_2>>>, looking out through a floor-to-ceiling glass window inside the modern architectural lobby from <<<image_3>>>, warm morning light, 35mm editorial photography.

**Tips for clean Omni results:**
- Assign each reference image a **single unambiguous role** (identity vs. outfit vs. location vs. style).
- Avoid contradicting the visual style of a reference image unless you explicitly ask for a style transfer.

---

## 3. Parameter Guidelines

- **Resolution (`resolution`):** `1K`, `2K`, plus `4K` on `kling-image-v3-omni`.
- **Aspect ratios (`aspect_ratio`):** `1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `21:9`.
- **Batch size (`n`):** Up to 4 variations per run for fast comparison.
- **Image → Video synergy:** Outputs from Kling Image 3.0 / Omni make ideal opening frames for **Kling 4.5 Preview** and **Kling 3.0**.
