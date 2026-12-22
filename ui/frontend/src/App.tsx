import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, fileFromImageUrl, referencePreviewUrl } from "./api";
import { AssetLibrary } from "./AssetLibrary";
import type { AssetRef } from "./AssetLibrary";
import { loginBackground } from "./assets";
import { AssetsWorkspace } from "./AssetsWorkspace";
import {
  allowedReferenceKinds,
  availableModes,
  canUpgradeDraft,
  effectiveCapabilities,
  extendsVideos,
  feature,
  filterModelsByModality,
  groupModels,
  hasParameter,
  jobSourceRoute,
  lockedValue,
  MODE_TASKS,
  modeUnavailable,
  nativeField,
  parameterDefault,
  parameterRange,
  parameterValues,
  promptRequired,
  providerLabel,
  providerOf,
  referenceAcceptAttr,
  referenceAllowsMultiple,
  referenceDropzoneHint,
  referenceDropzoneLabel,
  referenceLimit,
  referenceSectionTitle,
  resultVariants,
  rolesFor,
  routeLabel,
} from "./capabilities";
import { Icon, ProviderMark } from "./icons";
import { ImageStudio } from "./ImageStudio";
import {
  ConfirmModal,
  formatMoment,
  JobDetailsModal,
  LitellmModal,
  StatusPill,
} from "./Modals";
import { ModelPicker } from "./ModelPicker";
import {
  estimateVideoCost,
  formatCostCompact,
  formatCostSummary,
  readVideoFileDuration,
} from "./pricing";
import { usePwaInstall } from "./pwa";
import { SettingsWorkspace } from "./SettingsWorkspace";
import { EMPTY_EXTRAS, TASK_MODES, TaskFields, taskError, taskPayload } from "./TaskFields";
import type { TaskExtras } from "./TaskFields";
import type {
  Job,
  MediaKind,
  ModelCapabilities,
  Reference,
  SessionUser,
  StudioConfig,
  WorkspaceTab,
} from "./types";

const APP_VERSION = import.meta.env.VITE_APP_VERSION || "dev";

const MODES = [
  { id: "text", label: "Text", hint: "Nur aus Beschreibung", tooltip: "Erzeugt ein Video ausschließlich aus deinem Prompt." },
  { id: "first_frame", label: "Startbild", hint: "Ein Bild als Anfang", tooltip: "Verwendet genau ein Bild als erstes Frame." },
  { id: "first_last", label: "Start + Ende", hint: "Zwei Schlüsselbilder", tooltip: "Erzeugt den Übergang zwischen Start- und Endbild." },
  { id: "multimodal", label: "Referenzen", hint: "Bilder, Video & Audio", tooltip: "Kombiniert mehrere Referenzen über Prompt-Tags." },
  { id: "edit", label: "Bearbeiten", hint: "Video umgestalten", tooltip: "Bearbeitet ein Referenzvideo anhand deines Prompts." },
  { id: "extend", label: "Verlängern", hint: "Szene fortführen", tooltip: "Setzt ein vorhandenes Video nahtlos fort." },
  { id: "stitch", label: "Verbinden", hint: "Clips zusammenführen", tooltip: "Verbindet mehrere Videos zu einer Sequenz." },
  ...TASK_MODES,
] as const;

const MODE_LABELS: Record<string, string> = Object.fromEntries([
  ...MODES.map(item => [item.id, item.label]),
  ["draft_to_video", "Draft → 1080p"],
  ["text_to_image", "Text zu Bild"],
  ["image_to_image", "Bild bearbeiten"],
  ["reference_to_image", "Bild-Referenzen"],
]);

const ROLE_NAMES: Record<string, string> = {
  first_frame: "Startbild",
  last_frame: "Endbild",
  reference: "Referenz",
  base_video: "Ausgangsvideo",
  motion: "Bewegung",
  subject: "Figur",
  speech: "Sprache",
  avatar: "Avatar",
  product: "Produkt",
  model: "Model",
  bgm: "Musik",
};

const VARIANT_LABELS: Record<string, string> = {
  video: "Video",
  audio: "MP3",
  watermarked: "Wasserzeichen",
};

const kindLabel: Record<MediaKind, string> = {
  image: "Bild",
  video: "Video",
  audio: "Audio",
};

const SOCIAL_LINKS = [
  { label: "Website", href: "https://marcmeese.de", short: "WWW" },
  { label: "TikTok", href: "https://link.marcmeese.de/tiktok", short: "TT" },
  { label: "Instagram", href: "https://link.marcmeese.de/instagram", short: "IG" },
  { label: "YouTube", href: "https://link.marcmeese.de/youtube", short: "YT" },
  { label: "Facebook", href: "https://link.marcmeese.de/facebook", short: "FB" },
  { label: "LinkedIn", href: "https://link.marcmeese.de/linkedin", short: "IN" },
] as const;

function statusTitle(status: string, providerStatus?: string) {
  if (providerStatus === "asset_processing") return "Referenz wird verifiziert";
  if (status === "queued") return "In der Warteschlange";
  if (status === "failed") return "Generierung fehlgeschlagen";
  return "Video wird gerendert";
}

function promptHintFor(provider: string): string {
  if (provider === "meta") {
    return "Referenzen case-sensitiv per @Image1, @Video1, @Audio1 benennen. Dialog in Anführungszeichen setzen.";
  }
  if (provider === "alibaba") {
    return "Referenzen positionsbasiert per Image 1, Video 1, Audio 1 adressieren. Natives Audio ist standardmäßig aktiv.";
  }
  if (provider === "kling") {
    return "Bei Kling 4.5 Preview sparst du mit 480p (Draft) Kosten und kannst den besten Entwurf auf 1080p finalisieren.";
  }
  return "Beschreibe Motiv, Handlung, Kamera, Licht und Ton konkret. Dialog in Anführungszeichen synchronisiert Lippenbewegungen.";
}

function Login({ onSuccess }: { onSuccess: () => Promise<boolean> }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/login", { method: "POST", body: JSON.stringify({ username, password }) });
      const authenticated = await onSuccess();
      if (!authenticated) {
        setError(
          "Der Login wurde akzeptiert, aber das Session-Cookie fehlt. Bei HTTP muss UI_COOKIE_SECURE=false gesetzt sein; unter HTTPS muss true bleiben.",
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Anmeldung fehlgeschlagen");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="hf-login-shell">
      <img className="hf-login-bg" src={loginBackground} alt="" />
      <div className="hf-login-scrim" />
      <form className="hf-login-card" onSubmit={submit}>
        <div className="hf-login-brand">
          <div className="hf-login-logo">
            <img src="/icons/icon-192.png?v=2" alt="AI Studio" />
          </div>
          <h1>AI Studio</h1>
          <p>Melde dich an, um Video- und Bildgenerierungen zu starten.</p>
        </div>
        <div className="hf-login-field">
          <label htmlFor="username">Benutzername</label>
          <input
            id="username"
            autoFocus
            autoComplete="username"
            required
            value={username}
            onChange={event => setUsername(event.target.value)}
            placeholder="Benutzername"
          />
        </div>
        <div className="hf-login-field">
          <label htmlFor="password">Passwort</label>
          <input
            id="password"
            autoComplete="current-password"
            required
            type="password"
            value={password}
            onChange={event => setPassword(event.target.value)}
            placeholder="••••••••••••"
          />
        </div>
        {error && <div className="hf-error-banner">{error}</div>}
        <button className="hf-btn lime full lg" disabled={busy}>
          <Icon name="lock" />
          {busy ? "Anmeldung …" : "Anmelden"}
        </button>
      </form>
    </main>
  );
}

function App() {
  const [session, setSession] = useState<{
    authenticated: boolean;
    required: boolean;
    user?: SessionUser | null;
  } | null>(null);
  const [config, setConfig] = useState<StudioConfig | null>(null);
  const [initializationError, setInitializationError] = useState("");

  const refreshConfig = useCallback(async (): Promise<void> => {
    setConfig(await api<StudioConfig>("/api/config"));
  }, []);

  const initialize = useCallback(async (): Promise<boolean> => {
    setInitializationError("");
    try {
      const current = await api<{
        authenticated: boolean;
        required: boolean;
        user?: SessionUser | null;
      }>("/api/session");
      setSession(current);
      if (current.authenticated) {
        setConfig(await api<StudioConfig>("/api/config"));
      } else {
        setConfig(null);
      }
      return current.authenticated;
    } catch (error) {
      setInitializationError(error instanceof Error ? error.message : "Initialisierung fehlgeschlagen");
      return false;
    }
  }, []);

  useEffect(() => {
    void initialize();
  }, [initialize]);

  useEffect(() => {
    if (!session?.authenticated || config || !initializationError) return;
    const timer = window.setInterval(() => {
      void initialize();
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [config, initializationError, initialize, session?.authenticated]);

  if (initializationError && (!session || session.authenticated)) {
    return (
      <main className="hf-boot">
        <div className="hf-boot-card">
          <h1>AI Studio ist nicht bereit</h1>
          <p>{initializationError}</p>
          <button type="button" className="hf-btn lime" onClick={() => void initialize()}>
            Status neu laden
          </button>
        </div>
      </main>
    );
  }
  if (!session) return <div className="hf-boot"><div className="hf-spinner" /></div>;
  if (!session.authenticated) return <Login onSuccess={initialize} />;
  if (!config) return <div className="hf-boot"><div className="hf-spinner" /></div>;
  return (
    <Studio
      config={config}
      user={session.user || null}
      onConfigChanged={refreshConfig}
      onLogout={() => setSession({ authenticated: false, required: true, user: null })}
    />
  );
}

function initialWorkspaceFromUrl(): WorkspaceTab {
  if (typeof window === "undefined") return "video";
  const param = new URLSearchParams(window.location.search).get("workspace");
  if (param === "image" || param === "assets" || param === "video" || param === "settings") {
    return param;
  }
  return "video";
}

function Studio({
  config,
  user,
  onConfigChanged,
  onLogout,
}: {
  config: StudioConfig;
  user: SessionUser | null;
  onConfigChanged: () => Promise<void>;
  onLogout: () => void;
}) {
  const pwa = usePwaInstall();
  const [workspace, setWorkspace] = useState<WorkspaceTab>(initialWorkspaceFromUrl);
  const [mobileVideoPane, setMobileVideoPane] = useState<"create" | "feed">("create");
  const [feedView, setFeedView] = useState<"feed" | "grid">("feed");
  const [statusFilter, setStatusFilter] = useState<"all" | "completed" | "active" | "failed">("all");
  const [searchQuery, setSearchQuery] = useState("");

  const [mode, setMode] = useState("text");
  const [model, setModel] = useState("");
  const [selectedRoute, setSelectedRoute] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [references, setReferences] = useState<Reference[]>([]);
  const [duration, setDuration] = useState(5);
  const [resolution, setResolution] = useState("720p");
  const [ratio, setRatio] = useState("adaptive");
  const [outputFormat, setOutputFormat] = useState("mp4");
  const [generateAudio, setGenerateAudio] = useState(true);
  const [watermark, setWatermark] = useState(false);
  const [returnLastFrame, setReturnLastFrame] = useState(true);
  const [priority, setPriority] = useState(0);
  const [promptMode, setPromptMode] = useState<"director" | "precision">("director");
  const [draftTaskId, setDraftTaskId] = useState<string | null>(null);

  const [jobs, setJobs] = useState<Job[]>([]);
  const [detailsJob, setDetailsJob] = useState<Job | null>(null);
  const [continuationTaskId, setContinuationTaskId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [optimizing, setOptimizing] = useState(false);
  const [optLang, setOptLang] = useState<"keep" | "en">("keep");
  const [previousPrompt, setPreviousPrompt] = useState<string | null>(null);
  const [optSummary, setOptSummary] = useState<{ text: string; llm: string } | null>(null);
  const [litellmExport, setLitellmExport] = useState<string | null>(null);
  const [extras, setExtras] = useState<TaskExtras>(EMPTY_EXTRAS);
  const [assetRefs, setAssetRefs] = useState<AssetRef[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);

  const videoModels = useMemo(() => filterModelsByModality(config.models, "video"), [config.models]);
  const imageModels = useMemo(() => filterModelsByModality(config.models, "image"), [config.models]);

  const selectedModel = videoModels.find(option => option.id === model);
  const availableRoutes = selectedModel?.routing?.available_routes ?? [];
  const defaultRouteChoice =
    availableRoutes.length > 1
      ? "auto"
      : selectedModel?.routing?.default_route ?? null;
  const routeChoices = availableRoutes.length > 1 ? ["auto", ...availableRoutes] : availableRoutes;
  const activeRoute =
    selectedRoute && routeChoices.includes(selectedRoute)
      ? selectedRoute
      : defaultRouteChoice;
  const capabilities = effectiveCapabilities(selectedModel, activeRoute);
  const task = MODE_TASKS[mode] ?? mode;
  const provider = providerOf(capabilities);
  const taskTypes = capabilities?.task_types || [];
  const ratioLock = lockedValue(capabilities, task, "aspect_ratio");
  const durationLock = lockedValue(capabilities, task, "seconds");
  const ratioLocked = Boolean(ratioLock);
  const durationLocked = Boolean(durationLock);
  const effectiveRatio = ratioLock ? String(ratioLock.value) : ratio;
  const effectiveDuration = durationLock ? Number(durationLock.value) : duration;
  const durationOptions = parameterValues(capabilities, task, "seconds").map(Number);
  const durationRange = parameterRange(capabilities, task, "seconds");
  const visibleModes = availableModes(capabilities, MODES);
  const resolutionOptions = parameterValues(capabilities, task, "resolution").map(String);
  const ratioOptions = parameterValues(capabilities, task, "aspect_ratio").map(String);
  const outputFormats = parameterValues(capabilities, task, "output_format").map(String);
  const supportsAnyRefMode = visibleModes.some(item => item.id !== "text");
  const refKinds = allowedReferenceKinds(capabilities, task);
  const refAccept = referenceAcceptAttr(capabilities, task, refKinds);
  const refSectionTitle = referenceSectionTitle(capabilities, mode, task);
  const refDropzoneTitle = referenceDropzoneLabel(capabilities, mode, task);
  const refDropzoneHint = referenceDropzoneHint(capabilities, mode, task);
  const refMultiple = referenceAllowsMultiple(capabilities, task);
  const isDraftUpgrade = Boolean(draftTaskId);

  const allKinds = useMemo(
    () => [
      ...references.map(item => item.kind),
      ...(continuationTaskId ? [(mode === "extend" ? "video" : "image") as MediaKind] : []),
    ],
    [references, continuationTaskId, mode],
  );

  const loadJobs = useCallback(async () => {
    const response = await api<{ data: Job[] }>("/api/videos");
    setJobs(response.data);
  }, []);

  useEffect(() => {
    loadJobs().catch(() => undefined);
    const timer = window.setInterval(() => loadJobs().catch(() => undefined), 5000);
    return () => window.clearInterval(timer);
  }, [loadJobs]);

  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (litellmExport !== null) setLitellmExport(null);
      else if (detailsJob) setDetailsJob(null);
      else if (confirming) setConfirming(false);
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [confirming, detailsJob, litellmExport]);

  const filteredJobs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return jobs.filter(job => {
      if (statusFilter === "completed" && job.provider.status !== "completed") return false;
      if (statusFilter === "failed" && job.provider.status !== "failed") return false;
      if (statusFilter === "active" && !["queued", "in_progress"].includes(job.provider.status)) return false;
      if (!q) return true;
      return (
        (job.prompt || "").toLowerCase().includes(q)
        || (job.model || "").toLowerCase().includes(q)
        || (job.id || "").toLowerCase().includes(q)
      );
    });
  }, [jobs, searchQuery, statusFilter]);

  function selectModel(modelId: string) {
    setModel(modelId);
    setDraftTaskId(null);
    const next = videoModels.find(option => option.id === modelId);
    const nextAvail = next?.routing?.available_routes ?? [];
    const nextRoute = nextAvail.length > 1 ? "auto" : next?.routing?.default_route ?? null;
    setSelectedRoute(nextRoute);
    if (!next) return;
    const nextCaps = effectiveCapabilities(next, nextRoute);
    const nextMode = modeUnavailable(nextCaps, mode)
      ? availableModes(nextCaps, MODES).find(item => !modeUnavailable(nextCaps, item.id))?.id ?? "text"
      : mode;
    const nextTask = MODE_TASKS[nextMode] ?? nextMode;
    setDuration(Number(parameterDefault(nextCaps, nextTask, "seconds") ?? 5));
    setResolution(String(parameterDefault(nextCaps, nextTask, "resolution") ?? "720p"));
    setRatio(String(parameterDefault(nextCaps, nextTask, "aspect_ratio") ?? "adaptive"));
    setOutputFormat(String(parameterValues(nextCaps, nextTask, "output_format")[0] ?? "mp4"));
    setMode(nextMode);
  }

  useEffect(() => {
    if (model || !videoModels.length) return;
    const first = groupModels(videoModels)[0]?.models[0];
    if (first) selectModel(first.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [model, videoModels]);

  async function uploadFiles(files: FileList | File[]) {
    const fileArray = Array.from(files);
    if (!fileArray.length) return;
    setUploading(true);
    setError("");
    const form = new FormData();
    fileArray.forEach(file => form.append("files", file));
    try {
      const [response, durations] = await Promise.all([
        api<{ data: Reference[] }>("/api/references", { method: "POST", body: form }),
        Promise.all(fileArray.map(file => readVideoFileDuration(file))),
      ]);
      const enriched = response.data.map((item, idx) =>
        item.kind === "video" && durations[idx]
          ? { ...item, duration_seconds: durations[idx] }
          : item,
      );
      setReferences(current => [...current, ...enriched]);
      if (mode === "text") {
        const nextTotalImages =
          references.filter(item => item.kind === "image").length
          + enriched.filter(item => item.kind === "image").length;
        const uploadedKinds = new Set(enriched.map(item => item.kind));
        const available = availableModes(capabilities, MODES);
        const preferredOrder =
          nextTotalImages >= 2 && uploadedKinds.size === 1 && uploadedKinds.has("image")
            ? ["multimodal", "first_last", "first_frame", "edit", "extend"]
            : ["multimodal", "first_frame", "first_last", "edit", "extend"];
        const matching = preferredOrder
          .map(id => available.find(item => item.id === id))
          .find(item => {
            if (!item) return false;
            const targetTask = MODE_TASKS[item.id] ?? item.id;
            return Array.from(uploadedKinds).every(k => referenceLimit(capabilities, targetTask, k) > 0);
          });
        const fallback = available.find(item =>
          ["multimodal", "first_frame", "first_last"].includes(item.id),
        );
        const nextMode = matching || fallback;
        if (nextMode) setMode(nextMode.id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload fehlgeschlagen");
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function removeReference(reference: Reference) {
    setReferences(current => current.filter(item => item.id !== reference.id));
    await api(`/api/references/${encodeURIComponent(reference.id)}`, { method: "DELETE" }).catch(() => undefined);
  }

  function toggleRealHuman(referenceId: string) {
    setReferences(current =>
      current.map(item => (item.id === referenceId ? { ...item, real_human: !item.real_human } : item)),
    );
  }

  function validationError(): string | null {
    if (!model) return "Bitte wähle ein Modell aus.";
    if (isDraftUpgrade) return null;
    if (promptRequired(capabilities, task) && !prompt.trim()) return "Bitte beschreibe das gewünschte Video.";
    const taskProblem = taskError(task, extras);
    if (taskProblem) return taskProblem;
    const unavailable = modeUnavailable(capabilities, mode);
    if (unavailable) return unavailable;
    const count = (kind: MediaKind) => allKinds.filter(value => value === kind).length;
    for (const kind of ["image", "video", "audio"] as MediaKind[]) {
      const limit = referenceLimit(capabilities, task, kind);
      if (count(kind) > limit) {
        return limit === 0
          ? `Dieses Modell unterstützt keine ${kindLabel[kind]}-Referenzen.`
          : `Zu viele ${kindLabel[kind]}-Referenzen (maximal ${limit}).`;
      }
    }
    if (mode === "first_frame" && (count("image") !== 1 || allKinds.length !== 1)) {
      return "Der Startbild-Modus benötigt genau ein Bild.";
    }
    if (mode === "first_last" && (count("image") !== 2 || allKinds.length !== 2)) {
      return "Start + Ende benötigt genau zwei Bilder.";
    }
    if (mode === "multimodal" && allKinds.length === 0) return "Füge mindestens eine Referenz hinzu.";
    if ((mode === "edit" || mode === "extend") && count("video") < 1) {
      return "Dieser Modus benötigt mindestens ein Referenzvideo.";
    }
    if (mode === "stitch" && count("video") < 2) return "Zum Verbinden werden mindestens zwei Videos benötigt.";
    if (capabilities?.reference_audio_requires_visual && count("audio") && !count("image") && !count("video")) {
      return "Dieses Modell benötigt zu Audio mindestens ein Bild oder Video.";
    }
    return null;
  }

  function buildPayload() {
    if (isDraftUpgrade && draftTaskId) {
      return {
        model,
        ui_mode: "draft_to_video",
        draft_task_id: draftTaskId,
        resolution: "1080p",
        ...(feature(capabilities, "watermark") && watermark ? { watermark: true } : {}),
      };
    }
    return provider === "modelark" ? buildSeedancePayload() : buildUnifiedPayload();
  }

  function buildUnifiedPayload() {
    let imageIndex = 0;
    let baseVideoTaken = mode === "extend" && Boolean(continuationTaskId);
    const roleFor = (item: Reference): string | undefined => {
      if (item.role) return item.role;
      if (mode === "first_frame") return "first_frame";
      if (mode === "first_last" && item.kind === "image") return imageIndex++ === 0 ? "first_frame" : "last_frame";
      if ((mode === "edit" || mode === "extend") && item.kind === "video" && !baseVideoTaken) {
        baseVideoTaken = true;
        return "base_video";
      }
      return undefined;
    };
    const includeReferences = mode !== "text";
    const continuation = mode === "extend" && continuationTaskId
      ? [{ task_id: continuationTaskId, role: "base_video" }]
      : [];
    const uploaded = includeReferences
      ? references.map(item => {
        const role = roleFor(item);
        return { type: item.kind, url: item.url, ...(role ? { role } : {}) };
      })
      : [];
    const usableAssets = assetRefs.filter(asset => rolesFor(capabilities, task, asset.type).length > 0);
    const seconds = durationRange ? duration : effectiveDuration === -1 ? "auto" : effectiveDuration;
    const taskExtrasPayload = taskPayload(task, extras, capabilities);
    const existingKlingOpts =
      (taskExtrasPayload.provider_options as Record<string, Record<string, unknown>> | undefined)?.kling || {};
    const hasPromptMode = capabilities?.provider_options?.includes("prompt_mode") && promptMode !== "director";
    const providerOptions = hasPromptMode
      ? {
        ...(taskExtrasPayload.provider_options as Record<string, unknown> | undefined),
        kling: { ...existingKlingOpts, prompt_mode: promptMode },
      }
      : taskExtrasPayload.provider_options;

    return {
      model,
      ...(activeRoute ? { route: activeRoute } : {}),
      ui_mode: mode,
      task,
      prompt: prompt.trim(),
      ...(hasParameter(capabilities, task, "seconds") ? { seconds } : {}),
      ...(hasParameter(capabilities, task, "resolution") ? { resolution } : {}),
      ...(hasParameter(capabilities, task, "aspect_ratio") ? { aspect_ratio: effectiveRatio } : {}),
      ...taskExtrasPayload,
      ...(providerOptions ? { provider_options: providerOptions } : {}),
      ...(outputFormats.length > 1 ? { output_format: outputFormat } : {}),
      ...(feature(capabilities, "generate_audio") && hasParameter(capabilities, task, "generate_audio")
        ? { generate_audio: generateAudio }
        : {}),
      ...(feature(capabilities, "watermark") ? { watermark } : {}),
      ...(continuation.length || uploaded.length || usableAssets.length
        ? {
          references: [
            ...continuation,
            ...uploaded,
            ...usableAssets.map(asset => ({ type: asset.type, asset_id: asset.asset_id })),
          ],
        }
        : {}),
      ...(includeReferences && references.length
        ? { ui_references: references.map(item => ({ filename: item.filename, kind: item.kind })) }
        : {}),
    };
  }

  function buildSeedancePayload() {
    let imageIndex = continuationTaskId ? 1 : 0;
    const roleFor = (kind: MediaKind) => {
      if (mode === "first_frame") return "first_frame";
      if (mode === "first_last" && kind === "image") return imageIndex++ === 0 ? "first_frame" : "last_frame";
      return `reference_${kind}`;
    };
    const includeReferences = mode !== "text";
    return {
      model,
      ui_mode: mode,
      prompt: prompt.trim(),
      duration: effectiveDuration,
      resolution,
      ratio: effectiveRatio,
      ...(outputFormats.length > 1 ? { output_format: outputFormat } : {}),
      ...((mode === "edit" || mode === "extend") && taskTypes.includes(mode)
        ? { omni_reference_task_type: mode }
        : {}),
      ...(feature(capabilities, "generate_audio") ? { generate_audio: generateAudio } : {}),
      watermark,
      return_last_frame: returnLastFrame,
      ...(nativeField(capabilities, "priority") ? { priority } : {}),
      ...(includeReferences && references.length
        ? {
          reference_urls: references.map(item => ({
            url: item.url,
            media_type: item.kind,
            role: roleFor(item.kind),
            real_human: Boolean(item.real_human),
          })),
        }
        : {}),
      ...(includeReferences && references.length
        ? {
          ui_references: references.map(item => ({
            filename: item.filename,
            kind: item.kind,
            real_human: Boolean(item.real_human),
          })),
        }
        : {}),
      ...(includeReferences && continuationTaskId ? { input_reference_task_id: continuationTaskId } : {}),
    };
  }

  function requestConfirmation() {
    const invalid = validationError();
    if (invalid) return setError(invalid);
    setError("");
    setConfirming(true);
  }

  async function generate() {
    setConfirming(false);
    setCreating(true);
    try {
      const job = await api<Job>("/api/videos", { method: "POST", body: JSON.stringify(buildPayload()) });
      setJobs(current => [job, ...current.filter(item => item.id !== job.id)]);
      setMobileVideoPane("feed");
      setPrompt("");
      setPreviousPrompt(null);
      setOptSummary(null);
      setContinuationTaskId(null);
      setDraftTaskId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Generierung fehlgeschlagen");
    } finally {
      setCreating(false);
    }
  }

  async function deleteJob(job: Job) {
    try {
      await api(`/api/videos/${encodeURIComponent(job.id)}`, { method: "DELETE" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Der Job konnte nicht gelöscht werden");
      return;
    }
    setJobs(current => current.filter(item => item.id !== job.id));
    if (detailsJob?.id === job.id) setDetailsJob(null);
  }

  function isAudioOnly(job: Job): boolean {
    const variants = job.provider.outputs?.[0]?.variants;
    return Boolean(variants && !variants.includes("video") && variants.includes("audio"));
  }

  function variantLabel(variant: string, job: Job): string {
    if (variant === "video") return String(job.request?.output_format || "mp4").toUpperCase();
    if (variant === "audio_wav") return "WAV";
    if (variant.startsWith("product_image")) return `Produkt ${variant.split("_").pop()}`;
    if (variant.startsWith("model_image")) return `Model ${variant.split("_").pop()}`;
    return VARIANT_LABELS[variant] || variant;
  }

  function capabilitiesOf(job: Job): ModelCapabilities | undefined {
    const modelId = job.request?.model || job.model;
    return config.models.find(option => option.id === modelId)?.capabilities;
  }

  function modelLabelOf(job: Job): string {
    const modelId = job.request?.model || job.model;
    return config.models.find(option => option.id === modelId)?.label || modelId || "Video";
  }

  function continueFrom(job: Job) {
    setDraftTaskId(null);
    const jobModel = job.request?.model || job.model;
    if (extendsVideos(capabilitiesOf(job))) {
      if (jobModel) selectModel(jobModel);
      setMode("extend");
      setReferences([]);
      setContinuationTaskId(job.id);
      setPrompt("Continue the scene seamlessly. ");
      setWorkspace("video");
      setMobileVideoPane("create");
      return;
    }
    setMode("first_frame");
    setReferences([]);
    setContinuationTaskId(job.id);
    setPrompt("Continue the scene seamlessly from the previous final frame. ");
    setWorkspace("video");
    setMobileVideoPane("create");
  }

  function upgradeDraft(job: Job) {
    const jobModel = job.request?.model || job.model;
    if (jobModel) selectModel(jobModel);
    setDraftTaskId(job.id);
    setResolution("1080p");
    setContinuationTaskId(null);
    setWorkspace("video");
    setMobileVideoPane("create");
  }

  function remixJob(job: Job) {
    setDraftTaskId(null);
    setContinuationTaskId(null);
    const jobModel = job.request?.model || job.model;
    if (jobModel && videoModels.some(m => m.id === jobModel)) {
      selectModel(jobModel);
    }
    if (job.prompt) setPrompt(job.prompt);
    const req = job.request || {};
    if (req.resolution) setResolution(String(req.resolution));
    const reqRatio = req.ratio || req.aspect_ratio;
    if (reqRatio) setRatio(String(reqRatio));
    const reqSec = req.duration ?? (typeof req.seconds === "number" ? req.seconds : undefined);
    if (reqSec !== undefined) setDuration(Number(reqSec));
    setWorkspace("video");
    setMobileVideoPane("create");
  }

  async function copyPrompt(job: Job) {
    const text = job.prompt || "";
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(job.id);
      window.setTimeout(() => setCopiedId(current => (current === job.id ? null : current)), 1800);
    } catch {
      // Clipboard may require HTTPS
    }
  }

  async function animateImage(imageUrl: string, sourcePrompt: string) {
    setWorkspace("video");
    setMobileVideoPane("create");
    setError("");
    try {
      const file = await fileFromImageUrl(imageUrl, "studio-image");
      await uploadFiles([file]);
      const supportsFirstFrame = !modeUnavailable(capabilities, "first_frame");
      setMode(supportsFirstFrame ? "first_frame" : "multimodal");
      if (sourcePrompt) setPrompt(sourcePrompt);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Übergabe ins Video-Studio fehlgeschlagen");
    }
  }

  async function optimizeVideoPrompt() {
    if (!config.prompt_optimizer?.available) {
      setWorkspace("settings");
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
          model,
          modality: "video",
          task,
          aspect_ratio: effectiveRatio,
          resolution,
          seconds: effectiveDuration,
          generate_audio: audioSupported ? generateAudio : undefined,
          references: allKinds,
          target_language: optLang,
        }),
      });
      setPreviousPrompt(before);
      setPrompt(res.optimized_prompt);
      setOptSummary({
        text: res.summary || "Prompt auf das gewählte Modell abgestimmt.",
        llm: res.llm_model,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Prompt-Optimierung fehlgeschlagen");
    } finally {
      setOptimizing(false);
    }
  }

  async function openLitellmExport() {
    try {
      setLitellmExport((await api<{ yaml: string }>("/api/litellm-config")).yaml);
    } catch (err) {
      setError(err instanceof Error ? err.message : "LiteLLM-Export konnte nicht geladen werden");
    }
  }

  async function logout() {
    await api("/api/session", { method: "DELETE" });
    onLogout();
  }

  const audioSupported = feature(capabilities, "generate_audio") && hasParameter(capabilities, task, "generate_audio");

  const videoCostEstimate = useMemo(() => {
    if (!selectedModel?.pricing) return null;
    const includeReferences = mode !== "text";

    // Resolve effective output duration (Multi-Shot sum, Draft upgrade source duration, or Auto range)
    let estimatedDuration = effectiveDuration;
    if (isDraftUpgrade && draftTaskId) {
      const draftJob = jobs.find(j => j.id === draftTaskId);
      const rawSec = draftJob?.provider?.outputs?.[0]?.seconds ?? draftJob?.request?.duration;
      const parsedSec = Number(rawSec);
      estimatedDuration = Number.isFinite(parsedSec) && parsedSec > 0 ? parsedSec : 5;
    } else if (task === "multi_shot" && extras.shotMode === "customize") {
      const shotSum = extras.shots.reduce((sum, s) => sum + (s.prompt.trim() ? s.seconds : 0), 0);
      if (shotSum > 0) estimatedDuration = shotSum;
    }

    const positiveDurations = durationOptions.filter(v => v > 0);
    const autoDurationRange: [number, number] | undefined = durationRange
      ? [durationRange.min, Math.min(durationRange.max, 15)]
      : positiveDurations.length >= 2
        ? [Math.min(...positiveDurations), Math.min(Math.max(...positiveDurations), 15)]
        : [4, 10];

    // Collect known & unknown video reference durations (uploads + continuation job)
    const inputVideoDurations: number[] = [];
    let unknownVideoInputCount = 0;
    if (includeReferences) {
      for (const ref of references) {
        if (ref.kind !== "video") continue;
        if (ref.duration_seconds && ref.duration_seconds > 0) {
          inputVideoDurations.push(ref.duration_seconds);
        } else {
          unknownVideoInputCount += 1;
        }
      }
      if (mode === "extend" && continuationTaskId) {
        const srcJob = jobs.find(j => j.id === continuationTaskId);
        const rawSec = srcJob?.provider?.outputs?.[0]?.seconds ?? srcJob?.request?.duration;
        const parsedSec = Number(rawSec);
        if (Number.isFinite(parsedSec) && parsedSec > 0) {
          inputVideoDurations.push(parsedSec);
        } else {
          unknownVideoInputCount += 1;
        }
      }
    }

    return estimateVideoCost({
      pricing: selectedModel.pricing,
      duration: estimatedDuration,
      autoDurationRange,
      resolution: isDraftUpgrade ? "1080p" : resolution,
      aspectRatio: effectiveRatio,
      generateAudio,
      audioSupported,
      task,
      count: extras.n || 1,
      isDraftUpgrade,
      inputVideoDurations,
      unknownVideoInputCount,
      referenceImageCount: includeReferences
        ? references.filter(item => item.kind === "image").length
        : 0,
    });
  }, [
    selectedModel?.pricing,
    mode,
    effectiveDuration,
    isDraftUpgrade,
    draftTaskId,
    jobs,
    task,
    extras.shotMode,
    extras.shots,
    extras.n,
    durationOptions,
    durationRange,
    references,
    continuationTaskId,
    resolution,
    effectiveRatio,
    generateAudio,
    audioSupported,
  ]);

  return (
    <div className="hf-shell">
      {/* Persistent Higgsfield-style top navigation bar */}
      <header className="hf-topbar">
        <div className="hf-topbar-left">
          <a
            className="hf-brand"
            href="https://marcmeese.de"
            target="_blank"
            rel="noreferrer"
            title="Marc Meese"
          >
            <span className="hf-brand-badge">
              <img src="/icons/icon-192.png?v=2" alt="AI Studio" />
            </span>
            <strong>AI Studio</strong>
          </a>

          <nav className="hf-nav" aria-label="Arbeitsbereiche">
            <button
              type="button"
              className={`hf-nav-link ${workspace === "video" ? "active" : ""}`}
              onClick={() => setWorkspace("video")}
            >
              <Icon name="video" />
              Video
            </button>
            <button
              type="button"
              className={`hf-nav-link ${workspace === "image" ? "active" : ""}`}
              onClick={() => setWorkspace("image")}
            >
              <Icon name="image" />
              Bild
              {imageModels.length > 0 ? (
                <em className="hf-nav-count">{imageModels.length}</em>
              ) : (
                <em className="hf-nav-ready">NEU</em>
              )}
            </button>
            <button
              type="button"
              className={`hf-nav-link ${workspace === "assets" ? "active" : ""}`}
              onClick={() => setWorkspace("assets")}
            >
              <Icon name="folder" />
              Assets
              {references.length + assetRefs.length > 0 && (
                <em className="hf-nav-count">{references.length + assetRefs.length}</em>
              )}
            </button>
            <button
              type="button"
              className={`hf-nav-link ${workspace === "settings" ? "active" : ""}`}
              onClick={() => setWorkspace("settings")}
            >
              <Icon name="key" />
              Keys &amp; Konto
            </button>
          </nav>
        </div>

        <div className="hf-topbar-right">
          {pwa.offline && (
            <span className="hf-offline-chip" role="status">
              <i />
              <span>Offline</span>
            </span>
          )}
          {pwa.canInstall && (
            <button
              type="button"
              className="hf-outline-btn install-btn"
              onClick={() => void pwa.install()}
              title="AI Studio als App (PWA) installieren"
            >
              <Icon name="download" />
              <span>App</span>
            </button>
          )}
          <button
            type="button"
            className="hf-outline-btn"
            onClick={openLitellmExport}
            title="model_list für die LiteLLM-Konfiguration anzeigen"
          >
            <Icon name="code" />
            <span>LiteLLM</span>
          </button>
          {(() => {
            const hours = Math.max(
              1,
              Math.round((config?.job_ttl_seconds || 86400) / 3600),
            );
            const label =
              hours >= 48 && hours % 24 === 0
                ? `${hours / 24} Tage`
                : `${hours}h`;
            const sourceHint =
              config?.retention?.media_source === "ui"
                ? "Admin-Einstellung"
                : "ENV-Standard";
            return (
              <span
                className="hf-retention-chip"
                title={`Generierte Medien werden nach ${label} automatisch gelöscht (${sourceHint})`}
              >
                <i />
                <span>{label} Speicher</span>
              </span>
            );
          })()}
          <button type="button" className="hf-icon-btn" onClick={logout} title="Abmelden" aria-label="Abmelden">
            <Icon name="logout" />
          </button>
        </div>
      </header>

      {/* Main Workspace Router */}
      {workspace === "video" && (
        <>
          <div className="hf-mobile-pane-switch" role="tablist" aria-label="Studio-Ansicht">
            <button
              type="button"
              role="tab"
              aria-selected={mobileVideoPane === "create"}
              className={mobileVideoPane === "create" ? "active" : ""}
              onClick={() => setMobileVideoPane("create")}
            >
              <Icon name="wand" />
              Erstellen
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mobileVideoPane === "feed"}
              className={mobileVideoPane === "feed" ? "active" : ""}
              onClick={() => setMobileVideoPane("feed")}
            >
              <Icon name="grid" />
              Galerie
              {jobs.length > 0 && <em className="hf-nav-count">{jobs.length}</em>}
            </button>
          </div>
          <main className={`hf-video-workspace mobile-pane-${mobileVideoPane}`}>
          {/* Left Fixed Higgsfield Control Sidebar */}
          <aside className="hf-sidebar">
            <div className="hf-sidebar-scroll">
              {/* Workflow Tabs */}
              {!isDraftUpgrade && visibleModes.length > 1 && (
                <div className="hf-workflow-bar" role="tablist" aria-label="Workflow">
                  {visibleModes.map(item => {
                    const unavailable = modeUnavailable(capabilities, item.id);
                    return (
                      <button
                        type="button"
                        key={item.id}
                        role="tab"
                        aria-selected={mode === item.id}
                        className={`hf-workflow-pill ${mode === item.id ? "active" : ""}`}
                        disabled={Boolean(unavailable)}
                        title={unavailable || item.tooltip}
                        onClick={() => {
                          setMode(item.id);
                          if (item.id !== "first_frame" && item.id !== "extend") setContinuationTaskId(null);
                        }}
                      >
                        {item.label}
                      </button>
                    );
                  })}
                </div>
              )}

              {/* Sticky Model Picker Card */}
              <div className="hf-sticky-model">
                <ModelPicker
                  models={videoModels}
                  selectedId={model}
                  onSelect={selectModel}
                  variant="card"
                  disabled={!videoModels.length}
                  fx={config.pricing_fx}
                />
                {routeChoices.length > 1 && (
                  <div className="hf-route-bar" role="group" aria-label="API-Route wählen">
                    <span className="hf-route-label">Route</span>
                    <div className="hf-route-pills">
                      {routeChoices.map(rt => (
                        <button
                          key={rt}
                          type="button"
                          className={`hf-route-pill ${activeRoute === rt ? "active" : ""}`}
                          title={
                            rt === "auto"
                              ? config.auto_gateway_fallback !== false
                                ? "Direkt zuerst, bei Quota-/Zugriffsfehler automatischer Fallback auf Proxy"
                                : "Direkt zuerst (automatischer Proxy-Fallback in Einstellungen deaktiviert)"
                              : undefined
                          }
                          onClick={() => setSelectedRoute(rt)}
                        >
                          {routeLabel(rt)}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
                {availableRoutes.length === 1 && availableRoutes[0] !== "direct" && (
                  <div className="hf-route-bar single">
                    <span className="hf-route-label">Gateway</span>
                    <span className="hf-badge status-gateway">via {routeLabel(availableRoutes[0])}</span>
                  </div>
                )}
                {!videoModels.length && (
                  <button
                    type="button"
                    className="hf-btn lime full sm"
                    style={{ marginTop: 8 }}
                    onClick={() => setWorkspace("settings")}
                  >
                    <Icon name="key" />
                    Eigene Provider-Keys hinterlegen
                  </button>
                )}
              </div>

              {/* Draft -> 1080p Final Cut Mode */}
              {isDraftUpgrade ? (
                <div className="hf-draft-banner">
                  <div className="hf-draft-banner-head">
                    <span className="hf-badge status-draft">DRAFT → 1080P</span>
                    <button
                      type="button"
                      className="hf-icon-btn sm"
                      onClick={() => setDraftTaskId(null)}
                      title="Draft-Upgrade abbrechen"
                    >
                      <Icon name="close" />
                    </button>
                  </div>
                  <strong>Final Cut aus 480p-Entwurf rendern</strong>
                  <p>
                    Prompt, Referenzen, Dauer und Seitenverhältnis werden 1:1 aus dem Entwurf übernommen und in
                    voller 1080p-Auflösung gerendert.
                  </p>
                  <code>{draftTaskId}</code>
                </div>
              ) : (
                <>
                  {/* References Dropzone & Cards */}
                  {(mode !== "text" || supportsAnyRefMode) && refKinds.length > 0 && (
                    <div className="hf-section">
                      <div className="hf-section-head">
                        <span>{refSectionTitle}</span>
                        <em>
                          {mode === "text"
                            ? references.length > 0
                              ? "Inaktiv im Text-Modus"
                              : "Optional"
                            : `${allKinds.length} aktiv`}
                        </em>
                      </div>
                      <div
                        className={`hf-dropzone ${uploading ? "uploading" : ""}`}
                        role="button"
                        tabIndex={0}
                        onKeyDown={event => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            fileInput.current?.click();
                          }
                        }}
                        onDragOver={event => event.preventDefault()}
                        onDrop={event => {
                          event.preventDefault();
                          void uploadFiles(event.dataTransfer.files);
                        }}
                        onClick={() => fileInput.current?.click()}
                      >
                        <input
                          ref={fileInput}
                          hidden
                          multiple={refMultiple}
                          type="file"
                          accept={refAccept}
                          onChange={event => event.target.files && void uploadFiles(event.target.files)}
                        />
                        <div className="hf-dropzone-icon">
                          <Icon name="upload" />
                        </div>
                        <div className="hf-dropzone-copy">
                          <strong>{uploading ? "Dateien werden hochgeladen …" : refDropzoneTitle}</strong>
                          <span>{refDropzoneHint || "Klicken oder hineinziehen"}</span>
                        </div>
                      </div>

                      {continuationTaskId && (
                        <div className="hf-ref-item continuation">
                          <div className="hf-ref-thumb icon">
                            <Icon name="play" />
                          </div>
                          <div className="hf-ref-info">
                            <strong>{mode === "extend" ? "Vorheriges Video" : "Letztes Frame"}</strong>
                            <span>{continuationTaskId}</span>
                          </div>
                          <button
                            type="button"
                            className="hf-icon-btn sm"
                            onClick={() => setContinuationTaskId(null)}
                            title="Entfernen"
                          >
                            <Icon name="close" />
                          </button>
                        </div>
                      )}

                      {references.length > 0 && (
                        <div className="hf-ref-list">
                          {references.map((item, index) => (
                            <div className="hf-ref-item" key={item.id}>
                              {item.kind === "image" ? (
                                <img className="hf-ref-thumb" src={referencePreviewUrl(item)} alt={item.filename || "Referenz"} />
                              ) : (
                                <div className={`hf-ref-thumb icon kind-${item.kind}`}>
                                  <Icon name={item.kind === "video" ? "video" : "audio"} />
                                </div>
                              )}
                              <div className="hf-ref-info">
                                <strong title={item.filename || item.id}>
                                  {item.filename || `${kindLabel[item.kind]} ${index + 1}`}
                                </strong>
                                <span>
                                  {item.role
                                    ? (ROLE_NAMES[item.role] || item.role)
                                    : mode === "text"
                                      ? `${kindLabel[item.kind]} · im Text-Modus inaktiv`
                                      : mode === "first_frame" && item.kind === "image"
                                        ? "Startbild (Frame 1)"
                                        : mode === "first_last" && item.kind === "image"
                                          ? (index + (continuationTaskId ? 1 : 0) === 0
                                            ? "Startbild (Frame 1)"
                                            : "Endbild (Letztes Frame)")
                                          : mode === "multimodal"
                                            ? `Referenz-${kindLabel[item.kind]} #${index + 1}`
                                            : (mode === "edit" || mode === "extend") && item.kind === "video"
                                              ? "Ausgangsvideo"
                                              : `${kindLabel[item.kind]} #${index + 1}`}
                                </span>
                                {provider !== "modelark" && rolesFor(capabilities, task, item.kind).length > 1 && (
                                  <select
                                    className="hf-role-select"
                                    value={item.role || ""}
                                    onChange={event =>
                                      setReferences(current =>
                                        current.map(entry =>
                                          entry.id === item.id
                                            ? { ...entry, role: event.target.value || undefined }
                                            : entry,
                                        ),
                                      )}
                                    aria-label="Rolle der Referenz"
                                  >
                                    <option value="">Rolle automatisch</option>
                                    {rolesFor(capabilities, task, item.kind).map(role => (
                                      <option key={role} value={role}>
                                        {ROLE_NAMES[role] || role}
                                      </option>
                                    ))}
                                  </select>
                                )}
                                {feature(capabilities, "real_human") && (
                                  <label className="hf-inline-check">
                                    <input
                                      type="checkbox"
                                      checked={Boolean(item.real_human)}
                                      onChange={() => toggleRealHuman(item.id)}
                                    />
                                    <span>Reale Person verifizieren</span>
                                  </label>
                                )}
                              </div>
                              <button
                                type="button"
                                className="hf-icon-btn sm danger"
                                onClick={() => void removeReference(item)}
                                title="Entfernen"
                              >
                                <Icon name="trash" />
                              </button>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Prompt Box */}
                  <div className="hf-section">
                    <div className="hf-section-head">
                      <label htmlFor="video-prompt">Prompt</label>
                      <em>
                        {prompt.length}
                        {capabilities?.prompt?.max_chars ? ` / ${capabilities.prompt.max_chars.toLocaleString("de-DE")}` : ""}
                      </em>
                    </div>
                    <div className="hf-prompt-box">
                      <textarea
                        id="video-prompt"
                        value={prompt}
                        onChange={event => setPrompt(event.target.value)}
                        placeholder="Beschreibe Szene, Bewegung, Kamera, Licht und Ton …"
                        rows={5}
                      />
                      <div className="hf-prompt-optimize-bar">
                        <button
                          type="button"
                          className={`hf-optimize-btn ${!config.prompt_optimizer?.available ? "locked" : ""}`}
                          disabled={optimizing || (Boolean(config.prompt_optimizer?.available) && !prompt.trim())}
                          onClick={() => void optimizeVideoPrompt()}
                          title={
                            config.prompt_optimizer?.available
                              ? `Prompt auf ${selectedModel?.label || "das Modell"} optimieren (${config.prompt_optimizer.model})`
                              : "OpenAI- oder Gemini-Key unter Keys & Konto hinterlegen"
                          }
                        >
                          <Icon name={config.prompt_optimizer?.available ? "wand" : "lock"} />
                          <span>
                            {optimizing
                              ? "Optimiere …"
                              : config.prompt_optimizer?.available
                                ? "Prompt optimieren"
                                : "Key für Optimierung"}
                          </span>
                        </button>
                        <div className="hf-lang-toggle" role="group" aria-label="Zielsprache für Optimierung">
                          <button
                            type="button"
                            className={optLang === "keep" ? "active" : ""}
                            onClick={() => setOptLang("keep")}
                            title="Eingabesprache beibehalten"
                          >
                            Original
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
                      {optSummary && (
                        <div className="hf-optimize-banner">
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
                      <p className="hf-prompt-hint">
                        <Icon name="spark" />
                        <span>{promptHintFor(provider)}</span>
                      </p>
                    </div>
                  </div>

                  {/* Asset Library & Task-Specific Fields */}
                  <AssetLibrary
                    caps={capabilities}
                    task={task}
                    selected={assetRefs}
                    onChange={setAssetRefs}
                    references={references}
                  />
                  <TaskFields
                    task={task}
                    caps={capabilities}
                    extras={extras}
                    onChange={setExtras}
                    references={references}
                  />

                  {/* Higgsfield-style Grouped Settings Card */}
                  <div className="hf-section">
                    <div className="hf-section-head hf-mobile-only-head">
                      <span>Parameter</span>
                    </div>
                    <div className="hf-settings-card">
                      <div className="hf-settings-strip">
                      {durationRange && (
                        <label className="hf-strip-control" title="Dauer in Sekunden">
                          <Icon name="clock" />
                          <input
                            type="number"
                            step={0.1}
                            min={durationRange.min}
                            max={durationRange.max}
                            value={duration}
                            onChange={event => setDuration(Number(event.target.value))}
                            aria-label="Dauer"
                          />
                          <small>s</small>
                        </label>
                      )}
                      {!durationRange && durationOptions.length > 0 && !(task === "multi_shot" && extras.shotMode === "customize") && (
                        <label className="hf-strip-control" title={durationLock ? durationLock.message : "Dauer"}>
                          <Icon name="clock" />
                          <select
                            value={effectiveDuration}
                            disabled={!capabilities || durationLocked}
                            onChange={event => setDuration(Number(event.target.value))}
                            aria-label="Dauer"
                          >
                            {durationOptions.map(val => (
                              <option key={val} value={val}>
                                {val === -1 ? "Auto" : `${val}s`}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                      {ratioOptions.length > 0 && hasParameter(capabilities, task, "aspect_ratio") && (
                        <label className="hf-strip-control" title={ratioLock ? ratioLock.message : "Seitenverhältnis"}>
                          <Icon name="ratio" />
                          <select
                            value={effectiveRatio}
                            disabled={!capabilities || ratioLocked}
                            onChange={event => setRatio(event.target.value)}
                            aria-label="Format"
                          >
                            {ratioOptions.map(val => (
                              <option key={val} value={val}>{val}</option>
                            ))}
                          </select>
                        </label>
                      )}
                      {resolutionOptions.length > 0 && (
                        <label className="hf-strip-control" title="Auflösung">
                          <Icon name="diamond" />
                          <select
                            value={resolution}
                            disabled={!capabilities}
                            onChange={event => setResolution(event.target.value)}
                            aria-label="Auflösung"
                          >
                            {resolutionOptions.map(val => (
                              <option key={val} value={val}>
                                {val === "480p" && capabilities?.features?.draft ? "480p Draft" : val}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                      {audioSupported && (
                        <button
                          type="button"
                          className={`hf-audio-toggle ${generateAudio ? "on" : ""}`}
                          onClick={() => setGenerateAudio(v => !v)}
                          title={generateAudio ? "Synchrones Audio aktiv" : "Ohne Audio (stumm)"}
                          aria-pressed={generateAudio}
                          aria-label="Synchrones Audio umschalten"
                        >
                          <Icon name={generateAudio ? "audio" : "audioOff"} />
                        </button>
                      )}
                    </div>

                    {outputFormats.length > 1 && (
                      <div className="hf-settings-row">
                        <span>Dateiformat</span>
                        <select value={outputFormat} onChange={event => setOutputFormat(event.target.value)}>
                          {outputFormats.map(val => (
                            <option key={val} value={val}>{val.toUpperCase()}</option>
                          ))}
                        </select>
                      </div>
                    )}

                    {provider === "modelark" && nativeField(capabilities, "priority") && (
                      <div className="hf-settings-row">
                        <span>Priorität</span>
                        <select value={priority} onChange={event => setPriority(Number(event.target.value))}>
                          {Array.from({ length: 10 }, (_, val) => (
                            <option key={val} value={val}>
                              {val === 0 ? "0 · Standard" : String(val)}
                            </option>
                          ))}
                        </select>
                      </div>
                    )}

                    {capabilities?.provider_options?.includes("prompt_mode") && (
                      <div className="hf-settings-row">
                        <span>Prompt-Modus</span>
                        <select
                          value={promptMode}
                          onChange={event => setPromptMode(event.target.value as "director" | "precision")}
                        >
                          <option value="director">Director (Standard)</option>
                          <option value="precision">Precision (Enterprise)</option>
                        </select>
                      </div>
                    )}

                    {feature(capabilities, "watermark") && (
                      <div className="hf-settings-row">
                        <span>AI-Wasserzeichen</span>
                        <button
                          type="button"
                          className={`hf-switch ${watermark ? "on" : ""}`}
                          onClick={() => setWatermark(v => !v)}
                          aria-pressed={watermark}
                          aria-label="AI-Wasserzeichen"
                        >
                          <span />
                        </button>
                      </div>
                    )}

                    {feature(capabilities, "last_frame_output") && (
                      <div className="hf-settings-row">
                        <span>Letztes Frame behalten</span>
                        <button
                          type="button"
                          className={`hf-switch ${returnLastFrame ? "on" : ""}`}
                          onClick={() => setReturnLastFrame(v => !v)}
                          aria-pressed={returnLastFrame}
                          aria-label="Letztes Frame behalten"
                        >
                          <span />
                        </button>
                      </div>
                    )}
                    </div>
                  </div>
                </>
              )}

              {error && <div className="hf-error-banner">{error}</div>}
            </div>

            {/* Pinned Generate Footer */}
            <div className="hf-sidebar-footer">
              <div className="hf-footer-summary">
                {isDraftUpgrade ? (
                  <span>Draft → 1080p Final Cut · {selectedModel?.label}</span>
                ) : (
                  <span>
                    {effectiveDuration === -1 ? "Auto" : `${effectiveDuration}s`} · {resolution} · {effectiveRatio}
                    {audioSupported ? (generateAudio ? " · Audio" : " · Stumm") : ""}
                  </span>
                )}
                {videoCostEstimate && (
                  <span
                    className="hf-cost-pill"
                    title={`${formatCostSummary(videoCostEstimate, config.pricing_fx)} · ${videoCostEstimate.breakdown.map(b => `${b.label}: ${b.detail}`).join(" + ")}`}
                  >
                    {formatCostCompact(videoCostEstimate, config.pricing_fx)}
                  </span>
                )}
              </div>
              <button
                type="button"
                className="hf-generate-cta"
                onClick={requestConfirmation}
                disabled={creating || uploading || !videoModels.length}
              >
                <Icon name="spark" />
                <span>
                  {creating
                    ? "Task wird gestartet …"
                    : isDraftUpgrade
                      ? "1080p Final Cut starten"
                      : "Generieren"}
                </span>
              </button>
            </div>
          </aside>

          {/* Right Feed / Gallery Panel */}
          <section className="hf-feed-panel">
            <div className="hf-canvas-toolbar">
              <div className="hf-toolbar-left">
                <span className="hf-toolbar-tab active">
                  <Icon name="folder" />
                  Meine Generierungen
                  <em className="hf-count-chip">{jobs.length}</em>
                </span>
              </div>

              <div className="hf-toolbar-right">
                <div className="hf-search-box compact">
                  <Icon name="search" />
                  <input
                    value={searchQuery}
                    onChange={event => setSearchQuery(event.target.value)}
                    placeholder="Suchen …"
                    aria-label="Generierungen durchsuchen"
                  />
                </div>
                <div className="hf-segmented compact" role="tablist" aria-label="Statusfilter">
                  {(
                    [
                      ["all", "Alle"],
                      ["completed", "Fertig"],
                      ["active", "Aktiv"],
                      ["failed", "Fehler"],
                    ] as const
                  ).map(([id, label]) => (
                    <button
                      type="button"
                      key={id}
                      className={statusFilter === id ? "active" : ""}
                      onClick={() => setStatusFilter(id)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <div className="hf-segmented compact" role="tablist" aria-label="Ansicht">
                  <button
                    type="button"
                    className={feedView === "feed" ? "active" : ""}
                    onClick={() => setFeedView("feed")}
                    title="Detail-Feed"
                  >
                    <Icon name="list" />
                  </button>
                  <button
                    type="button"
                    className={feedView === "grid" ? "active" : ""}
                    onClick={() => setFeedView("grid")}
                    title="Galerie-Raster"
                  >
                    <Icon name="grid" />
                  </button>
                </div>
              </div>
            </div>

            {filteredJobs.length > 0 ? (
              <div className={`hf-feed-scroll view-${feedView}`}>
                {filteredJobs.map(job => {
                  const jobCaps = capabilitiesOf(job);
                  const jobProvider = providerOf(jobCaps);
                  const done = job.provider.status === "completed";
                  const failed = job.provider.status === "failed";
                  const audioOnly = isAudioOnly(job);
                  const req = job.request || {};
                  const sec = req.duration ?? (typeof req.seconds === "number" ? req.seconds : undefined);
                  const jobRatio =
                    typeof req.ratio === "string" && req.ratio
                      ? req.ratio
                      : typeof req.aspect_ratio === "string" && req.aspect_ratio
                        ? req.aspect_ratio
                        : "";
                  const draftEligible = canUpgradeDraft(jobCaps, job);
                  const variants = resultVariants(job.provider.outputs);
                  const source = jobSourceRoute(job);

                  return (
                    <article className={`hf-gen-card view-${feedView}`} key={job.id}>
                      {/* Media Stage */}
                      <div className={`hf-gen-media status-${job.provider.status}`}>
                        {done ? (
                          audioOnly ? (
                            <div className="hf-gen-state">
                              <div className="hf-state-orb"><Icon name="audio" /></div>
                              <audio controls src={`/api/videos/${encodeURIComponent(job.id)}/content?variant=audio`} />
                            </div>
                          ) : (
                            <video
                              controls
                              playsInline
                              preload="metadata"
                              src={`/api/videos/${encodeURIComponent(job.id)}/content`}
                            />
                          )
                        ) : (
                          <div className="hf-gen-state">
                            <div className={`hf-state-orb ${failed ? "failed" : "active"}`}>
                              <Icon name={failed ? "close" : "spark"} />
                            </div>
                            <strong>{statusTitle(job.provider.status, job.provider.provider_status)}</strong>
                            <span>
                              {job.provider.error?.message
                                || (job.provider.provider_status === "asset_processing"
                                  ? "BytePlus prüft deine Real-Human-Referenz."
                                  : `${providerLabel(jobCaps)} verarbeitet deine Szene.`)}
                            </span>
                            {!failed && (
                              <div className="hf-progress-track">
                                <i style={{ width: `${job.provider.progress || 18}%` }} />
                              </div>
                            )}
                          </div>
                        )}

                        <div className="hf-media-overlay-top">
                          {done && (
                            <a
                              className="hf-tile-icon"
                              href={`/api/videos/${encodeURIComponent(job.id)}/content?variant=${encodeURIComponent(variants[0].variant)}&output=${variants[0].output}`}
                              download
                              title="Herunterladen"
                            >
                              <Icon name="download" />
                            </a>
                          )}
                          <button
                            type="button"
                            className="hf-tile-icon"
                            onClick={() => setDetailsJob(job)}
                            title="Details anzeigen"
                          >
                            <Icon name="info" />
                          </button>
                          <button
                            type="button"
                            className="hf-tile-icon danger"
                            onClick={() => void deleteJob(job)}
                            title="Job löschen"
                          >
                            <Icon name="trash" />
                          </button>
                        </div>
                      </div>

                      {/* Higgsfield-style Right Metadata Card */}
                      <div className="hf-gen-meta">
                        <div className="hf-gen-meta-top">
                          <span
                            className="hf-gen-model-chip"
                            title={
                              source.fallbackFrom
                                ? `Automatischer Proxy-Fallback (${source.fallbackFrom} → ${source.label})`
                                : `Quelle: ${source.label}`
                            }
                          >
                            <ProviderMark provider={jobProvider} />
                            <span>{modelLabelOf(job)}</span>
                            <span className={`hf-source-route-tag route-${source.route}`}>
                              / {source.label}
                            </span>
                          </span>
                          <StatusPill status={job.provider.status} />
                        </div>

                        <p className="hf-gen-prompt">{job.prompt || "Ohne Prompt"}</p>

                        {req.ui_references && req.ui_references.length > 0 && (
                          <div className="hf-gen-refs">
                            {req.ui_references.slice(0, 4).map((ref, idx) => (
                              <span key={idx} className="hf-spec-chip">
                                {ref.filename || `${ref.kind || "Ref"} ${idx + 1}`}
                              </span>
                            ))}
                            {req.ui_references.length > 4 && (
                              <span className="hf-spec-chip">+{req.ui_references.length - 4}</span>
                            )}
                          </div>
                        )}

                        <div className="hf-gen-specs">
                          {req.resolution && <span className="hf-spec-chip">{String(req.resolution)}</span>}
                          {sec !== undefined && (
                            <span className="hf-spec-chip">{sec === -1 ? "Auto" : `${sec}s`}</span>
                          )}
                          {jobRatio && <span className="hf-spec-chip">{String(jobRatio)}</span>}
                          <span className="hf-spec-chip">{MODE_LABELS[job.mode] || job.mode}</span>
                        </div>

                        <div className="hf-gen-actions">
                          {done && variants.map(({ output, variant }, index) => (
                            <a
                              key={`${output}-${variant}`}
                              className={`hf-btn sm ${index === 0 ? "lime" : "ghost"}`}
                              href={`/api/videos/${encodeURIComponent(job.id)}/content?variant=${encodeURIComponent(variant)}&output=${output}`}
                              download
                            >
                              <Icon name="download" />
                              {variantLabel(variant, job)}
                              {output > 0 ? ` ${output + 1}` : ""}
                            </a>
                          ))}
                          {draftEligible && (
                            <button
                              type="button"
                              className="hf-btn sm accent-outline"
                              onClick={() => upgradeDraft(job)}
                            >
                              <Icon name="spark" />
                              Auf 1080p
                            </button>
                          )}
                          {done && job.provider.last_frame_available && (
                            <>
                              <a
                                className="hf-btn sm ghost"
                                href={`/api/videos/${encodeURIComponent(job.id)}/last-frame`}
                                download
                              >
                                <Icon name="image" />
                                Frame
                              </a>
                              <button type="button" className="hf-btn sm ghost" onClick={() => continueFrom(job)}>
                                <Icon name="play" />
                                Fortsetzen
                              </button>
                            </>
                          )}
                          {done && extendsVideos(jobCaps) && (
                            <button type="button" className="hf-btn sm ghost" onClick={() => continueFrom(job)}>
                              <Icon name="play" />
                              Verlängern
                            </button>
                          )}
                        </div>

                        <div className="hf-gen-footer">
                          <time>{formatMoment(job.created_at)}</time>
                          <div className="hf-gen-footer-btns">
                            <button
                              type="button"
                              className="hf-text-btn"
                              onClick={() => void copyPrompt(job)}
                              disabled={!job.prompt}
                              title="Prompt kopieren"
                            >
                              <Icon name={copiedId === job.id ? "check" : "copy"} />
                              {copiedId === job.id ? "Kopiert" : "Copy"}
                            </button>
                            <button
                              type="button"
                              className="hf-text-btn"
                              onClick={() => remixJob(job)}
                              title="Einstellungen & Prompt ins Studio übernehmen"
                            >
                              <Icon name="refresh" />
                              Remix
                            </button>
                          </div>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="hf-feed-empty">
                <div className="hf-empty-icon">
                  <Icon name="video" />
                </div>
                <h3>{jobs.length ? "Keine Treffer für diesen Filter" : "Noch keine Generierungen"}</h3>
                <p>
                  {jobs.length
                    ? "Setze den Suchbegriff oder Statusfilter zurück, um alle gespeicherten Videos zu sehen."
                    : "Wähle links ein Modell (Seedance, Veo, Omni, Kling 4.5, HappyWan oder Muse Video 2) und starte deine erste Szene."}
                </p>
              </div>
            )}
          </section>
          </main>
        </>
      )}

      {workspace === "image" && (
        <main className="hf-main-full">
          <ImageStudio
            models={imageModels}
            promptOptimizer={config.prompt_optimizer}
            pricingFx={config.pricing_fx}
            onAnimateImage={(url, srcPrompt) => void animateImage(url, srcPrompt)}
            onSelectDetails={job => setDetailsJob(job)}
            onSwitchToVideo={() => setWorkspace("video")}
            onOpenSettings={() => setWorkspace("settings")}
          />
        </main>
      )}

      {workspace === "assets" && (
        <main className="hf-main-full">
          <AssetsWorkspace
            references={references}
            selectedAssets={assetRefs}
            onAttachAsset={asset => {
              setAssetRefs(current =>
                current.some(item => item.asset_id === asset.asset_id)
                  ? current.filter(item => item.asset_id !== asset.asset_id)
                  : [...current, asset],
              );
              setWorkspace("video");
            }}
            onRemoveReference={ref => void removeReference(ref)}
            onUseReferenceInVideo={() => setWorkspace("video")}
          />
        </main>
      )}

      {workspace === "settings" && (
        <main className="hf-main-full">
          <SettingsWorkspace user={user} onConfigChanged={onConfigChanged} />
        </main>
      )}

      {/* Subtle compact footer (hidden on full-viewport Image canvas where the floating dock owns the bottom edge) */}
      {workspace !== "image" && (
        <footer className="hf-footer">
          <div className="hf-footer-left">
            <span>AI Studio</span>
            <span className="hf-dot">·</span>
            <span>Version {APP_VERSION}</span>
          </div>
          <nav className="hf-footer-social" aria-label="Social Media">
            {SOCIAL_LINKS.map(link => (
              <a key={link.href} href={link.href} target="_blank" rel="noreferrer">
                {link.label}
              </a>
            ))}
          </nav>
        </footer>
      )}

      {/* Mobile Bottom Tab Bar (PWA / <= 768px) */}
      <nav className="hf-mobile-tabbar" aria-label="Mobile Navigation">
        <button
          type="button"
          className={`hf-mobile-tab ${workspace === "video" ? "active" : ""}`}
          onClick={() => setWorkspace("video")}
        >
          <Icon name="video" />
          <span>Video</span>
        </button>
        <button
          type="button"
          className={`hf-mobile-tab ${workspace === "image" ? "active" : ""}`}
          onClick={() => setWorkspace("image")}
        >
          <Icon name="image" />
          <span>Bild</span>
        </button>
        <button
          type="button"
          className={`hf-mobile-tab ${workspace === "assets" ? "active" : ""}`}
          onClick={() => setWorkspace("assets")}
        >
          <span className="hf-mobile-tab-icon">
            <Icon name="folder" />
            {references.length + assetRefs.length > 0 && (
              <em className="hf-mobile-tab-badge">{references.length + assetRefs.length}</em>
            )}
          </span>
          <span>Assets</span>
        </button>
        <button
          type="button"
          className={`hf-mobile-tab ${workspace === "settings" ? "active" : ""}`}
          onClick={() => setWorkspace("settings")}
        >
          <Icon name="key" />
          <span>Keys</span>
        </button>
      </nav>

      {litellmExport !== null && <LitellmModal yaml={litellmExport} onClose={() => setLitellmExport(null)} />}
      {confirming && (
        <ConfirmModal
          title={isDraftUpgrade ? "1080p Final Cut aus Draft starten?" : "Video-Generierung starten?"}
          capabilities={capabilities}
          specs={
            isDraftUpgrade
              ? [selectedModel?.label || model, "Draft → 1080p", "Final Cut"]
              : [
                selectedModel?.label || model,
                MODE_LABELS[mode] || mode,
                effectiveDuration === -1 ? "Auto-Dauer" : `${effectiveDuration}s`,
                resolution,
                effectiveRatio,
                allKinds.length
                  ? mode === "first_frame" || mode === "first_last"
                    ? `${allKinds.length} ${allKinds.length === 1 ? "Bild" : "Bilder"}`
                    : `${allKinds.length} ${allKinds.length === 1 ? "Referenz" : "Referenzen"}`
                  : "",
              ]
          }
          estimate={videoCostEstimate}
          fx={config.pricing_fx}
          onCancel={() => setConfirming(false)}
          onConfirm={() => void generate()}
        />
      )}
      {detailsJob && (
        <JobDetailsModal
          job={detailsJob}
          config={config}
          modeLabels={MODE_LABELS}
          onClose={() => setDetailsJob(null)}
        />
      )}
    </div>
  );
}

export default App;
