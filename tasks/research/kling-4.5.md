# Kling 4.5 Preview – API-Recherche & Capability-Katalog

Stand der Recherche: **2026-12-18**. Primärquellen: offizielle Kling-AI-Developer-Dokumentation (`https://kling.ai/document-api/api/video/4-5-preview/*.md`, `/pricing/base/video.md`, `/updates/api.md`, Beta Launch **2026-12-15**).

---

## 0. TL;DR für die Proxy-Integration

* **Kein neuer Provider / kein neuer API-Key nötig:** Läuft über den bestehenden **`kling`**-Provider (`https://api-singapore.klingai.com`, `Authorization: Bearer <KLING_API_KEY>`).
* **API-Generation:** Ausschließlich **Neue API** (Modell im Pfad, Status via `GET /tasks?task_ids=...`, Status-Enum `submitted|processing|succeeded|failed`). Kein Legacy-`/v1/videos/...`-Endpunkt.
* **Modell-ID:** `kling-4.5-preview` (Launch Stage: `preview`; Aliase `kling-4.5`, `kling-v4-5-preview` sinnvoll).
* **Endpunkte (alle unter `https://api-singapore.klingai.com`):**
  * `POST /text-to-video/kling-4.5-preview`
  * `POST /image-to-video/kling-4.5-preview` (First Frame + optional Last Frame)
  * `POST /draft-to-video/kling-4.5-preview` (480p-Draft → 1080p Final Cut innerhalb von 14 Tagen)
  * `GET /tasks?task_ids={id}` / `GET /tasks?external_task_ids={external_id}` (Polling & Create-Recovery)
* **Besonderheiten gegenüber Kling 3.0:**
  * **3–45 Sekunden** in einem Durchgang (oder weglassen → aus Prompt abgeleitet, sonst 30 s Default).
  * **Auflösungen:** nur **`480p`** (Draft Mode) und **`1080p`** (Final) – **kein 720p, kein 4K**.
  * **Ratios (bei Text-to-Video):** `adaptive` (Default), `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16`. Bei Image-to-Video folgt das Seitenverhältnis dem Startbild.
  * **Prompt-Limit:** bis **52.000 Zeichen** Englisch bzw. 22.000 nicht-Englisch (`E/52000 + N/22000 <= 1`). Positive und negative Beschreibungen direkt im Prompt (kein separates `negative_prompt`-Feld).
  * **Natives Audio:** integriert (kein `generate_audio`-Schalter).
  * **Kein Omni / Multi-Reference / Multi-Shot / Motion Control** in 4.5 Preview (diese Features liegen in Kling 3.0 / 4.0 / 4.0 Flash).
  * **Draft Mode (`480p` → `1080p`):** Ein 480p-Ergebnis liefert in `data[].outputs[].id` die `draft_id` (+ `expires_at`, 14 Tage gültig). `POST /draft-to-video/kling-4.5-preview` mit `{ "draft_id": "...", "settings": { "resolution": "1080p" } }` rendert den Final Cut (ohne Prompt/Duration/Ratio). Beide Schritte werden separat abgerechnet.
  * **`settings.prompt_mode`:** `director` (Default) oder `precision` (Enterprise-Allowlist; optional über `provider_options.kling.prompt_mode`).

---

## 1. Endpunkte & Schemata

### 1.1 Text-to-Video (`POST /text-to-video/kling-4.5-preview`)

```json
{
  "prompt": "...",
  "settings": {
    "duration": 10,
    "resolution": "1080p",
    "aspect_ratio": "16:9",
    "prompt_mode": "director"
  },
  "options": {
    "external_task_id": "...",
    "watermark_info": { "enabled": false }
  }
}
```

### 1.2 Image-to-Video (`POST /image-to-video/kling-4.5-preview`)

* `contents[]` mit:
  * `{ "type": "prompt", "text": "..." }` (**Pflicht**!)
  * `{ "type": "first_frame", "url": "<https-url oder raw-base64>", "id": "image_1" }` (**Pflicht**; JPG/PNG, ≤ 30 MB, ≥ 300 px, Ratio 2:5..5:2)
  * `{ "type": "last_frame", "url": "<https-url oder raw-base64>", "id": "image_2" }` (optional; `last_frame` allein nicht erlaubt; Reihenfolge erst `first_frame`, dann `last_frame`)
* `settings`: `resolution` (`480p` | `1080p`), `duration` (`3..45`), optional `prompt_mode` (`director` | `precision`). **Kein `aspect_ratio`!**

### 1.3 Draft-to-Video (`POST /draft-to-video/kling-4.5-preview`)

```json
{
  "draft_id": "<outputs[0].id des 480p-Tasks>",
  "settings": { "resolution": "1080p" },
  "options": {
    "external_task_id": "...",
    "watermark_info": { "enabled": false }
  }
}
```

* Akzeptiert weder `prompt`, `contents`, `duration` noch `aspect_ratio`.
* Nur `1080p` zulässig; `draft_id` muss zu einem `succeeded` 480p-Task desselben Accounts innerhalb der 14-Tage-Frist gehören.

### 1.4 Polling (`GET /tasks?task_ids={task_id}`)

* Response `data[0]`:
  * `status`: `submitted`, `processing`, `succeeded`, `failed`
  * `outputs[]`: `{ "type": "video", "id": "...", "url": "...", "watermark_url": "...", "duration": "...", "expires_at": <ms bei 480p> }`
  * `usage`: `{ "input_duration": "0", "output_duration": "10" }`
  * `billing[]`: Abrechnungsdetails (`charge_type`, `amount`, `currency`, `list_price`, `list_price_original`).

---

## 2. Preise (offizielle Kling-Preistabelle, Stand 2026-12-18)

| Modus / Auflösung | Promo-Preis (Limited-Time Offer) | Listenpreis |
|---|---|---|
| 480p (Draft) | `0.31 Units` / **$0.049 / s** | `0.42 Units` / $0.066 / s |
| 1080p (direkt) | `1.25 Units` / **$0.197 / s** | `1.57 Units` / $0.246 / s |
| Draft → 1080p Final Cut | `1.25 Units` / **$0.197 / s** | `1.57 Units` / $0.246 / s |

* Basis in `model_prices.yaml`: **`0.197`** USD/s (1080p Promo-Preis; 480p-Draft kostet $0.049/s).
* Natives Audio ist im Sekundenpreis enthalten.
