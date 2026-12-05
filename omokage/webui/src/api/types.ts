import type { components } from '@/api/schema';

/** Shorthand for the generated schemas. */
export type S = components['schemas'];

export type AppMeta = { name: string; version: string; models: number; stream: string };
export type SettingsView = S['Settings'];
export type SettingsPatch = Partial<Record<keyof SettingsView, unknown>>;
export type Job = S['Job'];
export type JobState = Job['state'];
export type JobKind = Job['kind'];
export type JobPage = S['JobPage'];
export type JobLog = S['JobLog'];
export type ErrorInfo = S['ErrorInfo'];
export type Transfer = S['Transfer'];
export type ComputeUsage = { devices: { id: string; name?: string; allocated_bytes?: number; free_bytes?: number }[]; available_ram_bytes?: number };
export type ComputeInfo = S['ComputeInfo'];
export type DeviceInfo = S['DeviceInfo'];
export type RuntimeStatus = S['RuntimeInfo'];
export type LoadedModelInfo = S['ResidentInfo'];
export type DownloadProgress = S['Progress'];
export type ModelInfo = S['ModelInfo'];
export type ParamField = S['Parameter'];
export type AssetInfo = { sha256: string; name: string; size: number; models: string[]; cached: boolean };
export type EngineStatus = {
  id: string;
  installed: boolean;
  version: string;
  compatible: boolean;
  enabled: boolean;
  licence_key?: string;
  licence_text?: string;
  variant_licences?: Record<string, Licence>;
  operations?: string[] | Record<string, unknown>;
};
export type Licence = { key: string; text?: string };
export type EnginePolicy = {
  pinned_models?: string[];
  idle_minutes?: number | null;
  enabled?: boolean;
  accepted_variants?: Record<string, string>;
  accepted_licence?: string | null;
  host?: string | null;
  remote?: string | null;
  token_env?: string | null;
  defaults?: Record<string, unknown>;
};
export type Readiness = {
  ready: boolean;
  errors: Record<string, string>;
  enabled: boolean;
  compatible: boolean;
  remote: boolean;
  weight_bytes: number;
  licence: { key: string; text?: string; patch: Record<string, unknown> } | null;
};
export type Options = S['Options'];
export type TrainOptions = S['TrainOptions'];
export type Postprocess = S['Postprocess'];
export type AttentionSite = S['AttentionSite'];
export type Preset = Partial<S['Options']>;
export type Presets = Record<string, Preset>;
export type Plan = { model: string; revision: string; target: string; device: string; output: string; options: S['Options'] };
export type RunEvent = S['RunEvent'];
export type Snapshot = S['Snapshot'];
export type ResultItem = S['Result'];
export type FailureItem = S['Failure'];
export type RunStatus = Snapshot['status'];

/** An output as the history lists it: a result item with its run and favourite flag. */
export type Output = {
  cursor: number;
  run_id: string;
  item_id: number;
  model: string;
  name: string;
  text: string;
  backend?: string;
  compute_device?: string;
  timings?: S['Timings'];
  favourite: boolean;
  has_input: boolean;
};
export type OutputRef = [run: string, item: number];
export type OutputDetail = Record<string, unknown>;
export type RefilterRequest = S['Refilter'];
export type RunHistory = { run_id: string; status: string; model: string; total: number; has_input: boolean };
/** A run's event as the job log stores it: the run events with their fields, as ``GET jobs/{id}/log`` lists them. */
export type RunLogEvent = { seq: number; run_id: string; type: string; message?: string; name?: string; status?: string; item_id?: number; total?: number; value?: number; counts?: Record<string, number> };

export type Named = { id: string; name: string };
export type Dataset = Named & { project: string };
/** A dataset as the training page lists it: its project and how much of it is ready. */
export type DatasetSummary = Named & { project: string; project_name: string | null; samples: number; reviewed: number; excluded: number };
export type Sample = {
  id: string;
  name: string;
  caption: string;
  excluded: boolean;
  reviewed: boolean;
  issues?: string[];
};
export type SamplePage = { rows: Sample[]; total: number };
export type Annotation = { caption?: string; reviewed?: boolean };
export type CandidatePlan = { missing: number; stale: number; current: number };
export type Candidate = { run_id: string; item_id: number; model: string; text: string; tags?: { text: string }[] };
export type Duplicates = { sha256: string; samples: Named[] }[];
export type ImportReport = { added: string[]; warnings: unknown[] };
export type CheckReport = { checked: number; missing: number };
export type BrowseListing = { path: string; parent: string; entries: BrowseEntry[] };
export type BrowseEntry = { name: string; path: string; directory: boolean };
export type StorageRepair = {
  fixed: number;
  files: { kind: string; id: string; item?: number; old?: string; found: string | null }[];
};
export type Doctor = {
  python: string;
  platform: string;
  packages: Record<string, string | null>;
  models: { id: string; status: string; missing: string[] }[];
};
export type RemoteHosts = Record<string, { online: boolean; state?: string; error?: string; url?: string; models?: string[]; devices?: DeviceInfo[] }>;
export type RemoteHostConfig = { url: string; ca_file?: string | null; token_env?: string | null };
export type Experiment = {
  id: string;
  project: string;
  name: string;
  status: string;
  options: S['TrainOptions'];
};
export type ExperimentPlan = {
  signature: string;
  reviewed: number;
  excluded: number;
  samples: number;
  free_bytes: number | null;
  suggested: Partial<S['TrainOptions']>;
  estimated_bytes: number;
  errors: string[];
  warnings: string[];
  stages: Record<string, boolean>;
  job: string | null;
  model: string | null;
};
export type TrainingMethod = {
  stages?: { id: string }[];
  attention_modes?: string[];
  hyperparams?: Record<string, { type?: string; default?: string | number | boolean; choices?: string[]; min?: number; max?: number; step?: number; label?: string }>;
};
export type MetricPoint = { step: number; stage: string; metrics: Record<string, number> };
export type MetricPage = { rows: MetricPoint[]; before: number | null };
export type TrainingJob = {
  id: string;
  status: string;
  error: string | null;
  artifact: string | null;
  registered_model: string | null;
  options?: S['TrainOptions'];
  validation: { sample: string; name: string; stage: string; text: string | null; error: string | null }[];
  metric_stages: string[];
  metrics: MetricPoint[];
  log: { step: number; loss: number }[];
  stages: { stage: string; status: string; artifact?: string | null; error?: string | null }[];
};
export type ValidationRow = TrainingJob['validation'][number];
/** A training worker's log, by byte offset: the next page starts at ``offset + text.length``. */
export type WorkerLog = { offset: number; text: string; done: boolean };

/** Socket event payloads, typed from the same schema as REST. */
export type ServerEvents = S['ServerEvents'];
