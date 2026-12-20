import assert from "node:assert/strict";
import test from "node:test";

import {
  estimateImageCost,
  estimateVideoCost,
  formatCostCompact,
  formatCostSummary,
  formatModelPickerRate,
} from "../.test-build/pricing.js";

const FX = { base: "USD", target: "EUR", rate: 0.92, source: "live_ecb" };

test("Seedance video_tokens calculates exact resolution, aspect ratio, and video input costs", () => {
  const seedance25 = {
    unit: "second",
    billing_mode: "video_tokens",
    currency: "USD",
    base_rate: 0.231,
    fps: 24,
    token_rates_per_1m: { "480p": 10.7, "720p": 10.7, "1080p": 11.7 },
    token_rates_per_1m_with_video: { "480p": 6.4, "720p": 6.4, "1080p": 7.0 },
    source: "live_docs",
  };

  // 720p 16:9 5s without video input: 1280*720*24*5/1024 = 108,000 tok * $10.70/1M = $1.1556
  const est720 = estimateVideoCost({
    pricing: seedance25,
    duration: 5,
    resolution: "720p",
    aspectRatio: "16:9",
  });
  assert.ok(est720);
  assert.ok(Math.abs(est720.minUsd - 1.1556) < 0.002, `got ${est720.minUsd}`);
  assert.equal(est720.isLowerBound, false);

  // 1080p 16:9 5s without video input: 1920*1080*24*5/1024 = 243,000 tok * $11.70/1M = $2.8431
  const est1080 = estimateVideoCost({
    pricing: seedance25,
    duration: 5,
    resolution: "1080p",
    aspectRatio: "16:9",
  });
  assert.ok(est1080);
  assert.ok(Math.abs(est1080.minUsd - 2.8431) < 0.002, `got ${est1080.minUsd}`);

  // 720p 5s output + 4s known video reference -> uses lower with-video token rate ($6.40/1M) on (5+4)s!
  const estWithVideo = estimateVideoCost({
    pricing: seedance25,
    duration: 5,
    resolution: "720p",
    aspectRatio: "16:9",
    inputVideoDurations: [4],
  });
  assert.ok(estWithVideo);
  // (5+4) * 21600 * 6.40 / 1M = 1.24416
  assert.ok(Math.abs(estWithVideo.minUsd - 1.2442) < 0.002, `got ${estWithVideo.minUsd}`);
  assert.equal(estWithVideo.breakdown.length, 2);

  // Unknown external video input duration marks lower bound & adds caveat
  const estUnknown = estimateVideoCost({
    pricing: seedance25,
    duration: 5,
    resolution: "720p",
    aspectRatio: "16:9",
    unknownVideoInputCount: 1,
  });
  assert.ok(estUnknown);
  assert.equal(estUnknown.isLowerBound, true);
  assert.ok(estUnknown.caveats.some(c => c.includes("Video-Referenz")));
});

test("video_io_seconds separates input and output video costs and handles Auto range", () => {
  const happywan = {
    unit: "second",
    billing_mode: "video_io_seconds",
    currency: "USD",
    base_rate: 0.082513,
    output_rates: { "480p": 0.041256, "720p": 0.082513, "1080p": 0.165025 },
    input_video_rates: { "480p": 0.041256, "720p": 0.082513, "1080p": 0.165025 },
    source: "live_api",
  };

  const est = estimateVideoCost({
    pricing: happywan,
    duration: 5,
    resolution: "1080p",
    inputVideoDurations: [3],
  });
  assert.ok(est);
  // 5*0.165025 + 3*0.165025 = 1.3202
  assert.ok(Math.abs(est.minUsd - 1.3202) < 0.001);
  assert.equal(est.breakdown.length, 2);

  // Auto duration (-1) returns a range
  const autoEst = estimateVideoCost({
    pricing: happywan,
    duration: -1,
    autoDurationRange: [4, 10],
    resolution: "720p",
  });
  assert.ok(autoEst);
  assert.equal(autoEst.isRange, true);
  assert.ok(autoEst.minUsd < autoEst.maxUsd);
  assert.ok(formatCostSummary(autoEst, FX).includes("–"));
});

test("per_second_matrix handles audio toggle, motion control, draft upgrade, and Kling 4.0 input billing", () => {
  const kling3 = {
    unit: "second",
    billing_mode: "per_second_matrix",
    currency: "USD",
    base_rate: 0.084,
    rates: {
      "720p:no_audio": 0.084,
      "720p:audio": 0.126,
      "1080p:motion_control": 0.168,
      default: 0.084,
    },
    source: "live_docs",
  };

  const silent = estimateVideoCost({
    pricing: kling3,
    duration: 5,
    resolution: "720p",
    audioSupported: true,
    generateAudio: false,
  });
  const withAudio = estimateVideoCost({
    pricing: kling3,
    duration: 5,
    resolution: "720p",
    audioSupported: true,
    generateAudio: true,
  });
  assert.equal(silent.minUsd, 0.42);
  assert.equal(withAudio.minUsd, 0.63);

  const motion = estimateVideoCost({
    pricing: kling3,
    duration: 5,
    resolution: "1080p",
    task: "motion_control",
  });
  assert.equal(motion.minUsd, 0.84);

  // Kling 4.0 with 6s input video and 5s output video at 4K -> 0.329 * (6 + 5) = 3.619
  const kling4 = {
    unit: "second",
    billing_mode: "per_second_matrix",
    currency: "USD",
    base_rate: 0.157,
    video_input_billing: "kling_4_total",
    rates: { "4k": 0.549, "4k:video_input": 0.329, default: 0.157 },
    source: "live_docs",
  };
  const k4Est = estimateVideoCost({
    pricing: kling4,
    duration: 5,
    resolution: "4k",
    inputVideoDurations: [6],
  });
  assert.equal(k4Est.minUsd, 3.619);
});

test("per_request and per_image_matrix calculate batch, quality, and free/paid reference images", () => {
  const commerce = {
    unit: "request",
    billing_mode: "per_request",
    currency: "USD",
    base_rate: 0.28,
    request_rate: 0.28,
    task_request_rates: { commerce_goods_studio: 0.42 },
    source: "catalog",
  };
  const commEst = estimateVideoCost({
    pricing: commerce,
    duration: 15,
    resolution: "720p",
    task: "commerce_goods_studio",
    count: 2,
  });
  assert.equal(commEst.minUsd, 0.84);

  // Seedream 5.0 Pro: 1st ref image free, 2nd & 3rd billed at $0.003 each; 2K output $0.09 * 2
  const seedream5Pro = {
    unit: "image",
    billing_mode: "per_image_matrix",
    currency: "USD",
    base_rate: 0.045,
    image_rates: { "1k": 0.045, "2k": 0.09, default: 0.045 },
    input_image_rate: 0.003,
    free_input_images: 1,
    source: "live_docs",
  };
  const imgEst = estimateImageCost({
    pricing: seedream5Pro,
    resolution: "2K",
    batchSize: 2,
    referenceImageCount: 3,
  });
  assert.ok(imgEst);
  assert.equal(imgEst.minUsd, 0.186); // 2 * 0.09 + (3 - 1) * 0.003
  assert.equal(imgEst.breakdown.length, 2);

  // GPT Image 2.6 quality tiers + formatting
  const gptImage = {
    unit: "image",
    billing_mode: "per_image_matrix",
    currency: "USD",
    base_rate: 0.045,
    base_label: "medium",
    image_rates: { low: 0.012, medium: 0.045, high: 0.17, default: 0.045 },
    input_image_rate: 0.004,
    source: "live_docs",
  };
  const highEst = estimateImageCost({
    pricing: gptImage,
    quality: "high",
    batchSize: 1,
    referenceImageCount: 2,
  });
  assert.equal(highEst.minUsd, 0.178);
  assert.equal(formatCostCompact(highEst, FX), "~$0,18 · 0,16 €");

  const pickerBadge = formatModelPickerRate(gptImage, FX);
  assert.ok(pickerBadge);
  assert.equal(pickerBadge.chip, "~$0,045/Bild");
  assert.ok(pickerBadge.title.includes("Anbieter-Doku"));
});
