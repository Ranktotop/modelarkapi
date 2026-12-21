export type MediaKind = "image" | "video" | "audio";
export type OutputModality = "video" | "image";
export type WorkspaceTab = "video" | "image" | "assets" | "settings";

export type SessionUser = {
  id: string;
  username: string;
  role: "admin" | "user" | string;
};

export type VaultProviderField = {
  name: string;
  label: string;
  secret: boolean;
  required: boolean;
  multiline: boolean;
  placeholder: string;
  default: string;
  options: string[];
  configured: boolean;
  value: string;
};

export type VaultProviderEntry = {
  id: string;
  label: string;
  description: string;
  kind?: "direct" | "gateway";
  modalities: string[];
  signup_url?: string;
  source: "user" | "env" | "none";
  configured: boolean;
  user_configured: boolean;
  env_fallback_available: boolean;
  hint: string;
  updated_at: number | null;
  fields: VaultProviderField[];
};

export type VaultToken = {
  id: string;
  name: string;
  token_prefix: string;
  scopes: string[];
  created_at: number;
  last_used_at: number | null;
  expires_at: number | null;
  revoked_at: number | null;
  active: boolean;
  token?: string;
};

export type AdminUser = {
  id: string;
  username: string;
  role: "admin" | "user";
  active: boolean;
  allow_env_fallback: boolean;
  created_at: number;
  updated_at: number;
  provider_count?: number;
  token_count?: number;
};

export type Reference = {
  id: string;
  url: string;
  preview_url?: string;
  media_type: string;
  kind: MediaKind;
  filename?: string;
  expires_at: number;
  real_human?: boolean;
  // Explicit role for the unified API; otherwise the proxy assigns one.
  role?: string;
  // Measured duration in seconds for video/audio references (used for cost estimation).
  duration_seconds?: number;
};

export type ParameterSpec = {
  values?: (string | number)[];
  min?: number;
  max?: number;
  default?: string | number | boolean;
};

export type ReferenceSlot = {
  role: string;
  types: string[];
  min: number;
  max: number;
  max_bytes?: number;
  formats?: string[];
  min_seconds?: number;
  max_seconds?: number;
  total_max_seconds?: number;
};

export type GroupLimit = {
  roles: string[];
  types: string[];
  max: number;
  if?: { has?: string[]; lacks?: string[] };
};

export type TaskSpec = {
  references?: ReferenceSlot[];
  parameters?: Record<string, ParameterSpec>;
  limits?: GroupLimit[];
  prompt_required?: boolean;
};

export type Constraint = {
  if: Record<string, (string | number)[]>;
  then: Record<string, (string | number)[]>;
  message: string;
};

// v1 fields stay for Seedance models; v2 fields (SPEC section 13) describe
// every provider. Everything is optional so old and new proxies both work.
export type ModelCapabilities = {
  resolutions?: string[];
  ratios?: string[];
  durations?: number[];
  defaults?: { resolution: string; ratio: string; duration: number };
  reference_limits?: Record<MediaKind, number>;
  reference_audio_requires_visual?: boolean;
  output_formats?: string[];
  task_types?: string[];
  supports_frames?: boolean;
  supports_last_frame_role?: boolean;
  adaptive_ratio_for_frames?: boolean;
  reference_media_seconds?: { min: number; max: number; total: number };
  schema_version?: number;
  provider?: string;
  backend?: string | null;
  family?: string;
  launch_stage?: string | null;
  prompt?: { max_chars?: number | null; required?: boolean };
  outputs?: { max: number; types: string[] };
  parameters?: Record<string, ParameterSpec>;
  tasks?: Record<string, TaskSpec>;
  constraints?: Constraint[];
  continuation?: string;
  features?: Record<string, boolean>;
  provider_options?: string[];
  native_fields?: string[];
  deprecation?: { shutdown_at: string; replacement: string };
};

export type PricingSource = "live_api" | "live_docs" | "catalog";

export type PricingBillingMode =
  | "per_second_matrix"
  | "video_io_seconds"
  | "video_tokens"
  | "per_image_matrix"
  | "per_request";

export type ModelPricing = {
  unit: "second" | "image" | "request";
  billing_mode: PricingBillingMode;
  currency: string;
  base_rate?: number;
  base_label?: string;
  source: PricingSource;
  source_url?: string;
  updated_at?: string | null;
  matched_prefix?: string;
  notes?: string;
  video_input_billing?: "none" | "separate_io" | "rate_tier" | "kling_4_total" | "included_in_tokens";
  rates?: Record<string, number>;
  output_rates?: Record<string, number>;
  input_video_rates?: Record<string, number>;
  fps?: number;
  token_rates_per_1m?: Record<string, number>;
  token_rates_per_1m_with_video?: Record<string, number>;
  image_rates?: Record<string, number>;
  input_image_rate?: number;
  free_input_images?: number;
  request_rate?: number;
  task_request_rates?: Record<string, number>;
};

export type PricingFx = {
  base: string;
  target: string;
  rate: number;
  date?: string | null;
  source: "live_ecb" | "fallback" | string;
  updated_at?: string | null;
};

export type PricingMeta = {
  fx?: PricingFx;
  last_sync_at?: string | null;
  sources?: Record<string, { status: string; source?: string; models?: number; updated_at?: string }>;
  catalog_models?: number;
  live_docs_models?: number;
  live_api_models?: number;
};

export type ModelRouteInfo = {
  label: string;
  capabilities?: ModelCapabilities;
};

export type ModelRouting = {
  default_route: string;
  available_routes: string[];
  routes?: Record<string, ModelRouteInfo>;
};

export type StudioModel = {
  id: string;
  label: string;
  capabilities: ModelCapabilities;
  prompt_guide?: string | null;
  virtual?: boolean;
  pricing?: ModelPricing | null;
  routing?: ModelRouting | null;
};

export type PromptOptimizerStatus = {
  available: boolean;
  provider: string | null;
  model: string | null;
};

export type RetentionSettings = {
  media_retention_hours: number;
  media_retention_override_hours: number | null;
  media_env_hours: number;
  proxy_job_env_hours: number;
  media_source: "ui" | "env";
  reference_retention_hours: number;
  reference_retention_override_hours: number | null;
  reference_env_hours: number;
  reference_source: "ui" | "env";
  effective_job_ttl_seconds: number;
  min_hours: number;
  max_hours: number;
};

export type StudioConfig = {
  models: StudioModel[];
  job_ttl_seconds: number;
  retention?: RetentionSettings;
  auto_gateway_fallback?: boolean;
  prompt_optimizer?: PromptOptimizerStatus;
  pricing_fx?: PricingFx | null;
  pricing_meta?: PricingMeta | null;
};

export type ProviderVideo = {
  id: string;
  status: "queued" | "in_progress" | "completed" | "failed";
  provider?: string;
  route?: string;
  provider_status?: string;
  progress?: number;
  last_frame_available?: boolean;
  error?: { message?: string; code?: string };
  metadata?: Record<string, unknown>;
  outputs?: {
    index: number;
    variants?: string[];
    mime_type?: string;
    seconds?: number | string;
    kling_video_id?: string;
    draft_expires_at?: number;
  }[];
};

export type JobReference = {
  url?: string;
  media_type?: string;
  role?: string;
  real_human?: boolean;
};

export type JobUiReference = {
  filename?: string;
  kind?: MediaKind;
  role?: string;
  real_human?: boolean;
};

export type JobRequest = {
  model?: string;
  ui_mode?: string;
  prompt?: string;
  duration?: number;
  resolution?: string;
  ratio?: string;
  output_format?: string;
  omni_reference_task_type?: string;
  generate_audio?: boolean;
  watermark?: boolean;
  return_last_frame?: boolean;
  priority?: number;
  reference_urls?: JobReference[];
  ui_references?: JobUiReference[];
  input_reference_task_id?: string;
  [key: string]: unknown;
};

export type Job = {
  id: string;
  status: string;
  prompt: string;
  model: string;
  mode: string;
  modality?: OutputModality;
  created_at: number;
  updated_at: number;
  terminal_at?: number;
  expires_at?: number;
  request: JobRequest;
  provider: ProviderVideo;
};
