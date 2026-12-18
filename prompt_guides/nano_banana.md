# Google Nano Banana Prompting Guide

Gilt für die Google-Gemini-Bildfamilie über denselben **Google-Zugang** (Gemini API Key oder Vertex AI) wie Veo und Gemini Omni:
- **`gemini-nano-banana-3`** (*Nano Banana 3*) — Flaggschiff mit höchster Detailtreue, sauberer Typografie, Ebenenverständnis und Auflösungen bis **4K**.
- **`gemini-nano-banana-2.1`** (*Nano Banana 2.1*) — sehr schnell, starke Charakter- und Objektkonsistenz über mehrere Edits hinweg.
- **`gemini-3-pro-image`** (*Nano Banana Pro*) — Studio-Qualität für komplexe Kompositionen, Produktfotografie und anspruchsvolles Licht.
- **`gemini-3.1-flash-lite-image`** (*Nano Banana 2 Lite*) — extrem schnell & kostengünstig für schnelle Skizzen und Varianten.

---

## 1. Grundprinzip: Beschreibend statt Keyword-Salat

Nano Banana basiert nativ auf einem multimodalen Gemini-Sprachmodell. Schreibe deshalb **klare, zusammenhängende Sätze** statt durch Kommas getrennte Schlagwortlisten:

> **Gut:** „Ein editoriales Nahaufnahme-Porträt einer Uhrmacherin in einer warm beleuchteten Werkstatt in Zürich, 85-mm-Objektiv, offene Blende f/1.8, weiches Fensterlicht von links, feiner Staub in der Luft, dokumentarischer 35-mm-Filmlook.“
> **Schlecht:** „watchmaker, woman, workshop, 8k, ultra realistic, masterpiece, trending on artstation, hdr.“

---

## 2. Empfohlene Prompt-Struktur

1. **Motiv & Aktion:** Wer oder was steht im Fokus, in welcher Haltung oder Situation?
2. **Szene & Umgebung:** Konkreter Ort, Vorder-/Hintergrund, Materialien, Requisiten.
3. **Licht & Stimmung:** Lichtquelle (z. B. tiefstehende Abendsonne, weiche Softbox, Neon-Reflexion auf nassem Asphalt), Farbpalette.
4. **Kamera & Bildsprache:** Brennweite (`35mm`, `85mm`), Perspektive (Froschperspektive, Vogelperspektive, Makro), Stil (Editorial-Foto, Architektur-Rendering, flache Vektor-Illustration).
5. **Text im Bild (optional):** Exakten Wortlaut in doppelte Anführungszeichen setzen und Typografie + Position nennen, z. B. *„auf dem mattschwarzen Etikett steht in klarer weißer Grotesk-Schrift ‚SOLAR BREW‘“*.

---

## 3. Bildbearbeitung & Referenzen (Image-to-Image)

- Du kannst mehrere Referenzbilder hochladen (z. B. Produkt + Hintergrund + Stilvorlage).
- Beschreibe **konkret**, was aus welchem Bild übernommen und was verändert werden soll:
  - *„Behalte die Person und ihre Kleidung exakt aus dem Referenzbild bei, platziere sie jedoch auf einer verschneiten Bergterrasse bei Sonnenuntergang.“*
  - *„Ersetze den Hintergrund durch ein minimalistisches Beton-Studio mit weichem Streiflicht, ohne das Produkt oder sein Etikett zu verändern.“*

---

## 4. Parameter-Tipps

- **Seitenverhältnis (`aspect_ratio`):** `1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `4:5`, `5:4`, `21:9`.
- **Auflösung (`resolution`):** `1K` (schnell/günstig für Konzepte), `2K` (Standard für Web/Social), `4K` (Print, Hero-Visuals, feine Typografie).
- **Workflow-Tipp „Bild → Video“:** Generiere dein Keyframe zuerst in `16:9` oder `9:16` mit Nano Banana und klicke anschließend direkt auf **„Animieren“**, um das Bild als Startframe in Veo 3.1, Kling 4.5, HappyWan oder Seedance zu übernehmen.
