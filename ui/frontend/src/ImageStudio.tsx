import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, fileFromImageUrl, referencePreviewUrl } from "./api";
import {
  effectiveCapabilities,
  groupModels,
  jobSourceRoute,
  parameterDefault,
  parameterValues,
  providerLabel,
  routeLabel,
} from "./capabilities";
import { Icon } from "./icons";
import { ConfirmModal, StatusPill } from "./Modals";
import { ModelPicker } from "./ModelPicker";
import { estimateImageCost, formatCostCompact, formatCostSummary } from "./pricing";
import type { Job, PricingFx, PromptOptimizerStatus, Reference, StudioModel } from "./types";

type ImageStudioProps = {
  models: StudioModel[];
  promptOptimizer?: PromptOptimizerStatus;
  pricingFx?: PricingFx | null;
  onAnimateImage: (imageUrl: string, prompt: string) => void;
  onSelectDetails: (job: Job) => void;
  onSwitchToVideo: () => void;
  onOpenSettings?: () => void;
};

const UPCOMING_IMAGE_MODELS = [
  { provider: "Google", name: "Nano Banana 3 / 2.1 / Pro", spec: "Nutzt bestehenden Gemini- oder Vertex-Key" },
  { provider: "BytePlus", name: "Seedream 5.5 / 5.0 Pro", spec: "Nutzt bestehenden ARK_API_KEY" },
  { provider: "Meta", name: "Muse Image 2.0", spec: "Bis 10 Referenzen · nutzt META_API_KEY" },
  { provider: "Kling", name: "Kling Image 3.0 & Omni", spec: "Bis 4K · nutzt KLING_API_KEY" },
  { provider: "OpenAI", name: "GPT Image 2.6 Sunburst & Flare", spec: "Transparenz, SVG & präzise Edits" },
];

export function ImageStudio({
  models,
  promptOptimizer,
  pricingFx,
  onAnimateImage,
  onSelectDetails,
  onSwitchToVideo,
  onOpenSettings,
}: ImageStudioProps) {
  const [modelId, setModelId] = useState("");
  const [selectedRoute, setSelectedRoute] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [ratio, setRatio] = useState("1:1");
  const [resolution, setResolution] = useState("2K");
  const [format, setFormat] = useState("png");
  const [quality, setQuality] = useState("");
  const [background, setBackground] = useState("");
  const [batchSize, setBatchSize] = useState(1);
  const [references, setReferences] = useState<Reference[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [viewMode, setViewMode] = useState<"masonry" | "square">("masonry");
  const [filterStatus, setFilterStatus] = useState<"all" | "completed" | "active">("all");
  const [uploading, setUploading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [optimizing, setOptimizing] = useState(false);
  const [optLang, setOptLang] = useState<"keep" | "en">("keep");
  const [previousPrompt, setPreviousPrompt] = useState<string | null>(null);
  const [optSummary, setOptSummary] = useState<{ text: string; llm: string } | null>(null);
  const [error, setError] = useState("");
  const [attachingUrl, setAttachingUrl] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const promptInput = useRef<HTMLTextAreaElement>(null);

  const selectedModel = models.find(item => item.id === modelId);
  const availableRoutes = selectedModel?.routing?.available_routes ?? [];
  const routeChoices = availableRoutes.length > 1 ? ["auto", ...availableRoutes] : availableRoutes;
  const defaultRouteChoice =
    availableRoutes.length > 1
      ? "auto"
      : selectedModel?.routing?.default_route ?? null;
  const activeRoute =
    selectedRoute && routeChoices.includes(selectedRoute)
      ? selectedRoute
      : defaultRouteChoice;
  const caps = effectiveCapabilities(selectedModel, activeRoute);
  const hasModels = models.length > 0;

  const task = references.length > 0 && caps?.tasks?.image_to_image
    ? "image_to_image"
    : references.length > 0 && caps?.tasks?.reference_to_image
      ? "reference_to_image"
      : "text_to_image";

  const ratioOptions = parameterValues(caps, task, "aspect_ratio").map(String);
  const resolutionOptions = parameterValues(caps, task, "resolution").map(String);
  const formatOptions = parameterValues(caps, task, "output_format").map(String);
  const qualityOptions = parameterValues(caps, task, "quality").map(String);
  const backgroundOptions = parameterValues(caps, task, "background").map(String);
  const maxOutputs = caps?.outputs?.max ?? 4;

  const costEstimate = useMemo(
    () =>
      estimateImageCost({
        pricing: selectedModel?.pricing,
        resolution,
        quality,
        batchSize,
        referenceImageCount: references.length,
      }),
    [selectedModel?.pricing, resolution, quality, batchSize, references.length],
  );

  const selectModel = useCallback((id: string) => {
    setModelId(id);
    const next = models.find(item => item.id === id);
    const nextAvail = next?.routing?.available_routes ?? [];
    const nextRoute = nextAvail.length > 1 ? "auto" : next?.routing?.default_route ?? null;
    setSelectedRoute(nextRoute);
    if (!next) return;
    const nextCaps = effectiveCapabilities(next, nextRoute);
    setRatio(String(parameterDefault(nextCaps, "text_to_image", "aspect_ratio") ?? "1:1"));
    setResolution(String(parameterDefault(nextCaps, "text_to_image", "resolution") ?? "2K"));
    setFormat(String(parameterValues(nextCaps, "text_to_image", "output_format")[0] ?? "png"));
    setQuality(String(parameterDefault(nextCaps, "text_to_image", "quality") ?? ""));
    setBackground(String(parameterDefault(nextCaps, "text_to_image", "background") ?? ""));
    setBatchSize(1);
  }, [models]);

  async function optimizeImagePrompt() {
    if (!promptOptimizer?.available) {
      onOpenSettings?.();
      return;
    }
    if (!prompt.trim() || optimizing) return;
    setOptimizing(true);
    setError("");
    const before = prompt;
    try {
      const res = await api<{
        optimized_prompt: string;
        summary: string;
        llm_model: string;
      }>("/api/prompts/optimize", {
        method: "POST",
        body: JSON.stringify({
          prompt: prompt.trim(),
          model: modelId,
          modality: "image",
          task,
          aspect_ratio: ratio,
          resolution,
          references: references.map(() => "image"),
          target_language: optLang,
        }),
      });
      setPreviousPrompt(before);
      setPrompt(res.optimized_prompt);
      setOptSummary({
        text: res.summary || "Prompt auf das gewählte Bildmodell abgestimmt.",
        llm: res.llm_model,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Prompt-Optimierung fehlgeschlagen");
    } finally {
      setOptimizing(false);
    }
  }

  useEffect(() => {
    if (modelId || !models.length) return;
    const first = groupModels(models)[0]?.models[0];
    if (first) selectModel(first.id);
  }, [modelId, models, selectModel]);

  const loadJobs = useCallback(async () => {
    const response = await api<{ data: Job[] }>("/api/images");
    setJobs(response.data);
  }, []);

  useEffect(() => {
    loadJobs().catch(() => undefined);
    const timer = window.setInterval(() => loadJobs().catch(() => undefined), 6000);
    return () => window.clearInterval(timer);
  }, [loadJobs]);

  const visibleJobs = useMemo(() => {
    if (filterStatus === "all") return jobs;
    if (filterStatus === "completed") return jobs.filter(job => job.provider.status === "completed");
    return jobs.filter(job => job.provider.status === "queued" || job.provider.status === "in_progress");
  }, [filterStatus, jobs]);

  async function uploadFiles(files: FileList | File[]) {
    if (!files.length) return;
    setUploading(true);
    setError("");
    const form = new FormData();
    Array.from(files).forEach(file => form.append("files", file));
    try {
      const response = await api<{ data: Reference[] }>("/api/references", { method: "POST", body: form });
      setReferences(current => [...current, ...response.data.filter(item => item.kind === "image")]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bild-Upload fehlgeschlagen");
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function removeReference(ref: Reference) {
    setReferences(current => current.filter(item => item.id !== ref.id));
    await api(`/api/references/${encodeURIComponent(ref.id)}`, { method: "DELETE" }).catch(() => undefined);
  }

  async function useAsReference(imageUrl: string, indexLabel: number) {
    if (uploading || attachingUrl) return;
    setAttachingUrl(imageUrl);
    setError("");
    try {
      const file = await fileFromImageUrl(imageUrl, `bild-ref-${indexLabel}`);
      await uploadFiles([file]);
      promptInput.current?.focus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bild konnte nicht als Referenz übernommen werden");
    } finally {
      setAttachingUrl(null);
    }
  }

  function requestGenerate() {
    if (!hasModels || !modelId) return;
    if (!prompt.trim()) {
      setError("Bitte beschreibe das gewünschte Bild.");
      return;
    }
    setError("");
    setConfirming(true);
  }

  async function generate() {
    setConfirming(false);
    setCreating(true);
    setError("");
    try {
      const payload = {
        model: modelId,
        ...(activeRoute ? { route: activeRoute } : {}),
        ui_mode: task,
        ui_modality: "image",
        task,
        prompt: prompt.trim(),
        aspect_ratio: ratio,
        resolution,
        output_format: format,
        ...(quality ? { quality } : {}),
        ...(background ? { background } : {}),
        ...(batchSize > 1 ? { n: batchSize } : {}),
        ...(references.length
          ? {
            references: references.map(item => ({ type: "image", url: item.url, role: "reference" })),
            ui_references: references.map(item => ({ filename: item.filename, kind: "image" })),
          }
          : {}),
      };
      const job = await api<Job>("/api/images", { method: "POST", body: JSON.stringify(payload) });
      setJobs(current => [job, ...current.filter(item => item.id !== job.id)]);
      setPrompt("");
      setPreviousPrompt(null);
      setOptSummary(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bildgenerierung fehlgeschlagen");
    } finally {
      setCreating(false);
    }
  }

  async function deleteJob(job: Job) {
    try {
      await api(`/api/images/${encodeURIComponent(job.id)}`, { method: "DELETE" });
      setJobs(current => current.filter(item => item.id !== job.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bild konnte nicht gelöscht werden");
    }
  }

  return (
    <div className="hf-image-workspace">
      <div className="hf-canvas-toolbar">
        <div className="hf-toolbar-left">
          <span className="hf-toolbar-tab active">
            <Icon name="image" />
            Bild-Studio
            <em className="hf-count-chip">{jobs.length}</em>
          </span>
          {!hasModels && <span className="hf-badge status-preview">ARCHITEKTUR BEREIT</span>}
        </div>
        <div className="hf-toolbar-right">
          <div className="hf-segmented compact" role="tablist" aria-label="Status filtern">
            <button type="button" className={filterStatus === "all" ? "active" : ""} onClick={() => setFilterStatus("all")}>
              Alle
            </button>
            <button type="button" className={filterStatus === "completed" ? "active" : ""} onClick={() => setFilterStatus("completed")}>
              Fertig
            </button>
            <button type="button" className={filterStatus === "active" ? "active" : ""} onClick={() => setFilterStatus("active")}>
              Aktiv
            </button>
          </div>
          <div className="hf-segmented compact" role="tablist" aria-label="Ansicht">
            <button type="button" className={viewMode === "masonry" ? "active" : ""} onClick={() => setViewMode("masonry")} title="Masonry">
              <Icon name="grid" />
            </button>
            <button type="button" className={viewMode === "square" ? "active" : ""} onClick={() => setViewMode("square")} title="Quadrat">
              <Icon name="ratio" />
            </button>
          </div>
        </div>
      </div>

      <div className="hf-image-canvas">
        {visibleJobs.length > 0 ? (
          <div className={`hf-image-grid mode-${viewMode}`}>
            {visibleJobs.flatMap(job => {
              const done = job.provider.status === "completed";
              const outputs = done && job.provider.outputs?.length
                ? job.provider.outputs
                : [{ index: 0 }];
              return outputs.map(out => {
                const contentUrl = `/api/images/${encodeURIComponent(job.id)}/content?output=${out.index}`;
                const source = jobSourceRoute(job);
                const imgModelLabel =
                  models.find(item => item.id === (job.request?.model || job.model))?.label
                  || job.request?.model
                  || job.model;
                return (
                  <article className="hf-image-tile" key={`${job.id}-${out.index}`}>
                    {done ? (
                      <img src={contentUrl} alt={job.prompt || "Generiertes Bild"} loading="lazy" />
                    ) : (
                      <div className="hf-image-tile-pending">
                        <StatusPill status={job.provider.status} />
                        <p>{job.prompt || "Bild wird erstellt …"}</p>
                      </div>
                    )}
                    <span
                      className={`hf-image-source-chip route-${source.route}`}
                      title={
                        source.fallbackFrom
                          ? `Automatischer Proxy-Fallback (${source.fallbackFrom} → ${source.label})`
                          : `${imgModelLabel} / ${source.label}`
                      }
                    >
                      {imgModelLabel} / {source.label}
                    </span>
                    <div className="hf-tile-overlay-top">
                      {done && (
                        <a className="hf-tile-icon" href={contentUrl} download title="Bild laden">
                          <Icon name="download" />
                        </a>
                      )}
                      <button type="button" className="hf-tile-icon" onClick={() => onSelectDetails(job)} title="Details">
                        <Icon name="info" />
                      </button>
                      <button type="button" className="hf-tile-icon danger" onClick={() => void deleteJob(job)} title="Löschen">
                        <Icon name="trash" />
                      </button>
                    </div>
                    {done && (
                      <div className="hf-tile-overlay-bottom">
                        <button
                          type="button"
                          className="hf-animate-pill"
                          disabled={uploading || Boolean(attachingUrl)}
                          onClick={() => void useAsReference(contentUrl, references.length + 1)}
                          title="Dieses Bild als Referenz für die nächste Bildgenerierung nutzen"
                        >
                          <Icon name="plus" />
                          {attachingUrl === contentUrl ? "Lädt …" : "Als Referenz"}
                        </button>
                        <button
                          type="button"
                          className="hf-animate-pill"
                          onClick={() => onAnimateImage(contentUrl, job.prompt)}
                          title="Dieses Bild als Startbild im Video-Studio animieren"
                        >
                          <Icon name="wand" />
                          Animieren
                        </button>
                      </div>
                    )}
                  </article>
                );
              });
            })}
          </div>
        ) : (
          <div className="hf-image-empty">
            <div className="hf-empty-card">
              <div className="hf-empty-icon">
                <Icon name="image" />
              </div>
              <h2>{hasModels ? "Noch keine Bilder generiert" : "Bild-Studio ist vorbereitet"}</h2>
              <p>
                {hasModels
                  ? "Beschreibe unten im Prompt-Dock dein Motiv – fertige Bilder kannst du mit einem Klick direkt als Startbild ins Video-Studio übernehmen."
                  : "Die komplette Oberfläche, Job-Verwaltung (/api/images), Capability-Erkennung und der 1-Klick-Übergang „Bild → Video“ stehen bereit. Sobald Bildmodelle im Proxy aktiviert werden, erscheinen sie hier automatisch."}
              </p>
              {!hasModels && (
                <div className="hf-upcoming-grid">
                  {UPCOMING_IMAGE_MODELS.map(item => (
                    <div className="hf-upcoming-card" key={item.name}>
                      <span>{item.provider}</span>
                      <strong>{item.name}</strong>
                      <small>{item.spec}</small>
                    </div>
                  ))}
                </div>
              )}
              {!hasModels && (
                <div className="hf-provider-form-actions" style={{ justifyContent: "center" }}>
                  {onOpenSettings && (
                    <button type="button" className="hf-btn lime" onClick={onOpenSettings}>
                      <Icon name="key" />
                      Provider-Keys hinterlegen
                    </button>
                  )}
                  <button type="button" className="hf-btn ghost" onClick={onSwitchToVideo}>
                    <Icon name="video" />
                    Zurück zum Video-Studio
                  </button>
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Higgsfield-style centered floating prompt dock */}
      <div className="hf-floating-dock-anchor">
        <div className={`hf-floating-dock ${!hasModels ? "standby" : ""}`}>
          {error && <div className="hf-dock-error">{error}</div>}
          {optSummary && (
            <div className="hf-optimize-banner dock">
              <span>
                <strong>{optSummary.llm}:</strong> {optSummary.text}
              </span>
              {previousPrompt !== null && (
                <button
                  type="button"
                  className="hf-text-btn"
                  onClick={() => {
                    setPrompt(previousPrompt);
                    setPreviousPrompt(null);
                    setOptSummary(null);
                  }}
                >
                  Rückgängig
                </button>
              )}
            </div>
          )}
          {references.length > 0 && (
            <div className="hf-dock-refs">
              {references.map((ref, idx) => (
                <div className="hf-dock-ref-chip" key={ref.id}>
                  <img src={referencePreviewUrl(ref)} alt={ref.filename || `Referenz ${idx + 1}`} />
                  <span className="hf-dock-ref-idx">#{idx + 1}</span>
                  <span>{ref.filename || `Bild ${idx + 1}`}</span>
                  <button type="button" onClick={() => void removeReference(ref)} aria-label="Entfernen">
                    <Icon name="close" />
                  </button>
                </div>
              ))}
            </div>
          )}
          <div className="hf-dock-composer">
            <textarea
              ref={promptInput}
              className="hf-dock-textarea"
              rows={2}
              value={prompt}
              disabled={!hasModels}
              onChange={event => setPrompt(event.target.value)}
              placeholder={
                hasModels
                  ? "Beschreibe das Bild, das du dir vorstellst …"
                  : "Sobald ein Bildmodell (z. B. Muse Image 2 / Kling Image 4.0) im Proxy aktiv ist, kannst du hier direkt generieren …"
              }
            />
            <div className="hf-dock-toolbar">
              <div className="hf-dock-params">
                <input
                  ref={fileInput}
                  hidden
                  multiple
                  type="file"
                  accept="image/png,image/jpeg,image/gif,image/webp"
                  onChange={event => event.target.files && void uploadFiles(event.target.files)}
                />
                <button
                  type="button"
                  className="hf-dock-icon-pill"
                  disabled={!hasModels || uploading}
                  onClick={() => fileInput.current?.click()}
                  title="Referenzbilder hinzufügen"
                >
                  <Icon name="plus" />
                </button>
                <ModelPicker
                  models={models}
                  selectedId={modelId}
                  onSelect={selectModel}
                  variant="pill"
                  disabled={!hasModels}
                  fx={pricingFx}
                />
                {routeChoices.length > 1 && (
                  <label className="hf-dock-pill select-pill" title="API-Route wählen">
                    <select
                      value={activeRoute || "auto"}
                      disabled={!hasModels}
                      onChange={event => setSelectedRoute(event.target.value)}
                      aria-label="API-Route"
                    >
                      {routeChoices.map(rt => (
                        <option key={rt} value={rt}>Route: {routeLabel(rt)}</option>
                      ))}
                    </select>
                  </label>
                )}
                <label className="hf-dock-pill select-pill" title="Seitenverhältnis">
                  <Icon name="ratio" />
                  <select
                    value={ratio}
                    disabled={!hasModels}
                    onChange={event => setRatio(event.target.value)}
                    aria-label="Seitenverhältnis"
                  >
                    {(ratioOptions.length ? ratioOptions : ["1:1", "3:4", "4:3", "16:9", "9:16"]).map(val => (
                      <option key={val} value={val}>{val}</option>
                    ))}
                  </select>
                </label>
                <label className="hf-dock-pill select-pill" title="Auflösung">
                  <Icon name="diamond" />
                  <select
                    value={resolution}
                    disabled={!hasModels}
                    onChange={event => setResolution(event.target.value)}
                    aria-label="Auflösung"
                  >
                    {(resolutionOptions.length ? resolutionOptions : ["1K", "2K", "4K"]).map(val => (
                      <option key={val} value={val}>{val}</option>
                    ))}
                  </select>
                </label>
                <label className="hf-dock-pill select-pill" title="Dateiformat">
                  <select
                    value={format}
                    disabled={!hasModels}
                    onChange={event => setFormat(event.target.value)}
                    aria-label="Format"
                  >
                    {(formatOptions.length ? formatOptions : ["png", "jpg", "webp"]).map(val => (
                      <option key={val} value={val}>{val.toUpperCase()}</option>
                    ))}
                  </select>
                </label>
                {qualityOptions.length > 0 && (
                  <label className="hf-dock-pill select-pill" title="Qualität">
                    <select
                      value={quality}
                      disabled={!hasModels}
                      onChange={event => setQuality(event.target.value)}
                      aria-label="Qualität"
                    >
                      {qualityOptions.map(val => (
                        <option key={val} value={val}>Qualität: {val}</option>
                      ))}
                    </select>
                  </label>
                )}
                {backgroundOptions.length > 0 && (
                  <label className="hf-dock-pill select-pill" title="Hintergrund">
                    <select
                      value={background}
                      disabled={!hasModels}
                      onChange={event => setBackground(event.target.value)}
                      aria-label="Hintergrund"
                    >
                      {backgroundOptions.map(val => (
                        <option key={val} value={val}>BG: {val}</option>
                      ))}
                    </select>
                  </label>
                )}
                <div className="hf-dock-pill stepper-pill" title="Anzahl Bilder">
                  <button
                    type="button"
                    disabled={!hasModels || batchSize <= 1}
                    onClick={() => setBatchSize(v => Math.max(1, v - 1))}
                  >
                    −
                  </button>
                  <span>{batchSize}/{maxOutputs}</span>
                  <button
                    type="button"
                    disabled={!hasModels || batchSize >= maxOutputs}
                    onClick={() => setBatchSize(v => Math.min(maxOutputs, v + 1))}
                  >
                    +
                  </button>
                </div>
              </div>

              <div className="hf-dock-actions">
                <div className="hf-dock-opt-group">
                  <button
                    type="button"
                    className={`hf-dock-pill optimize-pill ${!promptOptimizer?.available ? "locked" : ""}`}
                    disabled={!hasModels || optimizing || (Boolean(promptOptimizer?.available) && !prompt.trim())}
                    onClick={() => void optimizeImagePrompt()}
                    title={
                      promptOptimizer?.available
                        ? `Prompt auf ${selectedModel?.label || "das Bildmodell"} optimieren (${promptOptimizer.model})`
                        : "OpenAI- oder Gemini-Key unter Keys & Konto hinterlegen"
                    }
                  >
                    <Icon name={promptOptimizer?.available ? "wand" : "lock"} />
                    <span>{optimizing ? "Optimiere …" : "Optimieren"}</span>
                  </button>
                  <div className="hf-lang-toggle compact" role="group" aria-label="Zielsprache">
                    <button
                      type="button"
                      className={optLang === "keep" ? "active" : ""}
                      onClick={() => setOptLang("keep")}
                      title="Eingabesprache beibehalten"
                    >
                      Orig
                    </button>
                    <button
                      type="button"
                      className={optLang === "en" ? "active" : ""}
                      onClick={() => setOptLang("en")}
                      title="Auf Englisch optimieren"
                    >
                      EN
                    </button>
                  </div>
                </div>

                {costEstimate && (
                  <span
                    className="hf-cost-pill dock"
                    title={`${formatCostSummary(costEstimate, pricingFx)} · ${costEstimate.breakdown.map(b => `${b.label}: ${b.detail}`).join(" + ")}`}
                  >
                    {formatCostCompact(costEstimate, pricingFx)}
                  </span>
                )}

                <button
                  type="button"
                  className="hf-dock-generate"
                  disabled={!hasModels || creating || uploading}
                  onClick={requestGenerate}
                  title={hasModels ? `Mit ${providerLabel(caps)} generieren` : "Bereit"}
                >
                  <Icon name="spark" />
                  <strong>{creating ? "Läuft …" : "Generieren"}</strong>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>

      {confirming && (
        <ConfirmModal
          title="Bildgenerierung starten?"
          capabilities={caps}
          specs={[
            selectedModel?.label || modelId,
            ratio,
            resolution,
            format.toUpperCase(),
            quality ? `Qualität: ${quality}` : "",
            background && background !== "auto" ? `BG: ${background}` : "",
            `${batchSize} ${batchSize === 1 ? "Bild" : "Bilder"}`,
            references.length ? `${references.length} Ref-Bilder` : "",
          ]}
          estimate={costEstimate}
          fx={pricingFx}
          onCancel={() => setConfirming(false)}
          onConfirm={() => void generate()}
        />
      )}
    </div>
  );
}
