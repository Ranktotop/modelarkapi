# Meta Model API – Muse Video 2 Capability-Katalog

Stand der Recherche: **2026-12-17**. Primärquellen: offizielle Meta-Model-API-Dokumentation (`dev.meta.ai/docs/muse-video`, `/docs/api-reference/videos/*`, `/docs/api-reference/files/*`, `/docs/pricing-rate-limits`, `/docs/authentication`, `/docs/error-handling`, `/docs/skills/muse-video-2-guide.md`) sowie **kostenlose Read-only-Live-Verifikation** am 2026-12-17 gegen `https://api.meta.ai/v1`.

---

## 0. TL;DR für die Proxy-Integration

* **Provider-Plattform:** Meta Model API (`https://api.meta.ai/v1`), direkte Hersteller-API ohne Drittanbieter.
* **Modell (live verifiziert 2026-12-17):**
  * `muse-video-2.0` (`owned_by: "meta"`)
* **Auth:** `Authorization: Bearer <META_API_KEY>` (Key-Format `LLM_<numeric_id>_<secret>`).
* **Kostenloser Credential-Check (live verifiziert):**
  * `GET /v1/models` → HTTP 200, liefert u. a. `muse-video-2.0`.
  * `GET /v1/videos?limit=1` → HTTP 200 (`{"object":"list","data":[],"has_more":false,"cursor":null}`) bestätigt, dass Videogenerierung im Account aktiviert ist (andernfalls HTTP 404).
* **Create-Format (wichtige Eigenheit):**
  * `POST /v1/videos` akzeptiert ausschließlich **`application/json`** (kein `multipart/form-data`).
* **Dateihandling (Files API live verifiziert):**
  * `GET /v1/files?limit=1` → HTTP 200.
  * `POST /v1/files` (`purpose=user_data`, optional `expires_after[anchor]=created_at`, `expires_after[seconds]=3600..2592000`, bis 1 GiB/Datei, 100 GiB Team-Speicher) ist der von Meta empfohlene Weg für eigene/lokale Medien und Videos > 50 MiB.
  * Externe `https://`-URLs werden direkt als `image_url` / `video_url` / `audio_url` durchgereicht; bereits abgeschlossene Meta-Jobs können bei `edit`/`extend` direkt per `{"video_id": "..."}` referenziert werden.
* **Download & Aufbewahrung:**
  * `GET /v1/videos/{video_id}/content` liefert das fertige MP4 direkt mit Bearer-Auth (H.264, 24 fps, 720p, AAC-Audio).
  * Fertige Videos bleiben **30 Tage** ab Abschluss abrufbar (kein Zero Data Retention).
* **Kein upstream Delete/Cancel:** Die API bietet `POST /v1/videos`, `GET /v1/videos`, `GET /v1/videos/{video_id}`, `GET /v1/videos/{video_id}/content` (kein `DELETE /v1/videos/{video_id}` dokumentiert) → `delete_video` entfernt den Job lokal aus `ProviderJobStore` und `OutputStore`.

---

## 1. Endpunkte & Protokoll

Base URL: `https://api.meta.ai/v1`

| Zweck | Methode & Pfad | Status (Verifikation) | Hinweise |
|---|---|---|---|
| Modell-Discovery / Key-Check | `GET /v1/models` | **live verifiziert (HTTP 200)** | Kostenlos, read-only; liefert `data[]` inkl. `muse-video-2.0` |
| Einzelmodell abfragen | `GET /v1/models/muse-video-2.0` | **live verifiziert (HTTP 200)** | Kostenlos, read-only |
| Video-Job erstellen | `POST /v1/videos` | Doku (bezahlt, nicht live aufgerufen) | Zwingend JSON (`Content-Type: application/json`) |
| Job-Status abfragen | `GET /v1/videos/{video_id}` | **live verifiziert (HTTP 404 für unbekannte ID)** | `status`: `queued`, `in_progress`, `completed`, `failed` |
| Projekt-Videos auflisten | `GET /v1/videos` | **live verifiziert (HTTP 200)** | `limit`, `order` (`asc`/`desc`), `cursor` |
| Video herunterladen | `GET /v1/videos/{video_id}/content` | Doku | Binär-MP4 (`video/mp4`) mit Bearer-Auth |
| Datei hochladen | `POST /v1/files` | Doku (`GET /v1/files` **live HTTP 200**) | Multipart: `purpose=user_data`, optional `expires_after`, `file` zuletzt |
| Datei löschen | `DELETE /v1/files/{file_id}` | Doku | Gibt Team-Kontingent (100 GiB) frei |

### Fehlerformat (live verifiziert)

OpenAI-kompatibler JSON-Envelope (Hinweis: unbekannte Pfade liefern HTTP 404 mit leerem Body):
```json
{
  "error": {
    "code": "video_not_found",
    "message": "Video with id video_does_not_exist_check was not found.",
    "param": "video_id",
    "type": "invalid_request_error"
  }
}
```

Wichtige HTTP-Codes & Fehlercodes:
* `400` (`invalid_request_error`, `content_policy_violation`, `unsupported_parameter`, `unsupported_value`): ungültige Parameter, unbekanntes `@Image`/`@Video`/`@Audio`-Tag, abgelehntes Referenzbild, nicht abrufbare URL, fehlender `safety_identifier` (falls projektweit vorgeschrieben).
* `401` (`authentication_error` / `invalid_api_key`): fehlender, ungültiger oder widerrufener Key.
* `402` (`billing_error` / `billing_not_configured`): fehlendes Zahlungsmittel / Guthaben.
* `403` (`user_blocked` u. a.): fehlende Berechtigung oder gesperrter Endnutzer.
* `404` (`model_not_found`, `file_not_found`, `video_not_found`): Ressource nicht gefunden oder Video-Feature deaktiviert.
* `413` (`payload_too_large`): Request-Body zu groß.
* `429` (`rate_limit_error` / `rate_limit_exceeded`): Team-Rate-Limit überschritten (`Retry-After`).
* `500` / `503` (`server_shutting_down`, `service_overloaded`, `backend_unavailable`) / `504` (`gateway_timeout`): temporäre Serverfehler.

### Job-Status-Enum

* Laufend: `queued`, `in_progress` (`progress` bleibt `0` bis zum Abschluss und springt dann auf `100`).
* Terminal: `completed`, `failed`.
* Bei `failed`: `error` enthält `{ "code", "message", "retryable", "block_reasons"? }`.

---

## 2. Preise (Standard Mode, Stand 2026-12-17)

Quelle: `https://dev.meta.ai/docs/pricing-rate-limits#muse-video-pricing`.

| Modell | Nutzung | Preis (USD) | Basis in `model_prices.yaml` |
|---|---|---|---|
| `muse-video-2.0` | Generiertes Video (Output) | **$0.08 / Sekunde** | **`0.08`** |
| `muse-video-2.0` | Input-Video (`reference_videos`, `previous_video`) | **$0.08 / Sekunde** | *(zusätzlich bei Edit/Extend)* |

* Natives Output-Audio, Referenzbilder (`reference_images`) und Referenzaudio (`reference_audios`) kosten keinen Aufpreis.
* Abrechnungsformel: $(\text{Input-Video-Sekunden} + \text{Output-Sekunden}) \times \$0.08$.
* Standard Mode: Inhalte werden nicht zum Training künftiger Meta-Modelle verwendet.

---

## 3. Request-Schema (`POST /v1/videos`)

```json
{
  "model": "muse-video-2.0",
  "prompt": "Night, a roadside diner. A trucker slams his plate down: \"I said no onions.\"",
  "reference_images": [{ "file_id": "file-abc123" }],
  "reference_videos": [{ "video_id": "video_abc123" }],
  "reference_audios": [{ "audio_url": "https://example.com/voice.wav" }],
  "previous_video": { "video_id": "video_abc123" },
  "duration": 10,
  "ratio": "16:9",
  "resolution": "720p",
  "safety_identifier": "a1b2c3d4"
}
```

### Parameter

| Feld | Typ | Pflicht | Regeln & Defaults |
|---|---|---|---|
| `model` | string | Ja | `"muse-video-2.0"` |
| `prompt` | string | Ja | 1–32.000 Zeichen (nicht nur Whitespace). Medien-Tags sind **case-sensitiv**: `@Image1`, `@Video1`, `@Audio1` (1-basiert pro Typ). `previous_video` wird als `"the previous video"` oder nächstes `@Video`-Tag nach `reference_videos` benannt. Ein Tag auf nicht vorhandenes Medium gibt HTTP 400. |
| `reference_images` | array | Nein | Bis **20** Bilder (`{ "image_url": "..." }` oder `{ "file_id": "..." }`). Formate: JPEG, PNG, GIF, WebP, ICO; ≤ 50 MB; 16–16.384 px pro Seite. First-Frame wird als Referenzbild übergeben. |
| `reference_videos` | array | Nein | Bis **5** Videos (`{ "video_url": "..." }`, `{ "file_id": "..." }` oder `{ "video_id": "..." }`). MP4/MOV, **exakt 24 fps**, **exakt eine der 6 Output-Größen**, keine Rotation, ≥ 4 s, einzeln ≤ 30 s (720 Frames). URL ≤ 50 MiB, `file_id` ≤ 192 MiB (gesamt ≤ 640 MiB). |
| `reference_audios` | array | Nein | Bis **5** Audios (`{ "audio_url": "..." }` oder `{ "file_id": "..." }`). MP3, WAV, OGG, FLAC, M4A; gesamt ≤ 128 MiB. |
| `previous_video` | object | Nein | Genau 1 Clip (`video_url`, `file_id` oder `video_id`), Fortsetzung ab letztem Frame. Muss exakt Output-Größe der gewählten `ratio` bei 24 fps ohne Rotation sein, ≥ 4 s, < 65 s. Zählt ins 30-s-Gesamtlimit aller Input-Videos (nicht ins 5-Video-Limit von `reference_videos`). Output ist nur der neue Clip. |
| `duration` | int | Nein | Ganze Sekunden **`4` bis `30`**, Default **`10`**. |
| `ratio` | enum | Nein | `16:9` (Default), `9:16`, `4:3`, `3:4`, `1:1`, `21:9`. |
| `resolution` | enum | Nein | Ausschließlich **`720p`** (Default). |
| `safety_identifier` | string | Nein | Optionale pseudonyme Endnutzer-ID (≤ 64 Zeichen); als `provider_options.meta.safety_identifier` durchreichbar. |
| `moderation` | enum | Nein | `low` oder `auto` (nur falls modellseitig aktiviert; sonst 400); als `provider_options.meta.moderation` durchreichbar. |

### Feste 720p-Ausgabegrößen

| `ratio` | Pixelgröße (`size`) |
|---|---|
| `16:9` | `1280x720` |
| `9:16` | `720x1280` |
| `4:3` | `960x720` |
| `3:4` | `720x960` |
| `1:1` | `720x720` |
| `21:9` | `1680x720` |

---

## 4. Mapping auf unsere Unified API (`/v1/videos`)

| Unified Task | Meta-Payload |
|---|---|
| `text_to_video` | `prompt`, `duration`, `ratio`, `resolution: "720p"` |
| `image_to_video` | `first_frame` → `reference_images: [item]` (erstes Bild = `@Image1`) |
| `reference_to_video` | `reference` (Bilder/Videos/Audios; max. 20 Bilder, 5 Videos, 5 Audios) → `reference_images`, `reference_videos`, `reference_audios` |
| `edit` | `base_video` zuerst in `reference_videos` (`@Video1`) + optionale weitere Referenzen (Bilder/Videos/Audios, gesamt max. 5 Videos inkl. `base_video`) |
| `extend` | `base_video` → `previous_video` + optionale zusätzliche Referenzen (`reference_images`, `reference_audios`, `reference_videos`) |

*(Kein `first_last_frame`-Modus, da Muse Video 2 keinen dezidierten Endframe-Slot hat.)*

### Medienauflösung (Empfehlung)

1. `task_id` eines abgeschlossenen Meta-Jobs (`vid-meta-…` mit bekanntem `upstream.video_id`) → direkt `{"video_id": "<meta_video_id>"}` (kein Re-Upload/Re-Download).
2. Externe `https://`-URL (nicht eigene Proxy-Media-URL) → direkt `{"image_url" | "video_url" | "audio_url": url}`.
3. Alle übrigen Quellen (lokale Uploads `file_id`, eigene Proxy-URLs, `data:`-URIs, Outputs anderer Provider) → Upload über `POST /v1/files` (`purpose=user_data`, `expires_after[anchor]=created_at`, `expires_after[seconds]=86400`) → `{"file_id": "<meta_file_id>"}`.
