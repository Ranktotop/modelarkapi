import assert from "node:assert/strict";
import { test } from "node:test";

import {
  allowedReferenceKinds,
  availableModes,
  nativeField,
  billingParty,
  canUpgradeDraft,
  effectiveCapabilities,
  jobSourceRoute,
  providerLabel,
  routeLabel,
  continuationOf,
  filterModelsByModality,
  hasParameter,
  modelModalities,
  modelSummaryBadges,
  parameterRange,
  promptRequired,
  referenceAcceptAttr,
  referenceAllowsMultiple,
  referenceDropzoneHint,
  referenceDropzoneLabel,
  referenceSectionTitle,
  resultVariants,
  rolesFor,
  supportsFreeReferences,
  supportsModality,
  extendsVideos,
  feature,
  groupModels,
  lockedValue,
  modeUnavailable,
  parameterValues,
  referenceLimit,
} from "../.test-build/capabilities.js";

const v1Only = {
  resolutions: ["480p", "720p"],
  ratios: ["adaptive", "16:9"],
  durations: [-1, 4, 5],
  defaults: { resolution: "720p", ratio: "adaptive", duration: 5 },
  reference_limits: { image: 9, video: 0, audio: 3 },
  reference_audio_requires_visual: true,
  output_formats: ["mp4"],
  task_types: [],
  supports_frames: false,
  supports_last_frame_role: false,
  adaptive_ratio_for_frames: false,
};

const seedance25 = {
  ...v1Only,
  reference_limits: { image: 30, video: 10, audio: 10 },
  schema_version: 2,
  provider: "modelark",
  parameters: {
    seconds: { values: ["auto", 4, 5, 30], default: 5 },
    resolution: { values: ["480p", "720p", "1080p"], default: "720p" },
    aspect_ratio: { values: ["adaptive", "16:9", "9:16"], default: "adaptive" },
    generate_audio: { default: true },
  },
  tasks: {
    text_to_video: {},
    image_to_video: { references: [{ role: "first_frame", types: ["image"], min: 1, max: 1 }] },
    reference_to_video: {
      references: [{ role: "reference", types: ["image", "video", "audio"], min: 1, max: 50 }],
      limits: [{ roles: ["reference"], types: ["image"], max: 30 }],
    },
    edit: {},
  },
  constraints: [
    { if: { task: ["image_to_video", "first_last_frame"] }, then: { aspect_ratio: ["adaptive"] }, message: "keeps ratio" },
    { if: { task: ["edit"] }, then: { aspect_ratio: ["adaptive"], seconds: ["auto"] }, message: "keeps input" },
  ],
  continuation: "last_frame",
  features: { real_human: true, last_frame_output: true, watermark: true },
};

const veo = {
  schema_version: 2,
  provider: "google",
  parameters: {
    seconds: { values: [4, 6, 8], default: 8 },
    resolution: { values: ["720p", "1080p"], default: "720p" },
    aspect_ratio: { values: ["16:9", "9:16"], default: "16:9" },
  },
  tasks: { text_to_video: {}, reference_to_video: { parameters: { seconds: { values: [8], default: 8 } } } },
  constraints: [],
  features: {},
};

test("v2 tasks decide which workflows are available", () => {
  assert.equal(modeUnavailable(seedance25, "edit"), null);
  assert.match(modeUnavailable(seedance25, "stitch") ?? "", /nicht/);
  assert.match(modeUnavailable(veo, "first_frame") ?? "", /nicht/);
});

test("v1-only documents keep the previous rules", () => {
  assert.match(modeUnavailable(v1Only, "first_last") ?? "", /Endframe/);
  assert.match(modeUnavailable(v1Only, "edit") ?? "", /Videoreferenzen/);
  assert.equal(modeUnavailable(v1Only, "multimodal"), null);
});

test("parameter values honour task overrides and fall back to v1", () => {
  assert.deepEqual(parameterValues(veo, "reference_to_video", "seconds"), [8]);
  assert.deepEqual(parameterValues(veo, "text_to_video", "seconds"), [4, 6, 8]);
  assert.deepEqual(parameterValues(seedance25, "text_to_video", "seconds"), [-1, 4, 5, 30]);
  assert.deepEqual(parameterValues(v1Only, "text_to_video", "seconds"), [-1, 4, 5]);
  assert.deepEqual(parameterValues(v1Only, "text_to_video", "aspect_ratio"), ["adaptive", "16:9"]);
});

test("task constraints narrow the offered values", () => {
  const omni = {
    parameters: {
      seconds: { values: [3, 8, 10, "auto"], default: 8 },
      aspect_ratio: { values: ["16:9", "9:16", "adaptive"], default: "16:9" },
    },
    tasks: { text_to_video: {}, edit: {} },
    constraints: [
      { if: { task: ["edit"] }, then: { aspect_ratio: ["adaptive"], seconds: ["auto"] }, message: "keeps input" },
      { if: { task: ["text_to_video"] }, then: { aspect_ratio: ["16:9", "9:16"], seconds: [3, 8, 10] }, message: "formats" },
    ],
  };
  assert.deepEqual(parameterValues(omni, "text_to_video", "aspect_ratio"), ["16:9", "9:16"]);
  assert.deepEqual(parameterValues(omni, "text_to_video", "seconds"), [3, 8, 10]);
  assert.deepEqual(parameterValues(omni, "edit", "seconds"), [-1]);
  assert.equal(lockedValue(omni, "text_to_video", "aspect_ratio"), null);
  assert.deepEqual(lockedValue(omni, "edit", "aspect_ratio"), { value: "adaptive", message: "keeps input" });
});

test("task constraints lock values with their reason", () => {
  assert.deepEqual(lockedValue(seedance25, "image_to_video", "aspect_ratio"), { value: "adaptive", message: "keeps ratio" });
  assert.deepEqual(lockedValue(seedance25, "edit", "seconds"), { value: -1, message: "keeps input" });
  assert.equal(lockedValue(seedance25, "text_to_video", "aspect_ratio"), null);
});

test("reference limits come from task slots and group limits", () => {
  assert.equal(referenceLimit(seedance25, "reference_to_video", "image"), 30);
  assert.equal(referenceLimit(seedance25, "reference_to_video", "video"), 50);
  assert.equal(referenceLimit(veo, "text_to_video", "image"), 0);
  assert.equal(referenceLimit(v1Only, "reference_to_video", "audio"), 3);
});

test("features default sensibly for v1 documents", () => {
  assert.equal(feature(seedance25, "real_human"), true);
  assert.equal(feature(veo, "real_human"), false);
  assert.equal(feature(v1Only, "real_human"), true);
  assert.equal(feature(veo, "generate_audio"), false);
  assert.equal(feature(seedance25, "generate_audio"), true);
});

test("models are grouped by provider in a stable order", () => {
  const groups = groupModels([
    { id: "veo", label: "Veo", capabilities: veo },
    { id: "s25", label: "Seedance 2.5", capabilities: seedance25 },
    { id: "s20", label: "Seedance 2.0", capabilities: v1Only },
  ]);
  assert.deepEqual(groups.map(group => [group.label, group.models.map(model => model.id)]), [
    ["BytePlus ModelArk", ["s25", "s20"]],
    ["Google", ["veo"]],
  ]);
});

test("continuation follows the document and defaults to the last frame", () => {
  assert.equal(continuationOf(seedance25), "last_frame");
  assert.equal(continuationOf({ ...veo, continuation: "video_extension" }), "video_extension");
  assert.equal(continuationOf(v1Only), "last_frame");
  assert.equal(continuationOf(undefined), "none");
});

test("Veo extension and Omni multi-turn both continue by extending the video", () => {
  assert.equal(extendsVideos({ ...veo, continuation: "video_extension" }), true);
  assert.equal(extendsVideos({ ...veo, continuation: "multi_turn" }), true);
  assert.equal(extendsVideos(seedance25), false);
});

const klingTools = {
  schema_version: 2,
  provider: "kling",
  parameters: {
    seconds: { min: 3, max: 10, default: 5 },
    resolution: { values: ["720p", "1080p"], default: "720p" },
    speech: {},
  },
  tasks: {
    avatar: { references: [{ role: "subject", types: ["image"], min: 1, max: 1 }, { role: "speech", types: ["audio"], min: 0, max: 1 }], prompt_required: false },
    commerce_talking_agent: { references: [{ role: "avatar", types: ["image"], min: 0, max: 1 }, { role: "product", types: ["image"], min: 0, max: 5 }] },
  },
  prompt: { required: true },
  constraints: [],
  features: {},
};

test("roles for a reference come from the task's slots", () => {
  assert.deepEqual(rolesFor(klingTools, "commerce_talking_agent", "image"), ["avatar", "product"]);
  assert.deepEqual(rolesFor(klingTools, "avatar", "audio"), ["speech"]);
  assert.deepEqual(rolesFor(seedance25, "reference_to_video", "video"), ["reference"]);
  assert.deepEqual(rolesFor(v1Only, "reference_to_video", "image"), []);
});

test("prompt requirements follow the task, then the model", () => {
  assert.equal(promptRequired(klingTools, "avatar"), false);
  assert.equal(promptRequired(klingTools, "commerce_talking_agent"), true);
  assert.equal(promptRequired(v1Only, "text_to_video"), true);
});

test("ranges and parameter presence are exposed", () => {
  assert.deepEqual(parameterRange(klingTools, "avatar", "seconds"), { min: 3, max: 10 });
  assert.equal(parameterRange(klingTools, "avatar", "resolution"), null);
  assert.equal(hasParameter(klingTools, "avatar", "speech"), true);
  assert.equal(hasParameter(klingTools, "avatar", "negative_prompt"), false);
  assert.equal(hasParameter(v1Only, "text_to_video", "seconds"), true);
});

test("available modes list only the model's tasks", () => {
  const modes = [{ id: "text" }, { id: "avatar" }, { id: "edit" }];
  assert.deepEqual(availableModes(klingTools, modes).map(mode => mode.id), ["avatar"]);
  assert.deepEqual(availableModes(v1Only, modes).map(mode => mode.id), ["text", "avatar", "edit"]);
});

test("result variants are listed per output", () => {
  assert.deepEqual(resultVariants([{ index: 0, variants: ["video", "audio", "product_image_1"] }]), [
    { output: 0, variant: "video" },
    { output: 0, variant: "audio" },
    { output: 0, variant: "product_image_1" },
  ]);
  assert.deepEqual(resultVariants(undefined), [{ output: 0, variant: "video" }]);
});

test("provider labels and billing party follow the selected model", () => {
  assert.equal(providerLabel(undefined), "BytePlus ModelArk");
  assert.equal(providerLabel({ provider: "kling" }), "Kling");
  assert.equal(providerLabel({ provider: "alibaba" }), "Alibaba Cloud");
  assert.equal(providerLabel({ provider: "meta" }), "Meta");
  assert.equal(billingParty({ provider: "modelark" }), "BytePlus");
  assert.equal(billingParty({ provider: "google", backend: "vertex" }), "Google Cloud (Vertex AI)");
  assert.equal(billingParty({ provider: "google", backend: "gemini" }), "Google (Gemini API)");
  assert.equal(billingParty({ provider: "kling" }), "Kling");
  assert.equal(billingParty({ provider: "alibaba" }), "Alibaba Cloud");
  assert.equal(billingParty({ provider: "meta" }), "Meta");
});

test("native fields follow the model's list and stay open for v1 documents", () => {
  assert.equal(nativeField({ native_fields: ["priority"] }, "priority"), true);
  assert.equal(nativeField({ native_fields: ["camera_fixed"] }, "priority"), false);
  assert.equal(nativeField({ resolutions: ["720p"] }, "priority"), true);
  assert.equal(nativeField(undefined, "priority"), false);
});

test("modality helpers split video and image models cleanly", () => {
  const videoModel = { id: "happywan", capabilities: { provider: "alibaba", outputs: { max: 1, types: ["video"] } } };
  const imageModel = { id: "muse-image-2.0", capabilities: { provider: "meta", outputs: { max: 4, types: ["image"] } } };
  const legacyVideo = { id: "seedance", capabilities: { resolutions: ["720p"] } };

  assert.deepEqual(modelModalities(videoModel.capabilities), ["video"]);
  assert.deepEqual(modelModalities(imageModel.capabilities), ["image"]);
  assert.deepEqual(modelModalities(legacyVideo.capabilities), ["video"]);
  assert.equal(supportsModality(imageModel.capabilities, "image"), true);
  assert.equal(supportsModality(imageModel.capabilities, "video"), false);
  assert.deepEqual(
    filterModelsByModality([videoModel, imageModel, legacyVideo], "video").map(m => m.id),
    ["happywan", "seedance"],
  );
  assert.deepEqual(
    filterModelsByModality([videoModel, imageModel, legacyVideo], "image").map(m => m.id),
    ["muse-image-2.0"],
  );
});

test("modelSummaryBadges and canUpgradeDraft expose preview, draft, and spec pills", () => {
  const kling45 = {
    provider: "kling",
    launch_stage: "preview",
    parameters: {
      resolution: { values: ["480p", "1080p"], default: "1080p" },
      seconds: { values: ["auto", 3, 45], default: 5 },
    },
    tasks: { text_to_video: {}, image_to_video: {} },
    features: { watermark: true, draft: true },
    native_fields: ["draft_task_id"],
  };
  const badges = modelSummaryBadges(kling45);
  assert.deepEqual(badges.status, ["PREVIEW", "DRAFT"]);
  assert.deepEqual(badges.specs, ["1080p", "3s–45s"]);

  const draftJob = {
    id: "vid-kling-1",
    status: "completed",
    prompt: "sunset",
    model: "kling-4.5-preview",
    mode: "text",
    created_at: 1,
    updated_at: 2,
    request: { resolution: "480p" },
    provider: { id: "vid-kling-1", status: "completed" },
  };
  assert.equal(canUpgradeDraft(kling45, draftJob), true);
  assert.equal(canUpgradeDraft(kling45, { ...draftJob, request: { resolution: "1080p" } }), false);
  assert.equal(canUpgradeDraft(kling45, { ...draftJob, request: { resolution: "480p", draft_task_id: "x" } }), false);
});

test("reference dropzone label, accept filter, and multiple follow active task and model capabilities", () => {
  const imageOnly = {
    tasks: {
      text_to_video: {},
      image_to_video: { references: [{ role: "first_frame", types: ["image"], min: 1, max: 1, formats: ["image/png", "image/jpeg"] }] },
      first_last_frame: {
        references: [
          { role: "first_frame", types: ["image"], min: 1, max: 1 },
          { role: "last_frame", types: ["image"], min: 0, max: 1 },
        ],
      },
      extend: { references: [{ role: "base_video", types: ["video"], min: 1, max: 1, formats: ["video/mp4"] }] },
    },
  };

  // Startframe-only model (e.g. Kling 4.5 Preview / Kling 3.0 / Kling 2.6 / Seedance 1.x):
  // NO free reference_to_video -> text mode already clarifies Start-/Endbild instead of misleading "Referenzen"
  assert.equal(supportsFreeReferences(imageOnly), false);
  assert.deepEqual(allowedReferenceKinds(imageOnly, "text_to_video"), ["image"]);
  assert.equal(referenceSectionTitle(imageOnly, "text", "text_to_video"), "Start- / Endbild");
  assert.equal(referenceDropzoneLabel(imageOnly, "text", "text_to_video"), "Start- oder Endbild ablegen");
  assert.match(referenceDropzoneHint(imageOnly, "text", "text_to_video"), /Kein freier Referenz-Modus/);
  assert.equal(referenceAcceptAttr(imageOnly, "text_to_video"), "image/png,image/jpeg");

  // Specific modes tailor section title, label, hint & multiple
  assert.equal(referenceSectionTitle(imageOnly, "first_frame", "image_to_video"), "Startbild");
  assert.equal(referenceDropzoneLabel(imageOnly, "first_frame", "image_to_video"), "Startbild ablegen");
  assert.match(referenceDropzoneHint(imageOnly, "first_frame", "image_to_video"), /erstes Frame/);
  assert.equal(referenceAllowsMultiple(imageOnly, "image_to_video"), false);
  assert.equal(referenceSectionTitle(imageOnly, "first_last", "first_last_frame"), "Start- & Endbild");
  assert.equal(referenceDropzoneLabel(imageOnly, "first_last", "first_last_frame"), "Start- & Endbild ablegen");
  assert.equal(referenceAllowsMultiple(imageOnly, "first_last_frame"), true);
  assert.equal(referenceSectionTitle(imageOnly, "extend", "extend"), "Video zum Verlängern");
  assert.equal(referenceDropzoneLabel(imageOnly, "extend", "extend"), "Video ablegen");
  assert.equal(referenceAcceptAttr(imageOnly, "extend"), "video/mp4");

  // Image-only free-reference model (e.g. Veo 3.1 / Muse Video 2.0)
  const veoLike = {
    tasks: {
      text_to_video: {},
      image_to_video: { references: [{ role: "first_frame", types: ["image"], min: 1, max: 1 }] },
      reference_to_video: { references: [{ role: "reference", types: ["image"], min: 1, max: 3 }] },
    },
  };
  assert.equal(supportsFreeReferences(veoLike), true);
  assert.equal(referenceSectionTitle(veoLike, "text", "text_to_video"), "Referenzen");
  assert.equal(referenceDropzoneLabel(veoLike, "text", "text_to_video"), "Referenzbild ablegen");
  assert.equal(referenceSectionTitle(veoLike, "multimodal", "reference_to_video"), "Referenzen");
  assert.equal(referenceDropzoneLabel(veoLike, "multimodal", "reference_to_video"), "Referenzbild ablegen");
  assert.equal(referenceSectionTitle(veoLike, "first_frame", "image_to_video"), "Startbild");
  assert.equal(referenceDropzoneLabel(veoLike, "first_frame", "image_to_video"), "Startbild ablegen");

  // Image + Video without audio (e.g. Kling 3.0 Omni / Gemini Omni)
  const imageVideo = {
    tasks: {
      text_to_video: {},
      reference_to_video: {
        references: [{ role: "reference", types: ["image", "video"], min: 1, max: 4 }],
      },
    },
  };
  assert.equal(supportsFreeReferences(imageVideo), true);
  assert.deepEqual(allowedReferenceKinds(imageVideo, "text_to_video"), ["image", "video"]);
  assert.equal(referenceSectionTitle(imageVideo, "multimodal", "reference_to_video"), "Referenzen");
  assert.equal(referenceDropzoneLabel(imageVideo, "multimodal", "reference_to_video"), "Bild · Video ablegen");
  assert.ok(!referenceAcceptAttr(imageVideo, "reference_to_video").includes("audio/"));

  // Specialized Kling tools (Avatar: image+audio, Lip Sync: video+audio)
  const avatar = {
    tasks: {
      avatar: {
        references: [
          { role: "portrait", types: ["image"], min: 1, max: 1 },
          { role: "audio", types: ["audio"], min: 0, max: 1 },
        ],
      },
    },
  };
  assert.equal(referenceSectionTitle(avatar, "avatar", "avatar"), "Porträt & Audio");
  assert.equal(referenceDropzoneLabel(avatar, "avatar", "avatar"), "Bild · Audio ablegen");
});

test("gateway routing helpers resolve route labels, billing party, and route-specific capabilities", () => {
  assert.equal(routeLabel("direct"), "Direkt");
  assert.equal(routeLabel("fal"), "fal.ai");
  assert.equal(billingParty({ provider: "kling", backend: "fal" }), "fal.ai (Gateway)");
  assert.equal(billingParty({ provider: "kling" }, "fal"), "fal.ai (Gateway)");
  assert.equal(billingParty({ provider: "kling" }, "direct"), "Kling");

  const directCaps = { provider: "kling", provider_options: ["prompt_mode"] };
  const falCaps = { provider: "kling", backend: "fal", provider_options: [] };
  const model = {
    id: "kling-4.5-preview",
    label: "Kling 4.5 Preview",
    capabilities: directCaps,
    routing: {
      default_route: "direct",
      available_routes: ["direct", "fal"],
      routes: {
        direct: { label: "Kling (Direkt)" },
        fal: { label: "fal.ai (Gateway)", capabilities: falCaps },
      },
    },
  };
  assert.deepEqual(effectiveCapabilities(model, "direct"), directCaps);
  assert.deepEqual(effectiveCapabilities(model, "fal"), falCaps);
  assert.deepEqual(effectiveCapabilities(model, "auto"), directCaps);

  assert.deepEqual(
    jobSourceRoute({
      id: "vid-fal-123",
      status: "completed",
      prompt: "",
      model: "kling-4.5-preview",
      mode: "text",
      created_at: 1,
      updated_at: 1,
      request: { route: "auto" },
      provider: {
        id: "vid-fal-123",
        status: "completed",
        route: "fal",
        metadata: { fallback_from: "kling" },
      },
    }),
    { route: "fal", label: "fal.ai", fallbackFrom: "kling" },
  );
  assert.deepEqual(
    jobSourceRoute({
      id: "vid-kling-123",
      status: "completed",
      prompt: "",
      model: "kling-4.5-preview",
      mode: "text",
      created_at: 1,
      updated_at: 1,
      request: {},
      provider: { id: "vid-kling-123", status: "completed", route: "direct" },
    }),
    { route: "direct", label: "direct", fallbackFrom: undefined },
  );
});
