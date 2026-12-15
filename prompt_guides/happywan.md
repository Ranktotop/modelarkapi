# HappyWan Prompting Guide

**Stand: 15. Dezember 2026**  
**Fokus:** Alibaba Cloud Model Studio `happywan` und `happywan-prime` für Text-to-Video, First/Last Frame, multimodale Referenzen (bis 70 Assets), Video-Editing und Video-Extension bis 45 Sekunden in einem Durchgang.

> **Grundregel:** Schreibe keinen losen Adjektiv-Haufen, sondern eine klare Regieanweisung mit **Rollen der Referenzen**, **Ablauf in zeitlicher Folge**, **Kamera & Licht** sowie **Ton/Dialog**.

---

## 1. Kernfakten (Alibaba Cloud Model Studio, `eu-central-1`)

| Eigenschaft | Wert |
|---|---|
| Modelle | `happywan` (Standard) und `happywan-prime` (schnellere Queue, identische Qualität & Features) |
| Dauer | `2` bis `45` Sekunden oder `auto` (`-1`), 24 fps |
| Auflösungen | `480p`, `720p`, `1080p` |
| Seitenverhältnisse | `adaptive`, `16:9`, `9:16`, `1:1`, `4:3`, `3:4`, `21:9` |
| Ausgabeformate | `mp4` (Standard), `mov` |
| Natives Audio | Standardmäßig aktiv (`generate_audio: true`), kein Aufpreis – Sprache, SFX und Musik in einem Pass |
| Referenzen (max. 70 gesamt) | bis 50 Bilder (≤ 30 MB), bis 10 Videos (≤ 200 MB, je 2–45 s, gesamt max. 45 s), bis 10 Audios (≤ 15 MB, je 2–45 s, gesamt max. 45 s) |
| Nicht vorhanden | kein `seed`, kein `negative_prompt`, kein `enhance_prompt`/`prompt_extend`, kein `return_last_frame` |

---

## 2. Modi & harte Regeln

1. **Text-to-Video (`text_to_video`)**: Frei wählbare Auflösung, Ratio und Dauer (`2–45` s oder `auto`).
2. **First / First+Last Frame (`image_to_video`, `first_last_frame`)**: Keyframe-Bilder dürfen **nicht** mit multimodalen Referenzen (`reference_image`, `reference_video`, `reference_audio`) im selben Request gemischt werden.
3. **Reference-to-Video (`reference_to_video`)**: Bis zu 70 Referenzen (50 Bilder, 10 Videos, 10 Audios). Referenzen werden im Prompt **pro Medientyp separat 1-basiert** adressiert:
   * `Image 1`, `Image 2`, …
   * `Video 1`, `Video 2`, …
   * `Audio 1`, `Audio 2`, …
4. **Video-Editing (`edit`)**: Benötigt ein Basisvideo (`base_video`, wird automatisch als `Video 1` übergeben) plus optionale Zusatzreferenzen. Erzwingt `aspect_ratio: "adaptive"` und `seconds: "auto"`.
5. **Video-Extension (`extend`)**: Akzeptiert **nur** das Basisvideo (`base_video`) und erzwingt `aspect_ratio: "adaptive"`. Gesamtlänge (Input + Verlängerung) darf 45 Sekunden nicht überschreiten.

---

## 3. Prompt-Aufbau für konsistente Ergebnisse

### 3.1 Struktur-Vorlage (Text-to-Video & kurze Szenen)

```text
[Szene & Subjekt] + [Handlung in zeitlicher Reihenfolge] + [Kamera & Einstellungsgröße] + [Licht, Look & Umgebung] + [Ton, Dialog & Musik]
```

**Beispiel (10 s):**
> Medium tracking shot following a barista in a sunlit Berlin café as she pours latte art into a ceramic cup, then smiles and slides it across the wooden counter toward the camera. Warm morning window light, shallow depth of field, natural handheld motion. Soft espresso machine hiss, clinking porcelain, quiet acoustic background ambience, no narration.

### 3.2 Lange Single-Pass-Szenen (15–45 Sekunden)

Nutze 30–45 Sekunden nur für Szenen mit echtem Handlungsbogen – und gliedere den Ablauf explizit in Zeitabschnitte oder klare Beats:

```text
0–8s:  Establishing wide shot …
8–20s: Camera pushes into a close-up as …
20–35s: Cut to over-the-shoulder angle …
35–45s: Slow pull-back to resolve the scene …
```

* Beschreibe **was konstant bleibt** (Kleidung, Licht, Requisiten, Schauplatz), wenn die Kamera die Perspektive wechselt.
* Vermeide überladene Szenenwechsel ohne räumlichen Bezug.

### 3.3 Multimodale Referenzen eindeutig zuweisen

Weise jedem Asset im Prompt explizit seine Rolle zu (Identität, Outfit, Umgebung, Bewegung, Stimme/Musik):

> The protagonist from Image 1 wearing the jacket from Image 2 walks through the rainy neon alley shown in Image 3. Match the dynamic Steadicam movement of Video 1. Use the voice tone from Audio 1 for her short spoken line in German: „Wir sind fast da.“ Keep her face and jacket consistent throughout all camera angles.

### 3.4 Editing (`edit`) & Extension (`extend`)

* **Edit:** Nenne klar **was geändert wird** und **was unverändert bleibt** (und ggf. den Zeitbereich):
  > Keep the camera motion, lighting and background of Video 1 unchanged. Replace the red coffee mug on the table with the glass bottle from Image 1, and change the soundtrack to subtle rain ambience from 0s to the end.
* **Extend:** Beschreibe nahtlos, wie Bewegung, Kamera und Ton nach dem letzten Moment von `Video 1` weiterlaufen.

---

## 4. Kostenhinweis für Prompts & Referenzen

Bei HappyWan werden **auch Input-Referenzvideos pro Sekunde abgerechnet** (`Input-Video-Sekunden × Input-Rate + Output-Sekunden × Output-Rate`). Schneide Referenzvideos daher vorab auf den tatsächlich benötigten Ausschnitt zu (Bilder, Audio-Referenzen und natives Output-Audio verursachen keinen Zusatzpreis).
