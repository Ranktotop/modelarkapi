import type { ModelPricing, PricingFx, PricingSource } from "./types";

export const DEFAULT_EUR_PER_USD = 0.93;

export type CostBreakdownLine = {
  label: string;
  detail: string;
  usd: number | null;
  maxUsd?: number | null;
};

export type CostEstimate = {
  minUsd: number;
  maxUsd: number;
  isRange: boolean;
  /** True when an input video is attached without a known duration (cost is a lower bound). */
  isLowerBound: boolean;
  breakdown: CostBreakdownLine[];
  caveats: string[];
  source: PricingSource;
  sourceUrl?: string;
  updatedAt?: string | null;
};

export type VideoCostInput = {
  pricing: ModelPricing | null | undefined;
  /** Output duration in seconds, or -1 for "Auto". */
  duration: number;
  /** Allowed min/max seconds when duration is Auto (-1). */
  autoDurationRange?: [number, number];
  resolution: string;
  aspectRatio?: string;
  generateAudio?: boolean;
  audioSupported?: boolean;
  task?: string;
  count?: number;
  isDraftUpgrade?: boolean;
  /** Known durations (in seconds) of attached input/reference videos. */
  inputVideoDurations?: number[];
  /** Count of attached video references whose duration could not be measured (e.g. external URL). */
  unknownVideoInputCount?: number;
  /** Count of attached image references. */
  referenceImageCount?: number;
};

export type ImageCostInput = {
  pricing: ModelPricing | null | undefined;
  resolution?: string;
  quality?: string;
  batchSize?: number;
  referenceImageCount?: number;
};

/** BytePlus Seedance standard pixel dimensions per (resolution, aspectRatio). */
const SEEDANCE_DIMS: Record<string, Record<string, [number, number]>> = {
  "480p": {
    "16:9": [854, 480],
    "9:16": [480, 854],
    "1:1": [640, 640],
    "4:3": [736, 544],
    "3:4": [544, 736],
    "21:9": [960, 416],
    adaptive: [854, 480],
  },
  "720p": {
    "16:9": [1280, 720],
    "9:16": [720, 1280],
    "1:1": [960, 960],
    "4:3": [1112, 834],
    "3:4": [834, 1112],
    "21:9": [1512, 648],
    adaptive: [1280, 720],
  },
  "1080p": {
    "16:9": [1920, 1080],
    "9:16": [1080, 1920],
    "1:1": [1440, 1440],
    "4:3": [1664, 1248],
    "3:4": [1248, 1664],
    "21:9": [2268, 972],
    adaptive: [1920, 1080],
  },
  "4k": {
    "16:9": [3840, 2160],
    "9:16": [2160, 3840],
    "1:1": [2880, 2880],
    "4:3": [3328, 2496],
    "3:4": [2496, 3328],
    "21:9": [4536, 1944],
    adaptive: [3840, 2160],
  },
};

function normRes(raw?: string): string {
  const cleaned = (raw || "").trim().toLowerCase();
  if (!cleaned) return "720p";
  if (cleaned === "2160p" || cleaned === "uhd") return "4k";
  return cleaned;
}

function normImgRes(raw?: string): string {
  const cleaned = (raw || "").trim().toLowerCase();
  if (!cleaned) return "1k";
  if (cleaned.includes("8k")) return "8k";
  if (cleaned.includes("4k")) return "4k";
  if (cleaned.includes("2k")) return "2k";
  if (cleaned.includes("1k")) return "1k";
  // Pixel-size strings like "1024x1024" or "2048x2048"
  const m = cleaned.match(/(\d+)\s*x\s*(\d+)/);
  if (m) {
    const maxDim = Math.max(Number(m[1]), Number(m[2]));
    if (maxDim >= 7000) return "8k";
    if (maxDim >= 3500) return "4k";
    if (maxDim >= 1800) return "2k";
    return "1k";
  }
  return cleaned;
}

function pickRate(map: Record<string, number> | undefined, keys: string[]): number | null {
  if (!map) return null;
  for (const key of keys) {
    const val = map[key];
    if (typeof val === "number" && Number.isFinite(val) && val > 0) return val;
  }
  return null;
}

function roundMoney(value: number): number {
  return Math.round(value * 10000) / 10000;
}

function formatNumberDe(value: number, decimals: number): string {
  return value.toFixed(decimals).replace(".", ",");
}

export function formatUsd(usd: number): string {
  const abs = Math.abs(usd);
  const decimals = abs > 0 && abs < 0.05 ? 3 : 2;
  return `$${formatNumberDe(usd, decimals)}`;
}

export function formatEur(usd: number, fx?: PricingFx | null): string {
  const rate = fx && fx.rate > 0 ? fx.rate : DEFAULT_EUR_PER_USD;
  const eur = usd * rate;
  const abs = Math.abs(eur);
  const decimals = abs > 0 && abs < 0.05 ? 3 : 2;
  return `${formatNumberDe(eur, decimals)} €`;
}

export function formatCostSummary(estimate: CostEstimate, fx?: PricingFx | null): string {
  const prefix = estimate.isLowerBound ? "ab " : "ca. ";
  if (estimate.isRange && Math.abs(estimate.maxUsd - estimate.minUsd) > 0.0005) {
    const usdPart = `${formatUsd(estimate.minUsd)}–${formatUsd(estimate.maxUsd)}`;
    const eurPart = `${formatEur(estimate.minUsd, fx)}–${formatEur(estimate.maxUsd, fx)}`;
    return `${prefix}${usdPart} (${eurPart})`;
  }
  return `${prefix}${formatUsd(estimate.minUsd)} (~${formatEur(estimate.minUsd, fx)})`;
}

export function formatCostCompact(estimate: CostEstimate, fx?: PricingFx | null): string {
  const prefix = estimate.isLowerBound ? "ab " : "~";
  if (estimate.isRange && Math.abs(estimate.maxUsd - estimate.minUsd) > 0.0005) {
    return `${prefix}${formatUsd(estimate.minUsd)}–${formatUsd(estimate.maxUsd)}`;
  }
  return `${prefix}${formatUsd(estimate.minUsd)} · ${formatEur(estimate.minUsd, fx)}`;
}

export function formatModelPickerRate(
  pricing: ModelPricing | null | undefined,
  fx?: PricingFx | null,
): { chip: string; title: string } | null {
  if (!pricing || typeof pricing.base_rate !== "number" || pricing.base_rate <= 0) {
    return null;
  }
  const unitSuffix =
    pricing.unit === "image" ? "/Bild" : pricing.unit === "request" ? "/Aufruf" : "/s";
  const usd = formatUsd(pricing.base_rate);
  const eur = formatEur(pricing.base_rate, fx);
  const basis = pricing.base_label ? ` (${pricing.base_label})` : "";
  const sourceText = sourceBadgeLabel(pricing.source);
  return {
    chip: `~${usd}${unitSuffix}`,
    title: `Richtpreis: ~${usd}${unitSuffix} (~${eur}${unitSuffix})${basis} · Quelle: ${sourceText}`,
  };
}

export function sourceBadgeLabel(source?: PricingSource | string): string {
  if (source === "live_api") return "Live-API";
  if (source === "live_docs") return "Anbieter-Doku";
  return "Richtpreis";
}

export function estimateVideoCost(input: VideoCostInput): CostEstimate | null {
  const pricing = input.pricing;
  if (!pricing) return null;

  const count = Math.max(1, Math.round(input.count ?? 1));
  const res = normRes(input.resolution);
  const ratio = (input.aspectRatio || "16:9").trim().toLowerCase();
  const knownInputDurations = (input.inputVideoDurations || []).filter(
    d => Number.isFinite(d) && d > 0,
  );
  const knownInputSeconds = knownInputDurations.reduce((sum, d) => sum + d, 0);
  const unknownInputCount = Math.max(0, input.unknownVideoInputCount ?? 0);
  const hasVideoInput = knownInputDurations.length > 0 || unknownInputCount > 0;
  const isAuto = input.duration < 0;
  const [minDur, maxDur] = isAuto
    ? input.autoDurationRange && input.autoDurationRange[0] > 0 && input.autoDurationRange[1] >= input.autoDurationRange[0]
      ? input.autoDurationRange
      : [4, 10]
    : [Math.max(1, input.duration || 5), Math.max(1, input.duration || 5)];

  const caveats: string[] = [];
  if (pricing.notes) caveats.push(pricing.notes);

  // 1. Per-request tools (Kling Effects, V2A, Commerce)
  if (pricing.billing_mode === "per_request") {
    const taskRate =
      input.task && pricing.task_request_rates?.[input.task]
        ? pricing.task_request_rates[input.task]
        : pricing.request_rate ?? pricing.base_rate;
    if (!taskRate || taskRate <= 0) return null;
    const total = roundMoney(taskRate * count);
    const breakdown: CostBreakdownLine[] = [
      {
        label: count > 1 ? `Aufrufe (${count}×)` : "Pauschalpreis pro Aufruf",
        detail: `${count} × ${formatUsd(taskRate)}`,
        usd: total,
      },
    ];
    return {
      minUsd: total,
      maxUsd: total,
      isRange: false,
      isLowerBound: false,
      breakdown,
      caveats,
      source: pricing.source,
      sourceUrl: pricing.source_url,
      updatedAt: pricing.updated_at,
    };
  }

  // 2. BytePlus Seedance pixel-token billing
  if (pricing.billing_mode === "video_tokens") {
    const table =
      hasVideoInput && pricing.token_rates_per_1m_with_video && Object.keys(pricing.token_rates_per_1m_with_video).length > 0
        ? pricing.token_rates_per_1m_with_video
        : pricing.token_rates_per_1m;
    const ratePer1M = pickRate(table, [res, "720p", "480p", "1080p"]);
    if (ratePer1M === null) return null;

    const dimsForRes = SEEDANCE_DIMS[res] || SEEDANCE_DIMS["720p"];
    const [w, h] = dimsForRes[ratio] || dimsForRes["16:9"];
    const fps = pricing.fps || 24;
    const tokensPerSec = (w * h * fps) / 1024;
    const usdPerSec = (tokensPerSec * ratePer1M) / 1_000_000;

    const outMin = roundMoney(minDur * usdPerSec * count);
    const outMax = roundMoney(maxDur * usdPerSec * count);
    const inCost = roundMoney(knownInputSeconds * usdPerSec * count);
    const breakdown: CostBreakdownLine[] = [
      {
        label: `Output (${res} · ${ratio === "adaptive" ? "16:9-Basis" : ratio})`,
        detail: isAuto
          ? `Auto (${minDur}–${maxDur}s) × ${formatUsd(usdPerSec)}/s${count > 1 ? ` × ${count}` : ""}`
          : `${minDur}s × ${formatUsd(usdPerSec)}/s${count > 1 ? ` × ${count}` : ""}`,
        usd: outMin,
        maxUsd: isAuto ? outMax : undefined,
      },
    ];
    if (knownInputSeconds > 0) {
      breakdown.push({
        label: "Video-Referenz (Input-Tokens)",
        detail: `${formatNumberDe(knownInputSeconds, 1)}s × ${formatUsd(usdPerSec)}/s (${formatUsd(ratePer1M)}/1M Tok.)`,
        usd: inCost,
      });
    }
    const isLowerBound = unknownInputCount > 0;
    if (isLowerBound) {
      caveats.push(
        `Video-Referenz ohne bekannte Dauer: + ${formatUsd(usdPerSec)}/s je Input-Videosekunde`,
      );
    }
    if (ratio === "adaptive") {
      caveats.push("Seitenverhältnis „adaptive“ geschätzt auf 16:9-Basis");
    }
    return {
      minUsd: roundMoney(outMin + inCost),
      maxUsd: roundMoney(outMax + inCost),
      isRange: isAuto && maxDur > minDur,
      isLowerBound,
      breakdown,
      caveats,
      source: pricing.source,
      sourceUrl: pricing.source_url,
      updatedAt: pricing.updated_at,
    };
  }

  // 3. Separate Input/Output video seconds (Alibaba HappyWan, Meta Muse Video 2)
  if (pricing.billing_mode === "video_io_seconds") {
    const outRate = pickRate(pricing.output_rates, [res, "default", "720p"]);
    if (outRate === null) return null;
    const inRate = pickRate(pricing.input_video_rates, [res, "default", "720p"]) ?? outRate;

    const outMin = roundMoney(minDur * outRate * count);
    const outMax = roundMoney(maxDur * outRate * count);
    const inCost = roundMoney(knownInputSeconds * inRate * count);
    const breakdown: CostBreakdownLine[] = [
      {
        label: `Video-Output (${res})`,
        detail: isAuto
          ? `Auto (${minDur}–${maxDur}s) × ${formatUsd(outRate)}/s${count > 1 ? ` × ${count}` : ""}`
          : `${minDur}s × ${formatUsd(outRate)}/s${count > 1 ? ` × ${count}` : ""}`,
        usd: outMin,
        maxUsd: isAuto ? outMax : undefined,
      },
    ];
    if (knownInputSeconds > 0) {
      breakdown.push({
        label: `Video-Input (${res})`,
        detail: `${formatNumberDe(knownInputSeconds, 1)}s × ${formatUsd(inRate)}/s${count > 1 ? ` × ${count}` : ""}`,
        usd: inCost,
      });
    }
    const isLowerBound = unknownInputCount > 0;
    if (isLowerBound) {
      caveats.push(
        `Video-Referenz ohne bekannte Dauer: + ${formatUsd(inRate)}/s je Input-Videosekunde`,
      );
    }
    return {
      minUsd: roundMoney(outMin + inCost),
      maxUsd: roundMoney(outMax + inCost),
      isRange: isAuto && maxDur > minDur,
      isLowerBound,
      breakdown,
      caveats,
      source: pricing.source,
      sourceUrl: pricing.source_url,
      updatedAt: pricing.updated_at,
    };
  }

  // 4. Per-second matrix (Kling, Veo 3.1, Gemini Omni)
  const keys: string[] = [];
  if (input.isDraftUpgrade) {
    keys.push(`${res}:draft_upgrade`, "1080p:draft_upgrade");
  }
  if (input.task === "motion_control") {
    keys.push(`${res}:motion_control`);
  }
  if (hasVideoInput) {
    keys.push(`${res}:video_input`);
  }
  if (input.audioSupported) {
    keys.push(`${res}:${input.generateAudio ? "audio" : "no_audio"}`);
  }
  keys.push(res, "default");

  const rate = pickRate(pricing.rates, keys) ?? pricing.base_rate ?? null;
  if (rate === null || rate <= 0) return null;

  let billMinSec = minDur;
  let billMaxSec = maxDur;
  let isLowerBound = false;

  // Kling 4.0 style total duration billing when input video is provided
  if (pricing.video_input_billing === "kling_4_total" && hasVideoInput) {
    if (knownInputSeconds > 0) {
      billMinSec = knownInputSeconds <= minDur ? minDur * 2 : knownInputSeconds + minDur;
      billMaxSec = knownInputSeconds <= maxDur ? maxDur * 2 : knownInputSeconds + maxDur;
    } else {
      billMinSec = minDur * 2;
      billMaxSec = maxDur * 2;
      isLowerBound = true;
      caveats.push("Input-Videodauer unbekannt (Mindest-Faktor 2× Ausgabedauer angesetzt)");
    }
  }

  const totalMin = roundMoney(billMinSec * rate * count);
  const totalMax = roundMoney(billMaxSec * rate * count);

  const qualifiers: string[] = [res];
  if (input.isDraftUpgrade) qualifiers.push("Draft → 1080p");
  else if (input.task === "motion_control") qualifiers.push("Bewegung");
  else if (hasVideoInput && pricing.video_input_billing === "rate_tier") qualifiers.push("mit Video-Ref");
  else if (input.audioSupported) qualifiers.push(input.generateAudio ? "Audio" : "Stumm");

  const breakdown: CostBreakdownLine[] = [
    {
      label: `Video (${qualifiers.join(" · ")})`,
      detail: isAuto
        ? `Auto (${billMinSec}–${billMaxSec}s) × ${formatUsd(rate)}/s${count > 1 ? ` × ${count}` : ""}`
        : `${formatNumberDe(billMinSec, billMinSec % 1 === 0 ? 0 : 1)}s × ${formatUsd(rate)}/s${count > 1 ? ` × ${count}` : ""}`,
      usd: totalMin,
      maxUsd: isAuto ? totalMax : undefined,
    },
  ];

  return {
    minUsd: totalMin,
    maxUsd: totalMax,
    isRange: isAuto && billMaxSec > billMinSec,
    isLowerBound,
    breakdown,
    caveats,
    source: pricing.source,
    sourceUrl: pricing.source_url,
    updatedAt: pricing.updated_at,
  };
}

export function estimateImageCost(input: ImageCostInput): CostEstimate | null {
  const pricing = input.pricing;
  if (!pricing) return null;

  const batchSize = Math.max(1, Math.round(input.batchSize ?? 1));
  const res = normImgRes(input.resolution);
  const quality = (input.quality || "").trim().toLowerCase();
  const refCount = Math.max(0, Math.round(input.referenceImageCount ?? 0));

  const keys: string[] = [];
  if (quality && quality !== "auto") {
    keys.push(`${res}:${quality}`, quality);
  }
  keys.push(res, "default");

  const unitRate = pickRate(pricing.image_rates, keys) ?? pricing.base_rate ?? null;
  if (unitRate === null || unitRate <= 0) return null;

  const outTotal = roundMoney(unitRate * batchSize);
  const freeInputs = Math.max(0, pricing.free_input_images ?? 0);
  const billableRefs = Math.max(0, refCount - freeInputs);
  const inputRate = pricing.input_image_rate ?? 0;
  const refTotal = inputRate > 0 && billableRefs > 0 ? roundMoney(billableRefs * inputRate) : 0;

  const qualifiers: string[] = [];
  if (input.resolution) qualifiers.push(input.resolution.toUpperCase());
  if (quality && quality !== "auto") qualifiers.push(quality);

  const breakdown: CostBreakdownLine[] = [
    {
      label: `Bild-Output${qualifiers.length ? ` (${qualifiers.join(" · ")})` : ""}`,
      detail: `${batchSize} × ${formatUsd(unitRate)}`,
      usd: outTotal,
    },
  ];
  if (refTotal > 0) {
    breakdown.push({
      label: `Referenzbilder (${billableRefs}${freeInputs > 0 ? ` kostenpflichtig` : ""})`,
      detail: `${billableRefs} × ${formatUsd(inputRate)}`,
      usd: refTotal,
    });
  }

  const caveats: string[] = [];
  if (pricing.notes) caveats.push(pricing.notes);
  if (quality === "auto") {
    caveats.push("Qualität „auto“ geschätzt auf Standard-/Medium-Stufe");
  }

  const total = roundMoney(outTotal + refTotal);
  return {
    minUsd: total,
    maxUsd: total,
    isRange: false,
    isLowerBound: false,
    breakdown,
    caveats,
    source: pricing.source,
    sourceUrl: pricing.source_url,
    updatedAt: pricing.updated_at,
  };
}

/** Read a local video File's duration in seconds using an in-memory HTMLVideoElement. */
export function readVideoFileDuration(file: File): Promise<number | undefined> {
  if (typeof document === "undefined" || typeof URL === "undefined" || !file.type.startsWith("video/")) {
    return Promise.resolve(undefined);
  }
  return new Promise(resolve => {
    const url = URL.createObjectURL(file);
    const video = document.createElement("video");
    let settled = false;
    const finish = (val: number | undefined) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      URL.revokeObjectURL(url);
      video.removeAttribute("src");
      video.load();
      resolve(val);
    };
    const timer = window.setTimeout(() => finish(undefined), 3000);
    video.preload = "metadata";
    video.muted = true;
    video.onloadedmetadata = () => {
      const dur = video.duration;
      finish(Number.isFinite(dur) && dur > 0 ? Math.round(dur * 10) / 10 : undefined);
    };
    video.onerror = () => finish(undefined);
    video.src = url;
  });
}
