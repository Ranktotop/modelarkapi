# Meta Muse Image 2 Prompting Guide

Gilt für **`muse-image-2.0`** über denselben **`META_API_KEY`** wie Muse Video 2.

---

## 1. Stärken von Muse Image 2.0

- **Fotorealismus & Grafikdesign:** Stark bei realistischen Fotos, Postern, Diagrammen, Infografiken, UI-/Web-Mockups und sauberem Lettering.
- **Präzise Edits mit bis zu 10 Referenzen:** Über `/v1/images/edits` lassen sich bis zu 10 Referenzbilder kombinieren und gezielt über `@Image1`, `@Image2`, … adressieren.
- **Minimale Seiteneffekte beim Bearbeiten:** Ändert gezielt nur den angeforderten Bildbereich und hält den Rest der Komposition stabil.

---

## 2. Prompt-Aufbau für Text-to-Image

- **Länge:** Bis zu 4.000 Zeichen — nutze klare, präzise Sätze.
- **Klare Hierarchie:** Erst Hauptmotiv, dann Umgebung, dann Beleuchtung, dann Stil/Kamera.
- **Text im Bild:** Exakten Wortlaut in Anführungszeichen schreiben und Schriftstil sowie Platzierung nennen.

**Beispiel:**
> „Eine dokumentarische Weitwinkelaufnahme einer kleinen Buchhandlung in Lissabon zur blauen Stunde, warmes Licht fällt durch das offene Schaufenster auf das nasse Straßenpflaster, über dem Eingang hängt ein verwittertes Holzschild mit der goldenen Aufschrift ‚LIVRARIA DO SOL‘, authentische 35-mm-Fotografie, natürliche Farben.“

---

## 3. Multi-Referenz & Bearbeitung (`@Image1`-Syntax)

Sobald du ein oder mehrere Referenzbilder anhängst, wechselt das Studio automatisch auf den Edit-Endpunkt (`/v1/images/edits`). Adressiere deine Bilder explizit in der Reihenfolge ihres Uploads:

- **1 Bild bearbeiten:**
  > „Behalte die Person und den Hintergrund aus @Image1 exakt bei, aber ändere die Jacke in einen dunkelolivgrünen Wollmantel und füge weiches Nachmittagslicht von rechts hinzu.“
- **Mehrere Bilder kombinieren:**
  > „Platziere das Produkt aus @Image1 auf dem Marmortisch aus @Image2 und übernimm die warme, filmische Farbstimmung aus @Image3.“

---

## 4. Parameter-Tipps

- **Seitenverhältnis (`aspect_ratio`):** `auto`, `1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `4:5`, `5:4`, `21:9`.
- **Auflösung (`resolution`):** Standardmäßig ~2,5 MP; `1K` / `2K` steuern präzise Pixelmaße (bis ~4,6 MP).
- **Perfektes Duo:** Erstelle Charakter- oder Produkt-Keyframes mit **Muse Image 2.0** und animiere sie direkt per **„Animieren“** weiter mit **Muse Video 2.0** inklusive synchronem Audio!
