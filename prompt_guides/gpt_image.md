# OpenAI GPT Image 2.6 Prompting Guide

Gilt für die neueste OpenAI-Bildgeneration (nutzt deinen **`OPENAI_API_KEY`** aus *Keys & Konto* oder ENV):
- **`gpt-image-2.6-sunburst`** (*GPT Image 2.6 Sunburst*) — maximale Präzision, komplexe Layouts, dichte Typografie, technische Diagramme, konsistente Multi-Step-Edits und Markup-gestützte Bearbeitungen.
- **`gpt-image-2.6-flare`** (*GPT Image 2.6 Flare*) — blitzschnell und alltagstauglich bei sehr hoher visueller Qualität für schnelle Iterationen und Konzepte.

---

## 1. Stärken von GPT Image 2.6

- **Weltklasse-Typografie & Layouts:** Exakte Wiedergabe selbst längerer Texte, Menüs, UI-Screens, Verpackungen und Infografiken ohne Buchstabensalat.
- **Native Transparenz (`background: transparent`):** Ideal für Sticker, Logos, Icons, Produkt-Freisteller und Game-/Web-Assets (mit `png` oder `webp`).
- **Spezialformate (`output_format`):** Neben `png`, `jpeg` und `webp` unterstützt GPT Image 2.6 bei Neugenerierungen auch **`svg`** (skalierbare Vektor-Grafiken/Icons) und **`gif`**!
- **Präzise Bildbearbeitung (`/v1/images/edits`):** Bis zu 16 Referenzbilder, hohe Instruktionstreue und gezielte regionale Änderungen.

---

## 2. Prompting Best Practices

### Für Fotografie & Szenen
- Beschreibe Motiv, Lichtführung, Objektiv, Farbpalette und Bildkomposition in präziser Alltagssprache.
- **Beispiel:**
  > „Redaktionelles Porträtfoto eines Architekten in einem lichtdurchfluteten Beton-Atelier, er beugt sich über ein detailliertes Holzmodell, weiches Nordfensterlicht, 50-mm-Objektiv, natürliche Hauttöne, realistische Tiefenschärfe, kein künstliches HDR.“

### Für Design, Logos & Typografie
- Setze jeden exakten Text in Anführungszeichen und beschreibe **Layout-Zonen** (oben, Mitte, unten links) und **Stilregeln** (flache Vektor-Ästhetik, feste Farbwerte, Weißraum).
- **Beispiel (Logo / Transparent / SVG):**
  > „Minimalistisches geometrisches App-Logo für eine Kaffeerösterei namens ‚NORDKORN‘, klare weiße Linienführung auf transparentem Hintergrund, perfekt zentriert, skalierbarer Flat-Vector-Stil ohne Farbverläufe.“

### Für Edits & Referenzen
- Formuliere explizit, was **unverändert** bleiben muss:
  > „Ändere ausschließlich die Farbe des Sofas im Referenzbild in ein tiefes Petrol-Samt. Behalte Raum, Lichteinfall, Teppich und Kameraperspektive vollständig identisch bei.“
- **Markup-Edits (Sunburst):** Du kannst ein annotiertes Referenzbild (z. B. mit eingezeichneten Pfeilen/Kreisen) hochladen und im Prompt schreiben: *„Führe die rot markierte Änderung aus und entferne alle Markierungen/Pfeile im Endergebnis.“*

---

## 3. Parameter-Empfehlungen

- **`quality`:**
  - `low` / `medium`: Sehr schnell & günstig für Entwürfe und schnelle Varianten (*Flare*).
  - `high` / `xhigh` / `max`: Maximale Detail- und Textpräzision für finale Assets (*Sunburst*).
- **`background`:** `auto` (Standard), `opaque` (geschlossener Hintergrund), `transparent` (Freisteller — nur mit `png` oder `webp`).
- **`output_format`:** `png` (verlustfrei/Transparenz), `webp` (klein & modern), `jpeg` (Fotos), `svg` (Vektor-Icons/Logos).
- **Wann Flare vs. Sunburst?** Starte Ideen und schnelle Entwürfe mit **`gpt-image-2.6-flare`** und wechsle für anspruchsvolle Typografie, exakte Edits oder finale Kampagnen-Visuals auf **`gpt-image-2.6-sunburst`**.
