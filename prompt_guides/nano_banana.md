# Google Nano Banana Prompting Guide

Applies to the Google Gemini image family (uses `GEMINI_API_KEY` or Vertex AI):
- **`gemini-nano-banana-3`** (*Nano Banana 3*) — flagship with maximum detail, crisp typography, layered scene understanding, and up to **4K** resolution.
- **`gemini-nano-banana-2.1`** (*Nano Banana 2.1*) — very fast with strong character and object consistency across iterative edits.
- **`gemini-3-pro-image`** (*Nano Banana Pro*) — studio-grade quality for complex compositions, commercial product photography, and intricate lighting.
- **`gemini-3.1-flash-lite-image`** (*Nano Banana 2 Lite*) — ultra-fast and low-cost for quick drafts and variations.

---

## 1. Core Principle: Descriptive Prose Over Tag Soup

Nano Banana is natively built on a multimodal Gemini language model. Write **clear, coherent descriptive sentences** rather than comma-separated keyword lists:

> **Good:** Editorial close-up portrait of a watchmaker in a warmly lit Zurich workshop, 85mm lens at f/1.8, soft natural window light from the left, fine dust motes suspended in the air, authentic 35mm documentary film look.  
> **Bad:** watchmaker, woman, workshop, 8k, ultra realistic, masterpiece, trending on artstation, hdr.

---

## 2. Recommended Prompt Structure

1. **Subject & action:** Who or what is the focal point, in what pose or moment?
2. **Scene & environment:** Concrete location, foreground/background layers, materials, props.
3. **Lighting & mood:** Light source (low late-afternoon sun, softbox key light, neon reflections on wet asphalt) and color palette.
4. **Camera & visual style:** Focal length (`35mm`, `85mm`), camera angle (low-angle, top-down, macro), medium (editorial photo, architectural rendering, flat vector illustration).
5. **In-image text (optional):** Put exact wording in straight double quotes (`"..."`) and specify typography and placement, e.g., *on the matte black label, crisp white sans-serif lettering reads "SOLAR BREW"*.

---

## 3. Image Editing & References (Image-to-Image)

- Attach multiple reference images (e.g., product + background + style reference).
- State **explicitly** what to keep from each image and what to change:
  - *"Keep the person and their outfit from the reference image completely identical, but place them on a snowy Alpine terrace at sunset."*
  - *"Replace the background with a minimalist concrete studio with soft raking side light, leaving the product and its label completely untouched."*

---

## 4. Parameter Guidelines

- **Aspect ratios (`aspect_ratio`):** `1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `4:5`, `5:4`, `21:9`.
- **Resolution (`resolution`):** `1K` (fast/low-cost concepts), `2K` (web/social standard), `4K` (print, hero visuals, fine typography).
- **Image → Video workflow:** Generate your keyframe in `16:9` or `9:16` with Nano Banana, then pass it straight as the opening frame into Veo 3.1, Kling 4.5, HappyWan, or Seedance.
