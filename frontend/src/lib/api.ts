// Typed fetch for /api/v1 (same origin, through next.config.ts) with readable errors, SWR hooks and the API's types
// (FR-12, §11).
import type { Polygon } from "geojson"; // GeoJSON's types, installed with maplibre-gl
import useSWR, { type SWRConfiguration } from "swr";
import { SNAPSHOT, snapshotFetch } from "@/lib/snapshot";

export type Role = "ANALYST" | "DEVELOPER" | "BUYER" | "ADMIN";
export type User = { id: number; email: string; name: string; role: Role };

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init);
  return response.status === 204 ? (undefined as T) : response.json();
}

/** The raw response of an /api/v1 request once it is OK, for the rare caller that needs its exact bytes or headers */
export async function request(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    const options = { ...init, headers: { "Content-Type": "application/json", ...init?.headers } };
    // The snapshot site (P9) has no API: the recorded answers stand in for it
    response = SNAPSHOT ? await snapshotFetch(path, options) : await fetch(`/api/v1${path}`, options);
  } catch {
    throw new ApiError(0, "Cannot reach Pramaan. Check your connection and try again.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, errorMessage(response.status, body?.detail));
  }
  return response;
}

// FastAPI sends {"detail": "text"}, or for a 422 a list of {loc, msg} naming each failing field
function errorMessage(status: number, detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join("; ");
  return `Request failed (${status}). Please try again.`;
}

/** The signed-in user; SWR caches it, so every component can call this without extra requests. */
export function useMe() {
  return useSWR<User, ApiError>("/auth/me", (path: string) => api<User>(path));
}

/** GET `path` through SWR (cached and deduplicated across components); `null` skips the request. */
export function useApi<T>(path: string | null, options?: SWRConfiguration<T, ApiError>) {
  return useSWR<T, ApiError>(path, (key: string) => api<T>(key), options);
}

/** Polls GET /jobs/{id} until the job succeeds (its result) or fails (an ApiError); gives up after `seconds` (NFR-3). */
export async function waitForJob<T>(id: string, seconds = 30): Promise<T> {
  for (let attempt = 0; attempt < seconds * 2; attempt++) {
    await new Promise((resolve) => setTimeout(resolve, 500));
    const job = await api<Job<T>>(`/jobs/${id}`);
    if (job.status === "SUCCESS") return job.result as T;
    if (job.status === "FAILURE") throw new ApiError(500, job.error ?? "The job failed.");
  }
  throw new ApiError(0, "This is taking longer than usual. Try again in a minute.");
}

// ---- Parcel records (ARCHITECTURE §8, §11). Money arrives as strings ("9000000.00") and dates as "YYYY-MM-DD". ----

export type Severity = "HIGH" | "MEDIUM" | "LOW";
export type Party = { id: number; name: string; kind: "INDIVIDUAL" | "COMPANY" | "BANK"; gender: "F" | "M" | null };
export type FlagCode =
  | "BROKEN_LINK"
  | "EXCLUDED_HEIR"
  | "UNRELEASED_CHARGE"
  | "CIRCULAR_FLIP"
  | "RAPID_FLIP"
  | "ACTIVE_CHARGE"
  | "SHORT_HISTORY"
  | "LIEN_MISMATCH"
  | "RESTRICTED_OVERLAP"
  | "MUTATION_LAG"
  | "ROR_MISMATCH"
  | "AREA_VARIANCE";
/** One problem an engine found: `value` is its measurement, `detail` one plain sentence naming the unit */
export type Flag = { code: FlagCode; severity: Severity; value: number; detail: string; evidence_ids: string[] };

/** UNCLEAR: too little evidence to score; null: not scored yet */
export type RiskTier = "LOW" | "MEDIUM" | "HIGH" | "UNCLEAR";

/** A feature of GET /parcels (polygons): the map summary that colours it */
export type MapParcel = {
  id: number;
  ulpin: string;
  village: string;
  survey_no: string;
  flag_count: number;
  worst_severity: Severity | null;
  risk_tier: RiskTier | null;
};

/** One TreeSHAP contribution: `contribution` is its change to the log-odds of a dispute (above 0 raises the risk) */
export type Reason = { feature: string; contribution: number; text: string; evidence_ids: string[] };

/** A logged risk score (FR-6): probability 0-1, or null with tier UNCLEAR when the model abstained */
export type Score = {
  probability: number | null;
  tier: RiskTier;
  abstained: boolean;
  reasons: Reason[];
  completeness: number;
  model_version: string;
  input_hash: string;
  created_at: string;
};

/** GET /parcels/{id}: the RoR entry, polygon, holders, map summary and the latest risk score */
export type Parcel = MapParcel & {
  district: string;
  taluka: string;
  geometry: Polygon | null;
  recorded_area_sqm: number;
  polygon_area_sqm: number | null;
  value_inr: string;
  ror_holders: Party[];
  cersai_checked: boolean;
  bundle_hash: string;
  risk: Score | null;
};

export type Deed = {
  registration_no: string;
  kind: "SALE" | "GIFT" | "INHERITANCE" | "PARTITION";
  deed_date: string;
  executant_ids: number[];
  claimant_ids: number[];
  heir_ids: number[];
  consideration_inr: string | null;
};

export type Charge = {
  reference_no: string;
  lender_id: number;
  source: "EC" | "CERSAI";
  amount_inr: string;
  created_on: string;
  released_on: string | null;
};

/** GET /parcels/{id}/chain: owners[i] → deeds[i] → owners[i + 1], oldest first */
export type Chain = {
  owners: number[][];
  deeds: Deed[];
  flags: Flag[];
  parties: Record<string, Party>;
  charges: Charge[];
};

/** GET /parcels/{id}/gaps */
export type Gaps = { flags: Flag[]; completeness: number; missing: string[] };

/** GET /jobs/{id}: a background job; `result` arrives with SUCCESS */
export type Job<T> = { job_id: string; status: string; result: T | null; error: string | null };

/** GET /model/card: what ml/train.py measured on the gold set (NFR-6) */
export type Metrics = {
  pr_auc: number;
  recall_at_precision_90: number;
  brier?: number;
  log_loss?: number;
  ece?: number;
};
export type ModelCard = {
  model_version: string;
  seed: number;
  records_as_of: string;
  intended_use: string;
  limitations: string[];
  features: string[];
  calibration: { platt_slope: number; platt_intercept: number; label_noise: number };
  tiers: { MEDIUM: number; HIGH: number };
  data: {
    parcels: number;
    train: number;
    calibration: number;
    gold: number;
    gold_scored: number;
    gold_disputed: number;
    abstained: number;
  };
  metrics: Record<"xgboost" | "xgboost_uncalibrated" | "logistic_regression" | "rule_checklist", Metrics>;
  reliability: { predicted: number; observed: number; count: number }[];
  abstention: {
    coverage: number;
    false_clear_forced: number;
    false_clear_abstaining: number;
    accuracy_forced: number;
    accuracy_abstaining: number;
  };
  coverage_curve: { coverage: number; accuracy: number }[];
};

/** GET /parcels/search */
export type SearchHit = Omit<MapParcel, "flag_count"> & { center: [number, number] | null };

// ---- Options and escrow (FR-7, FR-8). Prices are numbers (the engine's floats); stored money is a string. ----

/** POST /options/quote → GET /jobs/{id}: a priced bayana and everything it was computed from */
export type Quote = {
  holder_id: number;
  parcel_id: number;
  ulpin: string;
  village: string;
  survey_no: string;
  seller_party_id: number;
  seller_name: string;
  value_inr: string;
  risk_probability: number;
  model_version: string;
  strike_inr: string;
  expiry_date: string;
  years: number;
  quoted_at: string;
  spot_inr: number; // S₀: the value after the expected loss and the cure delay
  cure_months: number;
  cure_flag: FlagCode | null;
  lattice_inr: number; // the premium
  monte_carlo_inr: number;
  monte_carlo_stderr_inr: number;
  static_dcf_inr: number;
  rate: number;
  volatility: number;
  lgd: number;
  steps: number;
  paths: number;
  seed: number;
};

export type OptionState = "ISSUED" | "ESCROW_LOCKED" | "CURE_PENDING" | "EXERCISED" | "REFUNDED" | "EXPIRED";

/** One ledger leg: a debit or a credit to one account (balance = debits − credits) */
export type Entry = {
  txn_id: string;
  account: string;
  debit_inr: string;
  credit_inr: string;
  memo: string;
  created_at: string;
};

/** An option as its holder sees it; `allowed` lists the moves the lifecycle permits today */
export type BayanaOption = {
  id: number;
  kind: "SINGLE" | "BASKET";
  parcel_ids: number[];
  holder_id: number;
  seller_party_id: number;
  strike_inr: string;
  premium_inr: string;
  expiry_date: string;
  state: OptionState;
  version: number;
  quote: Quote;
  history: { state: OptionState; version: number; at: string }[];
  created_at: string;
  updated_at: string;
  allowed: OptionState[];
};

/** GET /options/{id}, and what issuing or moving an option answers */
export type OptionDetail = BayanaOption & { entries: Entry[] };

/** GET /options */
export type Wallet = { balance_inr: string; options: BayanaOption[] };

// ---- Evidence report, what-if, assembly and admin (FR-9–FR-11, NFR-12) ----

/** GET /parcels/{id}/report: the parcel's records with their hashes, the flags, the latest score and the disclaimers */
export type Report = {
  parcel: Pick<Parcel, "ulpin" | "district" | "taluka" | "village" | "survey_no" | "geometry"> & {
    recorded_area_sqm: number;
    value_inr: string;
    ror_holder_ids: number[];
    cersai_checked: boolean;
  };
  transfers: Deed[];
  mutations: { registration_no: string; status: "CERTIFIED" | "PENDING" | "REJECTED"; entry_date: string | null }[];
  charges: Charge[];
  parties: Record<string, Party>;
  polygon_area_sqm: number | null;
  zone_overlaps: { zone_id: number; kind: string; name: string; percent: number }[];
  records_as_of: string;
  bundle_hash: string;
  deed_hashes: Record<string, string>;
  flags: Flag[];
  completeness: number;
  missing: string[];
  score: Omit<Score, "created_at"> | null;
  disclaimers: string[];
};

export type CureName =
  | "COMPLETE_MUTATION"
  | "DISCHARGE_CERSAI_LIEN"
  | "OBTAIN_RELEASE_DEED"
  | "RECTIFY_ROR_AREA"
  | "ADD_HEIR_CONSENT";

/** A parcel's risk and bayana (strike = value, six months), as its records stand or with simulated cures */
export type Outlook = {
  probability: number | null;
  tier: RiskTier;
  cure_months: number;
  premium_inr: number | null; // null when UNCLEAR: not priced
};

/** POST /parcels/{id}/whatif: the cures that apply, the flags left after the chosen ones, and the outlook both ways */
export type WhatIf = {
  available: { name: CureName; label: string; resolves: FlagCode[] }[];
  flags: Flag[];
  before: Outlook;
  after: Outlook;
};

export type HoldoutReason = "SPLITS_SITE" | "HIGH_RISK" | "UNSCORED";

/** POST /assembly/check: one site or several pieces, and why each parcel could hold the assembly up */
export type Assembly = {
  contiguous: boolean;
  pieces: number[][];
  area_sqm: number;
  value_inr: string;
  parcels: (Omit<MapParcel, "flag_count" | "worst_severity"> & {
    area_sqm: number;
    value_inr: string;
    risk_probability: number | null;
    geometry: Polygon;
    holdout: HoldoutReason[];
  })[];
};

/** POST /assembly/quote → GET /jobs/{id}: an option on the whole site */
export type BasketQuote = {
  parcel_ids: number[];
  target_share: number;
  expiry_date: string;
  years: number;
  value_inr: number; // also the strike: each parcel at its value
  premium_inr: number;
  close_probability: number;
  paths: number;
  seed: number;
  quoted_at: string;
};

/** GET /admin/stats (NFR-12) */
export type AdminStats = {
  parcels: number;
  tiers: Partial<Record<RiskTier, number>>;
  predictions: number;
  options: number;
  users: number;
  model_version: string | null;
  latency: { samples: number; p50_ms: number | null; p95_ms: number | null };
  queue_depth: number;
  dead_letters: number;
  failures: { task: string; error: string; failed_at: string }[];
  drift: {
    psi: number;
    scores: number;
    bins: { upper: number | null; expected: number; actual: number }[];
  } | null;
};

export const ROLE_LABEL: Record<Role, string> = {
  ANALYST: "Analyst",
  DEVELOPER: "Developer",
  BUYER: "Buyer",
  ADMIN: "Admin",
};
