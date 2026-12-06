// Typed fetch for /api/v1 (same origin, through next.config.ts) with readable errors, SWR hooks and the API's types
// (FR-12, §11).
import type { Polygon } from "geojson"; // GeoJSON's types, installed with maplibre-gl
import useSWR, { type SWRConfiguration } from "swr";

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
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    throw new ApiError(0, "Cannot reach Pramaan. Check your connection and try again.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, errorMessage(response.status, body?.detail));
  }
  return response.status === 204 ? (undefined as T) : response.json();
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

/** A feature of GET /parcels (polygons): the map summary that colours it */
export type MapParcel = {
  id: number;
  ulpin: string;
  village: string;
  survey_no: string;
  flag_count: number;
  worst_severity: Severity | null;
};

/** GET /parcels/{id}: the RoR entry, polygon, holders and map summary */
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

/** GET /parcels/search */
export type SearchHit = Omit<MapParcel, "flag_count"> & { center: [number, number] | null };

export const ROLE_LABEL: Record<Role, string> = {
  ANALYST: "Analyst",
  DEVELOPER: "Developer",
  BUYER: "Buyer",
  ADMIN: "Admin",
};
