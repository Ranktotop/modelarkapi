# Meta Muse Video 2 Prompting Guide

**Stand: 17. Dezember 2026**  
**Fokus:** Meta Model API `muse-video-2.0` für Text-to-Video, Image-/Reference-to-Video (bis 20 Bilder, 5 Videos, 5 Audios), Video-Editing und nahtlose Clip-Fortsetzungen (`extend` / `previous_video`) mit nativem synchronem Audio.

> **Grundregel:** Beschreibe **nur, was im Clip sichtbar und hörbar ist** – positiv formuliert, wie eine klare Kamera- und Regieanweisung. Jedes Referenzmedium erhält eine eindeutige Rolle über case-sensitive Tags (`@Image1`, `@Video1`, `@Audio1`).

---

## 1. Kernfakten (Meta Model API)

| Eigenschaft | Wert |
|---|---|
| Modell | `muse-video-2.0` |
| Dauer | `4` bis `30` ganze Sekunden (Default `10`; Sweet Spot ~10 s) |
| Auflösung & Format | Fest **`720p`** bei **24 fps** (H.264 MP4 + AAC-Audio) |
| Seitenverhältnisse & Pixelgrößen | `16:9` (`1280x720`, Default), `9:16` (`720x1280`), `4:3` (`960x720`), `3:4` (`720x960`), `1:1` (`720x720`), `21:9` (`1680x720`) |
| Natives Audio | Immer aktiv (Dialog, SFX, Ambience & Musik in einem Pass – kein Mute-Parameter) |
| Referenzen | bis **20 Bilder** (≤ 50 MB), bis **5 Videos** (MP4/MOV, exakt 24 fps, exakt Zielgröße, je ≥ 4 s, alle Input-Videos gesamt ≤ 30 s), bis **5 Audios** (MP3/WAV/OGG/FLAC/M4A, gesamt ≤ 128 MiB) |
| Nicht vorhanden | kein `first_last_frame`-Slot (Keyframes laufen über `reference_images`), kein `seed`, kein `negative_prompt`, kein `watermark`, kein `return_last_frame` |

---

## 2. Modi & harte Regeln

1. **Text-to-Video (`text_to_video`)**: Ein klarer Vorgang oder wenige Beats pro Clip. Lange Skripte lieber in ~10-s-Clips aufteilen und per `extend` verketten.
2. **Image-to-Video (`image_to_video`)**: Das Startbild wird als `@Image1` übergeben. Im Prompt explizit festlegen, dass der Clip direkt auf `@Image1` startet, und anschließend Bewegung & Kamera beschreiben.
3. **Reference-to-Video (`reference_to_video`)**: Bis zu 20 Bilder, 5 Videos und 5 Audios kombinierbar.
   * Tags sind **case-sensitiv** und zählen pro Medientyp ab `1`: `@Image1`, `@Image2`, …, `@Video1`, …, `@Audio1`, …
   * **Wichtig:** Verwende niemals ein Tag für ein nicht angehängtes Medium (z. B. `@Image3` bei nur zwei Bildern) – Meta lehnt den Request sonst sofort mit HTTP 400 ab.
   * Start-, Zwischen- und End-Keyframes lassen sich alle über `reference_images` steuern (z. B. *„Open on @Image1 … reach @Image2 around 5 seconds … end on @Image3“*).
4. **Video-Editing (`edit`)**: Das Basisvideo (`base_video`) wird als `@Video1` übergeben. Länge und Seitenverhältnis kommen aus `duration` und `ratio` (nicht automatisch aus dem Input-Clip) – für ein längengleiches Edit beides passend setzen.
5. **Continue / Extend (`extend`)**: Setzt `base_video` (über `previous_video`) nahtlos ab dem letzten Frame fort.
   * **Ergebnis ist nur der neue Clip** (nicht die gesamte Sequenz).
   * Im Prompt als **`the previous video`** benennen und nur beschreiben, was als Nächstes passiert.
   * Abgeschlossene `muse-video-2.0`-Jobs können direkt per `task_id` weiterverwendet werden (ohne Re-Upload).

---

## 3. Prompt-Praxis (Best Practices des Meta-Modellteams)

### 3.1 Struktur & Stil
```text
[Subjekt & Referenzen] + [Schauplatz & Handlung] + [Kamera & Einstellungsgröße] + [Dialog in Anführungszeichen] + [Ton/Musik-Vorgaben]
```

* **Nur Sicht- und Hörbares beschreiben:** Keine Produktionsnotizen wie *„später Titel einblenden“* oder *„hier schneiden“* – sie landen sonst im Bild.
* **Positiv formulieren:** *„in a dark blue suit“* statt *„not wearing scrubs“*.
* **Benannte Figuren statt nackter Tags:** Bei der ersten Erwähnung *„Maya from @Image1“*, danach einfach *„Maya“*.
* **Multi-Angle Character Sheets** (Front, Seite, Rücken, Nahaufnahme) halten Identität, Kleidung und Produktdetails deutlich stabiler als ein einzelnes Foto.
* **Schauplatz klar zuweisen:** Bei Ortsbildern explizit schreiben *„The whole scene takes place in @Image2“*, damit das Bild nicht als Poster an einer Wand erscheint.
* **Text im Bild:** Jeden gewünschten Text wörtlich in Anführungszeichen samt Trägerfläche angeben (z. B. *`The sign reads exactly "OPEN 24 HOURS".`*).

### 3.2 Dialog, Stimmen & Audio-Kopie
* **Dialog:** Gesprochene Sätze wörtlich in Anführungszeichen mit Sprecher angeben (jeden Satz nur einmal im Prompt):
  > Maya from @Image1 speaks with the voice of @Audio1 and says: "Wir fahren sofort los."
* **Kein Gerede / keine Musik:** Wenn Stille oder reine Atmo gewünscht ist, explizit `no speech` bzw. `no music` ergänzen.
* **Originalton 1:1 übernehmen (nur bei neuen Clips & Edits, nicht bei `extend`!):** Eine der festen Schlusszeilen als eigene letzte Zeile anfügen:
  ```text
  Copy the audio from @Audio1 as is.
  Keep @Video1's original audio unchanged.
  ```

### 3.3 Strenge Vorgaben für Input-Videos (`edit` / `extend`)
Externe Input-Videos werden von Meta **nicht** automatisch konvertiert – sie müssen vorab passen:
* Container: **MP4** oder **MOV**
* Bildrate: **exakt 24 fps**
* Auflösung: **exakt eine der 6 Output-Größen** (z. B. `1280x720` für `16:9`)
* Keine Smartphone-Rotations-Metadaten (Rotation in Pixel einbrennen)
* Dauer: jeder Clip **≥ 4 s**, alle Input-Videos zusammen **≤ 30 s**

Schnellkonvertierung per `ffmpeg` (Beispiel `16:9`):
```bash
ffmpeg -i input.mov -vf "scale=1280:720,fps=24" -c:v libx264 -c:a aac -ac 2 out.mp4
```

---

## 4. Kostenhinweis

`muse-video-2.0` berechnet **$0.08 pro Sekunde Output-Video** sowie **$0.08 pro Sekunde Input-Video** (`reference_videos` und `previous_video`). Referenzbilder, Referenz-Audios und natives Output-Audio kosten nichts extra.
