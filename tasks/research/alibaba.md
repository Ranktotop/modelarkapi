# Alibaba Cloud Model Studio (DashScope) – HappyWan Capability-Katalog

Stand der Recherche: **2026-12-15**. Primärquellen: offizielle Alibaba-Cloud-Model-Studio-Doku (`alibabacloud.com`) sowie **kostenlose Read-only-Live-Verifikation** am 2026-12-15 gegen den Workspace in `eu-central-1` (Frankfurt).

---

## 0. TL;DR für die Proxy-Integration

* **Provider-Plattform:** Alibaba Cloud Model Studio (DashScope / Bailian), direkte Hersteller-API ohne Drittanbieter.
* **Modelle (live verifiziert 2026-12-15, `eu-central-1`):**
  * `happywan` (Standard, Release `2026-12-08`)
  * `happywan-prime` (schnellere Prioritäts-Lane; identische Fähigkeiten und Qualität, andere Preisstruktur)
* **Host-Format (zwingend workspace-spezifisch):**
  `https://{WorkspaceId}.{region}.maas.aliyuncs.com`
  * `{WorkspaceId}` hat im neuen internationalen Portal das Format `ws-…` (in älteren/CN-Workspaces teils `llm-…`), **nicht** die 16-stellige Account-UID.
  * API-Key, `WorkspaceId` und `region` sind strikt regionsgebunden (kein Cross-Region-Routing).
  * Generische Domains wie `dashscope-intl.aliyuncs.com` akzeptieren den Frankfurt-Key nicht (**live verifiziert: HTTP 401**).
* **Auth:** `Authorization: Bearer <ALIBABA_API_KEY>`, JSON (`Content-Type: application/json`).
* **Kostenloser Credential-Check (live verifiziert):**
  `GET /api/v1/models?providers=happywan&language=en-US` → HTTP 200, liefert `happywan` + `happywan-prime` inkl. Beschreibung, Features und aktueller USD-Preistabelle.
* **Kein temporärer OSS-Upload in `eu-central-1` (live verifiziert):**
  `GET /api/v1/uploads?action=getPolicy&model=happywan` liefert **HTTP 404** auf `{WorkspaceId}.eu-central-1.maas.aliyuncs.com`.
  * Externe `https://`-URLs werden direkt durchgereicht.
  * Lokale Uploads/Outputs laufen über `ReferenceResolver.public_url()` (erfordert `PUBLIC_BASE_URL` für Video/Audio; Bilder bis Limit können zusätzlich als `data:{mime};base64,…` übergeben werden).
* **Polling-Eigenheit (live verifiziert):**
  `GET /api/v1/tasks/{unbekannte_id}` liefert **HTTP 200** (nicht 404!) mit `output.task_status == "UNKNOWN"`.
* **Ergebnis-Aufbewahrung:** `task_id` und `output.video_url` (`*.aliyuncs.com`) verfallen nach **24 Stunden** → Proxy lädt fertige Videos in `OutputStore` herunter.

---

## 1. Endpunkte & Protokoll

Base URL: `https://{WorkspaceId}.{region}.maas.aliyuncs.com` (z. B. `region = eu-central-1`, `ap-southeast-1`, `us-east-1`, `ap-northeast-1`, `cn-hongkong`, `cn-beijing`).

| Zweck | Methode & Pfad | Status (Verifikation) | Hinweise |
|---|---|---|---|
| Modell-Discovery / Key-Check | `GET /api/v1/models?providers=happywan&language=en-US` | **live verifiziert (HTTP 200)** | Kostenlos, read-only; liefert `output.models[]` |
| Video-Task erstellen | `POST /api/v1/services/aigc/video-generation/video-synthesis` | Doku (bezahlt, nicht live aufgerufen) | Pflicht-Header: `X-DashScope-Async: enable` |
| Task-Status abfragen | `GET /api/v1/tasks/{task_id}` | **live verifiziert (HTTP 200)** | Unbekannte/abgelaufene IDs liefern HTTP 200 mit `task_status: "UNKNOWN"` |
| Tasks auflisten | `GET /api/v1/tasks` | **live verifiziert (HTTP 200)** | Paginiert (`page_no`, `page_size`, `total_page`) |
| Task abbrechen | `POST /api/v1/tasks/{task_id}/cancel` | Doku | Nur im Status `PENDING` möglich |
| Temporärer OSS-Upload | `GET /api/v1/uploads?action=getPolicy&model=happywan` | **live verifiziert: HTTP 404 in `eu-central-1`** | Auf Frankfurt-Workspace nicht verfügbar |

### Fehlerformat (live verifiziert)

Gateway-Fehler (z. B. HTTP 400):
```json
{
  "request_id": "59fa4ffe-170b-9830-a415-cbf55099c2f6",
  "code": "BadRequest.IllegalEndpoint",
  "message": "Workspace endpoint is invalid."
}
```

### Task-Status-Enum

* Laufend: `PENDING`, `RUNNING`
* Terminal: `SUCCEEDED`, `FAILED`, `CANCELED`
* Nicht vorhanden / abgelaufen (> 24 h): `UNKNOWN` (bei HTTP 200!)

---

## 2. Modelle & Live-Preise (`eu-central-1`, Stand 2026-12-15)

Quelle: Live-Antwort von `GET /api/v1/models?providers=happywan&language=en-US`.

Beide Modelle haben `capabilities: ["VG"]`, `features: ["omni-modal-r2v", "first-last-frame2v", "video-edit", "video-extension"]`, `request_modality: ["Text", "Image", "Audio", "Video"]`, `response_modality: ["Video"]`.

### Abrechnungsformel

$$\text{Kosten} = (\text{Input-Video-Sekunden} \times \text{Input-Rate}) + (\text{Output-Video-Sekunden} \times \text{Output-Rate})$$

* Bilder, Audio-Referenzen und natives Output-Audio kosten keinen Aufpreis.
* Fehlgeschlagene Tasks (`FAILED`) werden nicht berechnet.

### Live-Preise in USD pro Sekunde (`eu-central-1`, Global Deployment Scope)

| Modell | Auflösung | Video Input (USD/s) | Video Output (USD/s) | Basis in `model_prices.yaml` (720p Output) |
|---|---|---|---|---|
| `happywan` | 480P | `0.041256` | `0.041256` | – |
| `happywan` | 720P | `0.082513` | `0.082513` | **`0.0825`** (exakt `0.082513`) |
| `happywan` | 1080P | `0.165025` | `0.165025` | – |
| `happywan-prime` | 480P | `0.03816` | `0.0636` | – |
| `happywan-prime` | 720P | `0.076319` | `0.127199` | **`0.1272`** (exakt `0.127199`) |
| `happywan-prime` | 1080P | `0.152639` | `0.254399` | – |

---

## 3. Request-Schema (`POST /api/v1/services/aigc/video-generation/video-synthesis`)

```json
{
  "model": "happywan",
  "input": {
    "prompt": "…",
    "media": [
      { "type": "reference_image", "url": "https://…" }
    ]
  },
  "parameters": {
    "reference_task_type": "auto",
    "resolution": "720P",
    "ratio": "adaptive",
    "duration": -1,
    "audio": true,
    "watermark": false,
    "output_format": "mp4"
  }
}
```

### `input`

| Feld | Typ | Regeln |
|---|---|---|
| `prompt` | string | Bis 25.000 Zeichen (EN/ZH u. a.). In Referenz-Modi positionsbasiert: `Image 1`, `Video 1`, `Audio 1` (pro Typ separat 1-basiert gezählt). Mindestens `prompt` oder `media` erforderlich. |
| `media[]` | array | Objekte `{ "type": "...", "url": "..." }`. |

#### `input.media[].type`

| Wert | Beschreibung | Limit | Größe / Formate / Dauer |
|---|---|---|---|
| `first_frame` | Startbild (Keyframe) | max. 1 | ≤ 30 MB; JPEG, PNG, BMP, WEBP, HEIC, HEIF, TIFF, GIF (1. Frame); 240–8000 px, Ratio ≤ 8:1 |
| `last_frame` | Endbild (Keyframe) | max. 1 | wie `first_frame` |
| `reference_image` | Referenzbild | max. 50 | wie `first_frame` |
| `reference_video` | Referenz-/Basisvideo | max. 10 | ≤ 200 MB; MP4, MOV; je 2–45 s, **gesamt max. 45 s**; 240–4096 px |
| `reference_audio` | Referenz-Audio | max. 10 | ≤ 15 MB; MP3, WAV; je 2–45 s, **gesamt max. 45 s** |

* **Gesamtlimit:** max. **70** Einträge (50 Bilder + 10 Videos + 10 Audios).
* **Strikte Exklusivität:** `first_frame` / `last_frame` dürfen **nicht** mit `reference_image` / `reference_video` / `reference_audio` im selben Request gemischt werden (`InvalidParameter`).

### `parameters`

| Feld | Typ | Werte / Default | Regeln |
|---|---|---|---|
| `reference_task_type` | string | `auto` (Default), `reference`, `edit`, `extend` | `auto` für T2V & First/Last-Frame; `reference` für R2V; `edit` erfordert `ratio: "adaptive"` + `duration: -1`; `extend` erlaubt nur `reference_video` + erfordert `ratio: "adaptive"` (Input + Extension ≤ 45 s). |
| `resolution` | string | `480P`, `720P`, `1080P` (Großbuchstabe `P`!) | Mapping aus Unified `480p`/`720p`/`1080p` → `.upper()`. |
| `ratio` | string | `adaptive` (Default), `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` | Bei `edit` und `extend` zwingend `adaptive`. |
| `duration` | int | `-1` (Default/auto) oder `2..45` | Bei `edit` zwingend `-1`. |
| `audio` | bool | `true` (Default) / `false` | Natives synchrones Audio (Sprache, SFX, Musik). |
| `watermark` | bool | `false` (Default) / `true` | Plattform-Wasserzeichen. |
| `output_format` | string | `mp4` (Default), `mov` | Ausgabe-Container (H.264, 24 fps). |

* **Nicht unterstützt (im Unterschied zu älteren Wan-Modellen):** kein `seed`, kein `prompt_extend`, kein `negative_prompt`, kein `return_last_frame`.

---

## 4. Response-Schema (`GET /api/v1/tasks/{task_id}`)

Erfolgreicher Abschluss laut Doku:
```json
{
  "request_id": "…",
  "output": {
    "task_id": "…",
    "task_status": "SUCCEEDED",
    "submit_time": "…",
    "scheduled_time": "…",
    "end_time": "…",
    "orig_prompt": "…",
    "video_url": "https://dashscope-result-….aliyuncs.com/…/video.mp4"
  },
  "usage": {
    "video_count": 1,
    "duration": 5.0,
    "input_video_duration": 0.0,
    "output_video_duration": 5.0,
    "fps": 24,
    "SR": 720,
    "ratio": "16:9",
    "output_format": "mp4"
  }
}
```

---

## 5. Offene Punkte (bei erstem echten Testlauf verifizieren)

1. **Base64 vs. HTTPS-URL für Medien:** Doku nennt `data:{MIME_type};base64,{data}` für `media[].url`. Ob das in `eu-central-1` nur für Bilder oder auch für kurze Audio-/Video-Clips greift, wird erst beim ersten echten Create-Call bestätigt (sicherster Default: `public_url()` für Video/Audio und wenn `PUBLIC_BASE_URL` gesetzt ist; Base64-Data-URI als Fallback für Bilder ohne `PUBLIC_BASE_URL`).
2. **Exakte Download-Host-Domain in `eu-central-1`:** Erwartet wird `*.aliyuncs.com` (z. B. `dashscope-result-….oss-eu-central-1.aliyuncs.com`). Allowlist-Suffix `.aliyuncs.com` deckt das ab; beim ersten Download gegen echte URL verifizieren.
3. **Fehlerfelder bei `task_status == "FAILED"`:** Erwartet werden `output.code` und `output.message` (Standard-DashScope-Schema); beim ersten Fehlerfall absichern.
4. **Abbrechen (`POST /api/v1/tasks/{task_id}/cancel`):** Im `delete_video`-Flow gegen laufende/wartende Tasks testen (in `PENDING` laut Doku abbrechbar, in `RUNNING` evtl. Ablehnung → Proxy behandelt lokalen Delete trotzdem sauber wie bei Kling/Google).
5. **Audio-only-Referenz (`reference_audio` ohne Bild/Video):** Prüfen, ob HappyWan reine Audio-Referenzen ohne Bild/Video erlaubt oder visuelle Referenz verlangt.
