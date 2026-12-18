# Image Generation Providers Research (2026-12-18)

Zero-redundancy key reuse: every video provider's existing credential automatically powers its image models; OpenAI adds a dedicated provider entry in the per-user encrypted vault.

## 1. Google Gemini — Nano Banana Family (`google`)
- **Auth:** Reuses `GEMINI_API_KEY` (`x-goog-api-key`) or Vertex AI OAuth (`VERTEX_PROJECT` + service account).
- **Live verified model IDs (`GET /v1beta/models`):**
  - `gemini-nano-banana-3` (Nano Banana 3 — flagship, up to 4K/8K, alpha/layers)
  - `gemini-nano-banana-2.1` (Nano Banana 2.1 — fast, strong text & character consistency)
  - `gemini-3-pro-image` (Nano Banana Pro — studio fidelity)
  - `gemini-3.1-flash-lite-image` (Nano Banana 2 Lite — fastest, low cost)
- **Endpoint:** `POST {gemini_base_url}/models/{model}:generateContent` (or Vertex `aiplatform.googleapis.com/v1beta1/projects/{project}/locations/global/publishers/google/models/{model}:generateContent`).
- **Payload:**
  ```json
  {
    "contents": [{"role": "user", "parts": [{"text": "..."}]}],
    "generationConfig": {
      "responseModalities": ["IMAGE"],
      "imageConfig": {"aspectRatio": "16:9", "imageSize": "2K"}
    }
  }
  ```
- **Multi-reference / Editing:** Append `{"inlineData": {"mimeType": "...", "data": "<b64>"}}` parts to `contents[0].parts`.
- **Response:** `candidates[0].content.parts[*].inlineData` (`mimeType`, base64 `data`).

## 2. BytePlus ModelArk — Seedream Family (`modelark`)
- **Auth:** Reuses `ARK_API_KEY` (`Authorization: Bearer ...`).
- **Live verified model IDs (`ListModelActivations` + `ListFoundationModelVersions`):**
  - `dola-seedream-5-5-261028` (Seedream 5.5)
  - `dola-seedream-5-0-pro-260628` (Seedream 5.0 Pro)
  - `dola-seedream-5-0-flash-260915` (Seedream 5.0 Flash)
  - `seedream-4-5-251128` (Seedream 4.5)
- **Note:** Requires activation in BytePlus ModelArk Console (dynamic discovery filters `State == "Available"`, with static fallback when IAM discovery is not configured).
- **Endpoint:** `POST {ark_base_url}/images/generations`.
- **Payload:** `model`, `prompt`, `size` (`"1K"`, `"2K"`, `"4K"` or `"WxH"`), `response_format` (`"b64_json"` or `"url"`), optional `image` (single URL/data-URI or list for I2I/multi-ref), `watermark: false`.

## 3. Meta AI — Muse Image 2 (`meta`)
- **Auth:** Reuses `META_API_KEY` (`Authorization: Bearer ...`).
- **Live verified model ID (`GET https://api.meta.ai/v1/models`):**
  - `muse-image-2.0` (Muse Image 2.0)
- **Endpoints:**
  - `POST {meta_base_url}/images/generations` (T2I)
  - `POST {meta_base_url}/images/edits` (I2I / multi-ref up to 10 images referenced via `@Image1`, `@Image2`)
- **Payload:** `model`, `prompt`, `aspect_ratio` (`auto`, `1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `21:9`), `size` (`WxH`, overrides `aspect_ratio`), `response_format` (`"b64_json"`).

## 4. Kling AI — Kling Image 3.0 & Omni (`kling`)
- **Auth:** Reuses `KLING_API_KEY` (`Authorization: Bearer ...`, base URL `https://api-singapore.klingai.com`).
- **Proxy IDs & Upstream Mapping (async submit + poll):**
  - `kling-image-v3` → `POST /v1/images/generations` (`model_name: "kling-v3"`), poll `GET /v1/images/generations/{task_id}`
  - `kling-image-v3-omni` → `POST /v1/images/omni-image` (`model_name: "kling-v3-omni"`), poll `GET /v1/images/omni-image/{task_id}`
  - `kling-image-o1` → `POST /v1/images/omni-image` (`model_name: "kling-image-o1"`), poll `GET /v1/images/omni-image/{task_id}`
- **Payload:** `model_name`, `prompt`, `aspect_ratio`, `resolution` (`1k`/`2k`/`4k`), `n`, `image` / `image_list` (multi-ref `<<<image_1>>>`).

## 5. OpenAI — GPT Image 2.6 Family (`openai`)
- **Auth:** `OPENAI_API_KEY` (`Authorization: Bearer ...`, stored per user in encrypted vault or ENV).
- **Latest Generation Model IDs:**
  - `gpt-image-2.6-sunburst` (precision, complex layouts, dense typography, markup-guided edits)
  - `gpt-image-2.6-flare` (fast, high-quality everyday generation & iteration)
- **Endpoints:**
  - `POST {openai_base_url}/images/generations` (T2I)
  - `POST {openai_base_url}/images/edits` (multipart/form-data or JSON with up to 16 input images)
- **Parameters:** `model`, `prompt`, `size` (`1024x1024`, `1536x1024`, `1024x1536`, `auto`), `quality` (`low`, `medium`, `high`, `xhigh`, `max`), `background` (`auto`, `opaque`, `transparent`), `output_format` (`png`, `jpeg`, `webp`, `svg`, `gif`), `n`.
