# BytePlus Seedream Prompting Guide

Applies to the BytePlus ModelArk image family (uses `ARK_API_KEY`):
- **`dola-seedream-5-5-261028`** (*Seedream 5.5*) — latest flagship with top photorealism, crisp OCR/text fidelity, and accurate multi-reference compositing.
- **`dola-seedream-5-0-pro-260628`** (*Seedream 5.0 Pro*) — high-craft product, fashion, and campaign imagery.
- **`dola-seedream-5-0-flash-260915`** (*Seedream 5.0 Flash*) — very fast generation for rapid iteration.
- **`seedream-4-5-251128`** (*Seedream 4.5*) — reliable all-rounder with multi-reference support.

> **Note:** Desired Seedream models must be activated once in the BytePlus ModelArk Console.

---

## 1. Core Strengths

- **Commercial photography & editorial:** Convincing skin texture, believable studio lighting, tactile product materials (glass, brushed metal, textiles).
- **Poster & packaging text:** Clean brand lettering and headlines, especially in Seedream 5.0 Pro and 5.5.
- **Style & subject consistency:** Reference images reliably carry characters, outfits, and products into new environments.

---

## 2. Optimal Prompt Formula

```text
[Style / Medium] + [Main Subject & Details] + [Setting / Background] + [Lighting & Color Mood] + [Camera / Composition]
```

**Example (Product):**
> Studio product photography of a matte black espresso machine with brushed brass accents on a dark travertine countertop, delicate steam rising from the steam wand, warm raking morning side light casting long soft shadows, 50mm lens, razor-sharp material textures, calm minimalist background.

**Example (Typography / Poster):**
> Modern Swiss graphic design poster for an architecture festival, asymmetric grid on warm off-white textured paper, bold black headline "FORM & LICHT" at top-left, small red year "2026" at bottom-right, clean geometric Bauhaus composition in the center.

---

## 3. References & Image-to-Image

- Upload one or more reference images and specify precisely which elements stay locked:
  - *"Keep the exact sneaker design from the reference image and show it worn on rain-slicked cobblestones at night."*
  - *"Combine the person from Image 1 with the wool coat from Image 2 inside an autumn Parisian café."*

---

## 4. Parameter Guidelines

- **Resolution (`resolution`):** `1K`, `2K` (recommended default), `4K` (maximum detail).
- **Aspect ratios (`aspect_ratio`):** Mapped automatically to ModelArk dimensions (`1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `21:9`).
- **Seedance synergy:** Generate the opening frame in **Seedream 5.5** at the exact target aspect ratio for seamless animation in **Seedance 2.5**.
