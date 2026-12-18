# Kling Image Prompting Guide

Gilt für die Kling-Bildmodelle über denselben **`KLING_API_KEY`** wie Kling Video:
- **`kling-image-v3`** (*Kling Image 3.0*) — schneller, filmischer Allrounder für Text-to-Image und Einzelbild-Referenzen.
- **`kling-image-v3-omni`** (*Kling Image 3.0 Omni*) — Multi-Referenz-Spezialist mit natürlicher Sprachsteuerung und bis zu **4K**-Ausgabe.
- **`kling-image-o1`** (*Kling Image O1*) — stark bei konsistenten Charakter- und Szenen-Kombinationen.

---

## 1. Prompt-Aufbau (Filmische Bildsprache)

Kling Image reagiert besonders gut auf **cinematische Regie-Angaben** (Lichtsetzung, Kameraoptik, Tiefe, Atmosphäre):

1. **Einstellung & Perspektive:** Nahaufnahme, Halbtotale, Totale, leichte Untersicht, Drohnenperspektive.
2. **Motiv & Details:** Kleidung, Ausdruck, Materialität, Haltung.
3. **Umgebung & Tiefe:** Vordergrund-Elemente, Mittelgrund, atmosphärischer Hintergrund (Nebel, Bokeh, Gegenlicht).
4. **Licht & Color Grading:** Golden Hour, Teal & Orange, weiches Oberlicht, Chiaroscuro, Anamorphic Lens Flare.

**Beispiel:**
> „Cinematic Medium Shot einer Motorradfahrerin in einer abgenutzten schwarzen Lederjacke neben ihrem Café Racer an einer verlassenen Tankstelle im Regen, glühende rote Neonröhren spiegeln sich im nassen Asphalt, 50-mm-Anamorphic-Objektiv, flache Schärfentiefe, feines Filmkorn.“

---

## 2. Multi-Referenz in Omni-Modellen (`<<<image_1>>>`)

Bei **`kling-image-v3-omni`** und **`kling-image-o1`** kannst du mehrere Referenzbilder über die Kling-Tag-Syntax gezielt ansprechen:

> „Zeige die Person aus <<<image_1>>> im Outfit aus <<<image_2>>>, wie sie in der modernen Architektur-Lobby aus <<<image_3>>> durch ein großes Glasfenster nach draußen blickt, warmes Morgenlicht, 35-mm-Editorial-Fotografie.“

**Tipps für saubere Omni-Ergebnisse:**
- Ordne jedem Referenzbild eine **eindeutige Rolle** zu (Identität vs. Kleidung vs. Ort vs. Stil).
- Vermeide widersprüchliche Stilvorgaben zwischen Prompt und Referenzbild.

---

## 3. Parameter-Tipps

- **Auflösung (`resolution`):** `1K`, `2K`, sowie `4K` bei `kling-image-v3-omni`.
- **Seitenverhältnis (`aspect_ratio`):** `1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `21:9`.
- **Anzahl (`n`):** Bis zu 4 Varianten pro Durchgang zum schnellen Vergleichen.
- **Direkter Video-Übergang:** Bilder aus Kling Image 3.0 / Omni eignen sich ideal als Startframe für **Kling 4.5 Preview** oder **Kling 3.0** — einfach auf **„Animieren“** klicken!
