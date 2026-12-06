// Typed fetch for /api/v1 (same origin, through next.config.ts) with readable errors, plus SWR hooks (FR-12, §11).
import useSWR from "swr";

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

export const ROLE_LABEL: Record<Role, string> = {
  ANALYST: "Analyst",
  DEVELOPER: "Developer",
  BUYER: "Buyer",
  ADMIN: "Admin",
};
