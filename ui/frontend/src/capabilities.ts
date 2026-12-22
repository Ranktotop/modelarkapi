// Reads a model's capability document (SPEC section 13). v2 documents decide
// everything; v1-only documents from older proxies keep the previous rules.
import type { Job, MediaKind, ModelCapabilities, OutputModality, StudioModel } from "./types";

export const MODE_TASKS: Record<string, string> = {
  text: "text_to_video",
  first_frame: "image_to_video",
  first_last: "first_last_frame",
  multimodal: "reference_to_video",
  edit: "edit",
  extend: "extend",
  stitch: "stitch",
  text_to_image: "text_to_image",
  image_to_image: "image_to_image",
  reference_to_image: "reference_to_image",
};

const PROVIDER_LABELS: Record<string, string> = {
  modelark: "BytePlus ModelArk",
  google: "Google",
  kling: "Kling",
  alibaba: "Alibaba Cloud",
  meta: "Meta",
  openai: "OpenAI",
  fal: "fal.ai",
};

const ROUTE_LABELS: Record<string, string> = {
  auto: "Auto",
  direct: "Direkt",
  fal: "fal.ai",
};

export function routeLabel(route: string): string {
  return ROUTE_LABELS[route] ?? route;
}

function isFalJobId(id: string): boolean {
  if (!id) return false;
  if (id.startsWith("vid-fal-") || id.startsWith("img-fal-")) return true;
  if (id.startsWith("video_") && typeof atob === "function") {
    try {
      const raw = atob(id.slice("video_".length));
      return raw.includes("video_id:vid-fal-");
    } catch {
      return false;
    }
  }
  return false;
}

export function jobSourceRoute(job: Job): {
  route: string;
  label: string;
  fallbackFrom?: string;
} {
  const providerObj = job.provider;
  const meta = providerObj?.metadata;
  const fallbackFrom =
    meta && typeof meta.fallback_from === "string" && meta.fallback_from
      ? meta.fallback_from
      : undefined;
  const explicit =
    (typeof providerObj?.route === "string" && providerObj.route)
    || (providerObj?.provider === "fal" ? "fal" : "")
    || (isFalJobId(job.id) ? "fal" : "")
    || (typeof job.request?.route === "string" && job.request.route !== "auto" ? job.request.route : "");
  const route = explicit || "direct";
  const label = route === "fal" ? "fal.ai" : route === "direct" ? "direct" : route;
  return { route, label, fallbackFrom };
}

export function effectiveCapabilities(
  model: StudioModel | undefined,
  route?: string | null,
): ModelCapabilities | undefined {
  if (!model) return undefined;
  const activeRoute = route && route !== "auto" ? route : model.routing?.default_route;
  if (activeRoute && model.routing?.routes?.[activeRoute]?.capabilities) {
    return model.routing.routes[activeRoute].capabilities;
  }
  return model.capabilities;
}

const V1_PARAMETERS: Record<string, keyof ModelCapabilities> = {
  seconds: "durations",
  resolution: "resolutions",
  aspect_ratio: "ratios",
  output_format: "output_formats",
};

const V1_DEFAULTS: Record<string, "duration" | "resolution" | "ratio"> = {
  seconds: "duration",
  resolution: "resolution",
  aspect_ratio: "ratio",
};

// The studio keeps "automatic duration" as -1, the v2 document says "auto".
function toUi(value: string | number): string | number {
  return value === "auto" ? -1 : value;
}

export function providerOf(caps: ModelCapabilities | undefined): string {
  return caps?.provider ?? "modelark";
}

export function providerLabel(caps: ModelCapabilities | undefined): string {
  const provider = providerOf(caps);
  return PROVIDER_LABELS[provider] ?? provider;
}

// Who bills a generation; Google bills either the Gemini API key or the Cloud project.
export function billingParty(caps: ModelCapabilities | undefined, route?: string | null): string {
  if (route === "fal" || caps?.backend === "fal") return "fal.ai (Gateway)";
  const provider = providerOf(caps);
  if (provider === "modelark") return "BytePlus";
  if (provider === "google") return caps?.backend === "vertex" ? "Google Cloud (Vertex AI)" : "Google (Gemini API)";
  return providerLabel(caps);
}

export function modeUnavailable(caps: ModelCapabilities | undefined, mode: string): string | null {
  if (!caps) return null;
  if (caps.tasks) {
    return caps.tasks[MODE_TASKS[mode] ?? mode] ? null : "Dieses Modell unterstützt diesen Workflow nicht.";
  }
  const allowed = caps.reference_limits ?? { image: 0, video: 0, audio: 0 };
  if (mode === "first_last" && !caps.supports_last_frame_role) return "Dieses Modell unterstützt kein Endframe.";
  if (mode === "multimodal" && !allowed.image && !allowed.video && !allowed.audio) return "Dieses Modell unterstützt keine Referenzen.";
  if ((mode === "edit" || mode === "extend" || mode === "stitch") && !allowed.video) return "Dieses Modell unterstützt keine Videoreferenzen.";
  return null;
}

function parameterSpec(caps: ModelCapabilities, task: string, name: string) {
  return caps.tasks?.[task]?.parameters?.[name] ?? caps.parameters?.[name];
}

// Constraints that depend on the task alone and narrow `name`.
function taskConstraints(caps: ModelCapabilities, task: string, name: string) {
  return (caps.constraints ?? []).filter(constraint => {
    const conditions = Object.keys(constraint.if);
    return conditions.length > 0
      && conditions.every(key => key === "task")
      && constraint.if.task.includes(task)
      && Boolean(constraint.then[name]);
  });
}

export function parameterValues(caps: ModelCapabilities | undefined, task: string, name: string): (string | number)[] {
  if (!caps) return [];
  if (caps.parameters) {
    let values = parameterSpec(caps, task, name)?.values ?? [];
    for (const constraint of taskConstraints(caps, task, name)) {
      values = values.filter(value => constraint.then[name].includes(value));
    }
    return values.map(toUi);
  }
  const v1 = V1_PARAMETERS[name];
  return v1 ? [...((caps[v1] as (string | number)[] | undefined) ?? [])] : [];
}

export function parameterDefault(caps: ModelCapabilities | undefined, task: string, name: string): string | number | undefined {
  if (!caps) return undefined;
  if (caps.parameters) {
    const value = parameterSpec(caps, task, name)?.default;
    return typeof value === "boolean" || value === undefined ? undefined : toUi(value);
  }
  const key = V1_DEFAULTS[name];
  return key ? caps.defaults?.[key] : undefined;
}

export function lockedValue(
  caps: ModelCapabilities | undefined,
  task: string,
  name: string,
): { value: string | number; message: string } | null {
  if (!caps) return null;
  if (caps.constraints) {
    const constraint = taskConstraints(caps, task, name).find(item => item.then[name].length === 1);
    return constraint ? { value: toUi(constraint.then[name][0]), message: constraint.message } : null;
  }
  const taskTypes = caps.task_types ?? [];
  const frameTask = task === "image_to_video" || task === "first_last_frame";
  if (name === "aspect_ratio" && ((frameTask && caps.adaptive_ratio_for_frames) || ((task === "edit" || task === "extend") && taskTypes.includes(task)))) {
    return { value: "adaptive", message: "Das Seitenverhältnis folgt dem Eingabematerial." };
  }
  if (name === "seconds" && task === "edit" && taskTypes.includes("edit")) {
    return { value: -1, message: "Die Dauer folgt dem bearbeiteten Video." };
  }
  return null;
}

export function referenceLimit(caps: ModelCapabilities | undefined, task: string, kind: MediaKind): number {
  if (!caps) return 0;
  if (!caps.tasks) return caps.reference_limits?.[kind] ?? 0;
  const spec = caps.tasks[task];
  if (!spec) return 0;
  let limit = (spec.references ?? [])
    .filter(slot => slot.types.includes(kind))
    .reduce((total, slot) => total + slot.max, 0);
  for (const group of spec.limits ?? []) {
    if (!group.if && group.types.length === 1 && group.types[0] === kind) limit = Math.min(limit, group.max);
  }
  return limit;
}

const ALL_MEDIA_KINDS: MediaKind[] = ["image", "video", "audio"];

const DEFAULT_KIND_ACCEPT: Record<MediaKind, string> = {
  image: "image/png,image/jpeg,image/gif,image/webp",
  video: "video/mp4,video/quicktime",
  audio: "audio/mpeg,audio/wav,audio/ogg,audio/flac,audio/mp4",
};

const KIND_LABELS_DE: Record<MediaKind, string> = {
  image: "Bild",
  video: "Video",
  audio: "Audio",
};

const TEXT_AUTOSWITCH_TASKS = ["reference_to_video", "image_to_video", "first_last_frame"];

/**
 * Return uploadable media kinds allowed for the active task, or—when in
 * `text_to_video` where dropping a file auto-switches into a reference mode—
 * the union of kinds supported by the model's quick-reference tasks.
 */
export function allowedReferenceKinds(
  caps: ModelCapabilities | undefined,
  task: string,
): MediaKind[] {
  if (!caps) return [];
  if (task !== "text_to_video") {
    return ALL_MEDIA_KINDS.filter(kind => referenceLimit(caps, task, kind) > 0);
  }
  if (!caps.tasks) {
    return ALL_MEDIA_KINDS.filter(kind => (caps.reference_limits?.[kind] ?? 0) > 0);
  }
  const quickTasks = TEXT_AUTOSWITCH_TASKS.filter(t => Boolean(caps.tasks?.[t]));
  const tasksToCheck = quickTasks.length > 0 ? quickTasks : Object.keys(caps.tasks);
  return ALL_MEDIA_KINDS.filter(kind =>
    tasksToCheck.some(t => referenceLimit(caps, t, kind) > 0),
  );
}

/** Return the `<input accept>` MIME list tailored to the allowed media kinds. */
export function referenceAcceptAttr(
  caps: ModelCapabilities | undefined,
  task: string,
  kinds: MediaKind[] = allowedReferenceKinds(caps, task),
): string {
  if (!kinds.length) return "";
  const slotFormats = new Set<string>();
  const tasksToInspect =
    task !== "text_to_video"
      ? [task]
      : TEXT_AUTOSWITCH_TASKS.filter(t => Boolean(caps?.tasks?.[t]));
  for (const t of tasksToInspect) {
    for (const slot of caps?.tasks?.[t]?.references ?? []) {
      if (!slot.types.some(type => kinds.includes(type as MediaKind))) continue;
      for (const fmt of slot.formats ?? []) {
        const prefix = fmt.split("/", 1)[0];
        if (kinds.includes(prefix as MediaKind)) slotFormats.add(fmt);
      }
    }
  }
  if (slotFormats.size > 0) return Array.from(slotFormats).join(",");
  return kinds.map(kind => DEFAULT_KIND_ACCEPT[kind]).join(",");
}

/** Whether the model supports a dedicated free-reference mode (`reference_to_video`). */
export function supportsFreeReferences(caps: ModelCapabilities | undefined): boolean {
  if (!caps) return false;
  if (caps.tasks) return Boolean(caps.tasks.reference_to_video);
  const limits = caps.reference_limits;
  if (!limits) return false;
  const anyRef = (limits.image ?? 0) > 0 || (limits.video ?? 0) > 0 || (limits.audio ?? 0) > 0;
  return anyRef && !caps.supports_frames;
}

/** Localized heading for the media upload section matching the active mode & model. */
export function referenceSectionTitle(
  caps: ModelCapabilities | undefined,
  mode: string,
  task: string,
): string {
  const kinds = allowedReferenceKinds(caps, task);
  if (mode === "first_frame") return "Startbild";
  if (mode === "first_last") return "Start- & Endbild";
  if (mode === "multimodal") return "Referenzen";
  if (mode === "edit") return kinds.includes("image") ? "Ausgangsvideo & Referenzen" : "Ausgangsvideo";
  if (mode === "extend") return "Video zum Verlängern";
  if (mode === "stitch") return "Videos zum Verbinden";
  if (mode === "motion_control") return "Figur & Bewegungsvideo";
  if (mode === "lip_sync") return "Video & Audio";
  if (mode === "avatar") return "Porträt & Audio";
  if (mode === "video_to_audio") return "Quellvideo";
  if (mode === "effect") return "Eingabebild";
  if (mode === "multi_element_edit") return "Ausgangsvideo & Elemente";
  if (mode === "multi_shot") return "Startbild (optional)";
  if (mode.startsWith("commerce_")) return "Produkt- & Model-Medien";
  if (mode === "text") {
    if (supportsFreeReferences(caps)) return "Referenzen";
    if (caps?.tasks?.first_last_frame || caps?.supports_last_frame_role) return "Start- / Endbild";
    if (caps?.tasks?.image_to_video || caps?.supports_frames) return "Startbild";
  }
  return "Eingabemedien";
}

/** Return the localized dropzone title adapted to the active mode and model capabilities. */
export function referenceDropzoneLabel(
  caps: ModelCapabilities | undefined,
  mode: string,
  task: string,
): string {
  const kinds = allowedReferenceKinds(caps, task);
  if (!kinds.length) return "Keine Eingabemedien unterstützt";
  if (mode === "first_frame" && kinds.length === 1 && kinds[0] === "image") {
    return "Startbild ablegen";
  }
  if (mode === "first_last" && kinds.length === 1 && kinds[0] === "image") {
    return "Start- & Endbild ablegen";
  }
  if (mode === "multimodal" && kinds.length === 1 && kinds[0] === "image") {
    return "Referenzbild ablegen";
  }
  if (mode === "text" && kinds.length === 1 && kinds[0] === "image") {
    if (supportsFreeReferences(caps)) return "Referenzbild ablegen";
    if (caps?.tasks?.first_last_frame || caps?.supports_last_frame_role) {
      return "Start- oder Endbild ablegen";
    }
    if (caps?.tasks?.image_to_video || caps?.supports_frames) {
      return "Startbild ablegen";
    }
  }
  return `${kinds.map(kind => KIND_LABELS_DE[kind]).join(" · ")} ablegen`;
}

/** Return the clarifying sub-caption under the dropzone title so users never confuse start frames with free references. */
export function referenceDropzoneHint(
  caps: ModelCapabilities | undefined,
  mode: string,
  task: string,
): string {
  const kinds = allowedReferenceKinds(caps, task);
  if (!kinds.length) return "";
  if (mode === "first_frame") return "Wird als erstes Frame des Videos genutzt";
  if (mode === "first_last") return "1. Bild = Startframe · 2. Bild = Endframe";
  if (mode === "multimodal") return "Freie Referenzen für Motiv, Stil oder Szene";
  if (mode === "text") {
    if (supportsFreeReferences(caps)) {
      return "Klicken oder hineinziehen · wechselt zu Referenzen";
    }
    if (caps?.tasks?.first_last_frame || caps?.supports_last_frame_role) {
      return "Kein freier Referenz-Modus · 1. Bild = Startframe, 2. = Endframe";
    }
    if (caps?.tasks?.image_to_video || caps?.supports_frames) {
      return "Kein freier Referenz-Modus · Bild wird als Startframe genutzt";
    }
  }
  return "Klicken oder hineinziehen";
}

/** Whether the file picker should allow selecting multiple files at once. */
export function referenceAllowsMultiple(
  caps: ModelCapabilities | undefined,
  task: string,
): boolean {
  if (!caps) return true;
  if (task === "text_to_video") {
    const quickTasks = TEXT_AUTOSWITCH_TASKS.filter(t => Boolean(caps.tasks?.[t]));
    const tasksToCheck = quickTasks.length > 0 ? quickTasks : Object.keys(caps.tasks ?? {});
    if (!tasksToCheck.length) return true;
    return tasksToCheck.some(t => referenceAllowsMultiple(caps, t));
  }
  const total = ALL_MEDIA_KINDS.reduce((sum, kind) => sum + referenceLimit(caps, task, kind), 0);
  return total > 1;
}

export function feature(caps: ModelCapabilities | undefined, name: string): boolean {
  if (!caps) return false;
  if (name === "generate_audio") return caps.parameters ? "generate_audio" in caps.parameters : true;
  if (!caps.features) return true;
  return Boolean(caps.features[name]);
}

// Provider-native request fields (e.g. Seedance priority); older documents
// have no list, so every field stays allowed there.
export function nativeField(caps: ModelCapabilities | undefined, name: string): boolean {
  if (!caps) return false;
  return caps.native_fields ? caps.native_fields.includes(name) : true;
}

export function groupModels<T extends { capabilities: ModelCapabilities }>(models: T[]): { provider: string; label: string; models: T[] }[] {
  const order = Object.keys(PROVIDER_LABELS);
  const groups = new Map<string, T[]>();
  for (const model of models) {
    const provider = providerOf(model.capabilities);
    groups.set(provider, [...(groups.get(provider) ?? []), model]);
  }
  return [...groups.entries()]
    .sort(([left], [right]) => (order.indexOf(left) + 1 || 99) - (order.indexOf(right) + 1 || 99))
    .map(([provider, items]) => ({ provider, label: PROVIDER_LABELS[provider] ?? provider, models: items }));
}

// How a finished job is continued: Seedance reuses the last frame, Veo
// extends the video itself. v1 documents only know the last-frame way.
export function continuationOf(caps: ModelCapabilities | undefined): string {
  if (!caps) return "none";
  return caps.continuation ?? "last_frame";
}

export function extendsVideos(caps: ModelCapabilities | undefined): boolean {
  const continuation = continuationOf(caps);
  return continuation === "video_extension" || continuation === "multi_turn";
}

export function rolesFor(caps: ModelCapabilities | undefined, task: string, kind: string): string[] {
  const slots = caps?.tasks?.[task]?.references ?? [];
  return slots.filter(slot => slot.types.includes(kind)).map(slot => slot.role);
}

export function promptRequired(caps: ModelCapabilities | undefined, task: string): boolean {
  const spec = caps?.tasks?.[task];
  if (spec?.prompt_required !== undefined) return spec.prompt_required;
  return caps?.prompt?.required ?? true;
}

export function parameterRange(caps: ModelCapabilities | undefined, task: string, name: string): { min: number; max: number } | null {
  if (!caps?.parameters) return null;
  const spec = parameterSpec(caps, task, name);
  return spec && spec.min !== undefined && spec.max !== undefined ? { min: spec.min, max: spec.max } : null;
}

export function hasParameter(caps: ModelCapabilities | undefined, task: string, name: string): boolean {
  if (!caps) return false;
  if (!caps.parameters) return name in V1_PARAMETERS;
  return Boolean(parameterSpec(caps, task, name));
}

// v2 documents list only what the model can do; v1 documents keep every
// mode visible so the previous "disabled with reason" behaviour stays.
export function availableModes<T extends { id: string }>(caps: ModelCapabilities | undefined, modes: readonly T[]): T[] {
  if (!caps?.tasks) return [...modes];
  return modes.filter(mode => Boolean(caps.tasks?.[MODE_TASKS[mode.id] ?? mode.id]));
}

export type ResultOutput = { index: number; variants?: string[] };

export function resultVariants(outputs: ResultOutput[] | undefined): { output: number; variant: string }[] {
  if (!outputs?.length) return [{ output: 0, variant: "video" }];
  return outputs.flatMap(output => (output.variants ?? ["video"]).map(variant => ({ output: output.index, variant })));
}

/** Modalities a model can output; v1 documents without `outputs.types` produce video. */
export function modelModalities(caps: ModelCapabilities | undefined): OutputModality[] {
  const raw = caps?.outputs?.types;
  if (!raw?.length) return ["video"];
  const modalities: OutputModality[] = [];
  if (raw.includes("video")) modalities.push("video");
  if (raw.includes("image")) modalities.push("image");
  return modalities.length ? modalities : ["video"];
}

export function supportsModality(caps: ModelCapabilities | undefined, modality: OutputModality): boolean {
  return modelModalities(caps).includes(modality);
}

export function filterModelsByModality<T extends { capabilities: ModelCapabilities }>(
  models: T[],
  modality: OutputModality,
): T[] {
  return models.filter(model => supportsModality(model.capabilities, modality));
}

export type ModelSummaryBadges = {
  status: string[];
  specs: string[];
};

/** Compact status & capability chips shown in the Higgsfield-style model picker. */
export function modelSummaryBadges(caps: ModelCapabilities | undefined): ModelSummaryBadges {
  const status: string[] = [];
  const specs: string[] = [];
  if (!caps) return { status, specs };
  if (caps.launch_stage === "preview" || caps.launch_stage === "beta") status.push("PREVIEW");
  if (caps.features?.draft) status.push("DRAFT");

  const resolutions = parameterValues(caps, "text_to_video", "resolution").map(String);
  const allRes = resolutions.length ? resolutions : (caps.resolutions ?? []);
  const lowerRes = allRes.map(r => r.toLowerCase());
  if (lowerRes.includes("4k")) specs.push("4K");
  else if (lowerRes.includes("2k")) specs.push("2K");
  else if (lowerRes.includes("1080p")) specs.push("1080p");
  else if (lowerRes.includes("720p")) specs.push("720p");

  const durations = parameterValues(caps, "text_to_video", "seconds")
    .map(Number)
    .filter(value => Number.isFinite(value) && value > 0);
  if (durations.length >= 2) {
    const min = Math.min(...durations);
    const max = Math.max(...durations);
    specs.push(`${min}s–${max}s`);
  } else if (durations.length === 1) {
    specs.push(`${durations[0]}s`);
  }

  if (caps.tasks?.edit) specs.push("Edit");
  if (caps.tasks?.extend) specs.push("Extend");
  if (caps.tasks?.reference_to_video) specs.push("Ref");
  if (feature(caps, "generate_audio")) specs.push("Audio");
  return { status, specs };
}

/** True when a completed 480p draft job can be upgraded to 1080p via draft_task_id. */
export function canUpgradeDraft(caps: ModelCapabilities | undefined, job: Job | undefined): boolean {
  if (!caps || !job || job.provider.status !== "completed") return false;
  if (!caps.features?.draft || !nativeField(caps, "draft_task_id")) return false;
  if (job.request?.draft_task_id) return false;
  return String(job.request?.resolution || "") === "480p";
}
