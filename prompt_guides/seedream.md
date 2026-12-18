# BytePlus Seedream Prompting Guide

Gilt für die BytePlus-ModelArk-Bildfamilie (nutzt denselben **`ARK_API_KEY`** wie Seedance):
- **`dola-seedream-5-5-261028`** (*Seedream 5.5*) — neuestes Flaggschiff mit exzellenter Fotorealistik, OCR-/Texttreue und präziser Multi-Referenz-Komposition.
- **`dola-seedream-5-0-pro-260628`** (*Seedream 5.0 Pro*) — hohe Bildqualität für Produkt-, Fashion- und Kampagnen-Visuals.
- **`dola-seedream-5-0-flash-260915`** (*Seedream 5.0 Flash*) — sehr schnelle Generierung für zügige Iterationen.
- **`seedream-4-5-251128`** (*Seedream 4.5*) — bewährter Allrounder mit Multi-Referenz-Unterstützung.

> **Hinweis:** Die gewünschten Seedream-Versionen müssen einmalig in der BytePlus ModelArk Console im Account aktiviert sein.

---

## 1. Stärken von Seedream

- **Kommerzielle Fotografie & Editorial:** Sehr starke Hauttexturen, glaubwürdiges Studiolicht, präzise Produktmaterialien (Glas, Metall, Textilien).
- **Plakat- & Verpackungstext:** Klare Darstellung von Marken- und Überschriften-Texten, besonders in Seedream 5.0 Pro und 5.5.
- **Stil- und Motivkonsistenz:** Über Referenzbilder lassen sich Figuren, Outfits und Produkte zuverlässig in neue Szenen übertragen.

---

## 2. Optimale Prompt-Formel

```
[Stil / Medium] + [Hauptmotiv & Details] + [Umgebung / Hintergrund] + [Licht & Farbstimmung] + [Kamera / Komposition]
```

**Beispiel (Produkt):**
> „Studio-Produktfotografie einer mattschwarzen Espressomaschine mit gebürsteten Messing-Akzenten auf einer dunklen Travertin-Arbeitsplatte, feiner Dampf steigt aus der Siebträger-Düse, warmes seitliches Morgenlicht wirft lange weiche Schatten, 50-mm-Objektiv, extrem scharfe Materialtextur, ruhiger minimalistischer Hintergrund.“

**Beispiel (Typografie / Poster):**
> „Modernes Schweizer Grafikdesign-Poster für ein Architektur-Festival, asymmetrisches Raster, warmes Off-White-Papier mit feiner Körnung, kräftige schwarze Headline ‚FORM & LICHT‘ oben links, kleine rote Datumszeile ‚2026‘ unten rechts, klares geometrisches Bauhaus-Motiv in der Mitte.“

---

## 3. Referenzen & Image-to-Image

- Lade ein oder mehrere Referenzbilder hoch und gib genau an, welche Elemente erhalten bleiben sollen:
  - *„Übernimm exakt das Design der Sneaker aus dem Referenzbild und zeige sie getragen auf regennassem Kopfsteinpflaster bei Nacht.“*
  - *„Kombiniere die Person aus Bild 1 mit dem Mantel aus Bild 2 in einer Pariser Café-Szene im Herbst.“*

---

## 4. Parameter-Tipps

- **Auflösung (`resolution`):** `1K`, `2K` (empfohlener Standard), `4K` (maximale Schärfe).
- **Seitenverhältnis (`aspect_ratio`):** Wird automatisch auf die passende ModelArk-Größe gemappt (`1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `21:9`).
- **Tipp:** Für nahtlose Seedance-2.5-Videos erstelle den ersten Frame mit **Seedream 5.5** im identischen Seitenverhältnis und übergebe ihn per **„Animieren“** ins Video-Studio.
