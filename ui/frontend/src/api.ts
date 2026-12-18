export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  if ((options.method || "GET").toUpperCase() !== "GET") {
    headers.set("X-UI-Request", "1");
  }
  const response = await fetch(path, { ...options, headers, credentials: "same-origin" });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = body?.error?.message || body?.detail || body?.error || `HTTP ${response.status}`;
    throw new Error(String(message));
  }
  return body as T;
}

export function referencePreviewUrl(ref: { id: string; preview_url?: string }): string {
  return ref.preview_url || `/api/references/${encodeURIComponent(ref.id)}`;
}

export async function fileFromImageUrl(imageUrl: string, baseName = "studio-image"): Promise<File> {
  const resp = await fetch(imageUrl, { credentials: "same-origin" });
  if (!resp.ok) throw new Error("Bild konnte nicht geladen werden");
  const blob = await resp.blob();
  const mime = blob.type || "image/png";
  const ext =
    mime === "image/jpeg"
      ? "jpg"
      : mime === "image/webp"
        ? "webp"
        : mime === "image/gif"
          ? "gif"
          : "png";
  return new File([blob], `${baseName}.${ext}`, { type: mime });
}
