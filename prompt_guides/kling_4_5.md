# Kling 4.5 Preview Prompting Guide

**Stand: 18. Dezember 2026**  
**Fokus:** Kling AI `kling-4.5-preview` (Beta Launch 15.12.2026) für lange Single-Pass-Videos (3–45 Sekunden), First/Last-Frame-Animation und den kostensparenden **480p-Draft → 1080p-Final-Cut**-Workflow.

> **Grundregel:** Nutze bei längeren oder komplexen Szenen (10–45 s) zuerst **`480p`** als günstigen Draft ($0.049/s statt $0.197/s), prüfe Timing und Bewegung und rendere erst den passenden Entwurf über `draft_task_id` auf **`1080p`** hoch.

---

## 1. Kernfakten (`kling-4.5-preview`)

| Eigenschaft | Wert |
|---|---|
| Modell-ID | `kling-4.5-preview` (Aliase: `kling-4.5`, `kling-v4-5-preview`) |
| Dauer | `3` bis `45` ganze Sekunden oder `auto` (wird aus Prompt erkannt; ohne Angabe Default `30` s – im Studio sicherer Standard `5` s) |
| Auflösungen | **`480p`** (Draft Mode) und **`1080p`** (Final) – kein 720p, kein 4K |
| Seitenverhältnisse (T2V) | `adaptive` (Default, erkennt Angaben im Prompt wie „9:16“, sonst `16:9`), `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` |
| Modi | Text-to-Video, Image-to-Video (`first_frame`), First+Last Frame (`first_frame` + `last_frame`), Draft-to-Video (`draft_task_id`) |
| Bilder (`first_frame` / `last_frame`) | JPG/PNG, ≤ 30 MB, ≥ 300 px pro Seite, Seitenverhältnis zwischen `2:5` und `5:2`; `last_frame` nur zusammen mit `first_frame` |
| Prompt-Länge | bis **52.000 Zeichen** Englisch bzw. 22.000 nicht-Englisch (`E/52000 + N/22000 <= 1`); positive und negative Hinweise im selben Prompt |
| Natives Audio | Fest integriert (Dialog, SFX, Ambience – kein separater Audio-Toggle) |
| Nicht in 4.5 Preview | kein Omni/Multi-Reference, kein Motion Control, kein separates `negative_prompt`-Feld |

---

## 2. Draft-Mode-Workflow (`480p` → `1080p`)

1. **Draft erzeugen:** Starte Text-to-Video oder Image-to-Video mit `resolution: "480p"`.
2. **Prüfen:** Kontrolliere Bildaufbau, Timing, Übergänge und Audio im 480p-Video.
3. **Final Cut rendern (innerhalb von 14 Tagen):** Schicke einen neuen Request an `kling-4.5-preview` mit `draft_task_id: "<id-des-480p-jobs>"` und `resolution: "1080p"` (ohne `prompt`, `references`, `seconds` oder `aspect_ratio` – diese werden 1:1 vom Draft übernommen).
4. **Abrechnung:** Draft (`480p`: $0.049/s Promo) und Final Cut (`1080p`: $0.197/s Promo) werden getrennt abgerechnet.

---

## 3. Prompt-Aufbau für lange Szenen & First/Last Frame

### 3.1 Text-to-Video (3–45 Sekunden)
* **Klare Szenen-Beats statt Stichwortliste:** Beschreibe Schauplatz, Hauptfigur, Handlung in zeitlicher Folge, Kamerabewegung, Licht und gewünschte Geräusche/Dialoge.
* **Länge & Format steuern:** Wenn `seconds` oder `aspect_ratio` explizit gesetzt sind, haben die Parameter Vorrang vor Textangaben im Prompt. Bei `seconds: "auto"` bzw. `aspect_ratio: "adaptive"` wertet Kling 4.5 explizite Hinweise im Prompt aus (z. B. *„15-second 9:16 vertical clip“*).
* **Negative Vorgaben direkt einbauen:** Da es kein separates `negative_prompt`-Feld gibt, formuliere klare Vermeidungen am Ende des Prompts (z. B. *„Avoid abrupt cuts, distorted limbs, and text overlays.“*).

### 3.2 First Frame & First+Last Frame
* Ein Text-Prompt ist bei Kling 4.5 Preview auch für Image-to-Video **Pflicht**.
* Beschreibe explizit, **wie** sich die Szene vom Startbild in die Handlung bzw. bis zur Endpose im `last_frame` entwickelt – inklusive Kontinuität bei Gesicht, Kleidung, Licht und Kamerafahrt:
  > Photorealistic fashion commercial. Start from the model in the opening frame, keeping her facial features, outfit and warm studio light consistent as she turns smoothly toward the window and settles naturally into the closing pose. Slow dolly-in, subtle fabric rustle and soft room ambience. Avoid abrupt cuts or unnatural motion.

---

## 4. Kostenhinweis

* **480p Draft:** $0.049/s Promo (Listenpreis $0.066/s) → 10 s = **$0.49**
* **1080p Final:** $0.197/s Promo (Listenpreis $0.246/s) → 10 s = **$1.97**, 45 s = **$8.87**
* Achte bei `seconds: "auto"` darauf, eine gewünschte Dauer im Prompt zu nennen – ohne Angabe fällt Kling 4.5 Preview auf **30 Sekunden** zurück.
