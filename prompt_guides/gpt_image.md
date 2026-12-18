# OpenAI GPT Image 2.6 Prompting Guide

Applies to the latest OpenAI image generation models (uses `OPENAI_API_KEY`):
- **`gpt-image-2.6-sunburst`** (*GPT Image 2.6 Sunburst*) — maximum instruction adherence, complex layouts, dense typography, technical diagrams, consistent multi-step edits, and markup-guided editing.
- **`gpt-image-2.6-flare`** (*GPT Image 2.6 Flare*) — fast, everyday high-quality generation for rapid iteration and concept exploration.

---

## 1. Core Strengths

- **World-class typography & layouts:** Accurate rendering of long text blocks, menus, UI screens, packaging, and infographics without garbled letters.
- **Native transparency (`background: transparent`):** Ideal for stickers, logos, app icons, product cutouts, and web/game assets (with `png` or `webp`).
- **Special formats (`output_format`):** In addition to `png`, `jpeg`, and `webp`, GPT Image 2.6 supports **`svg`** (scalable vector graphics/icons) and **`gif`** for new generations.
- **Precision image editing (`/v1/images/edits`):** Up to 16 reference images, high instruction fidelity, and targeted regional edits.

---

## 2. Prompting Best Practices

### Photography & Scenes
- Describe subject, lighting direction, lens, color palette, and composition in clear, natural English prose.
- **Example:**
  > Editorial portrait photograph of an architect in a sunlit concrete studio leaning over a detailed wooden scale model, soft north-window daylight, 50mm lens, natural skin tones, realistic shallow depth of field, no artificial HDR.

### Design, Logos & Typography
- Put every literal text string in straight double quotes (`"..."`) and explicitly define **layout zones** (top, center, bottom-left) and **style rules** (flat vector aesthetic, exact color palette, whitespace).
- **Example (Logo / Transparent / SVG):**
  > Minimalist geometric app logo for a coffee roastery named "NORDKORN", crisp white linework on a transparent background, perfectly centered, scalable flat vector style with no gradients.

### Edits & References
- Explicitly specify what must remain **unchanged**:
  > Change only the color of the sofa in the reference image to deep petrol velvet. Keep the room, lighting direction, rug, and camera perspective completely identical.
- **Markup edits (Sunburst):** Upload an annotated reference image (e.g., drawn arrows or circles) and instruct: *"Execute the change marked in red and remove all markup arrows and circles in the final result."*

---

## 3. Parameter Guidelines

- **`quality`:**
  - `low` / `medium`: Fast and economical for drafts and quick variations (*Flare*).
  - `high` / `xhigh` / `max`: Maximum fine detail and typography precision for final assets (*Sunburst*).
- **`background`:** `auto` (default), `opaque`, `transparent` (cutouts — `png` or `webp` only).
- **`output_format`:** `png` (lossless/transparency), `webp` (compact), `jpeg` (photos), `svg` (vector icons/logos).
- **Flare vs. Sunburst:** Iterate concepts quickly with **`gpt-image-2.6-flare`**, then switch to **`gpt-image-2.6-sunburst`** for dense typography, precision edits, or final campaign visuals.
