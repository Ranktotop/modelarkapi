# Meta Muse Image 2 Prompting Guide

Applies to **`muse-image-2.0`** using the same **`META_API_KEY`** as Muse Video 2.

---

## 1. Core Strengths

- **Photorealism & graphic design:** Strong at authentic photography, posters, diagrams, infographics, UI/web mockups, and clean lettering.
- **Precision multi-reference edits (up to 10 images):** Via `/v1/images/edits`, combine up to 10 reference images and address them cleanly with `@Image1`, `@Image2`, ….
- **Minimal side effects on edits:** Modifies only the requested region while keeping the rest of the composition locked.

---

## 2. Text-to-Image Prompt Structure

- **Length:** Up to 4,000 characters — use clear, structured sentences.
- **Clear hierarchy:** Main subject first, then setting, then lighting, then camera/style.
- **In-image text:** Put exact literal wording in double quotes (`"..."`) and specify typeface style and placement.

**Example:**
> Documentary wide-angle photograph of a small Lisbon bookshop at blue hour, warm interior tungsten light spilling through the open shop window onto wet cobblestones, a weathered wooden sign above the entrance reading "LIVRARIA DO SOL" in gold serif lettering, authentic 35mm photography, natural color rendition.

---

## 3. Multi-Reference & Editing (`@Image1` Syntax)

Whenever one or more reference images are attached, requests route to `/v1/images/edits`. Address uploaded images in 1-based upload order:

- **Single-image edit:**
  > Keep the person and background from @Image1 completely unchanged, but replace the jacket with a dark olive wool coat and add soft afternoon sunlight entering from the right.
- **Multi-image composite:**
  > Place the product from @Image1 onto the marble table from @Image2 and match the warm cinematic color grading of @Image3.

---

## 4. Parameter Guidelines

- **Aspect ratios (`aspect_ratio`):** `auto`, `1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `4:5`, `5:4`, `21:9`.
- **Resolution (`resolution`):** Default ~2.5 MP; `1K` / `2K` map to exact pixel dimensions (up to ~4.6 MP).
- **Image → Video workflow:** Generate character or product keyframes in **Muse Image 2.0**, then animate them seamlessly in **Muse Video 2.0** with synchronized native audio.
