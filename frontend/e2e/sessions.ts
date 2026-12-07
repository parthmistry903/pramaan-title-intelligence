// Where auth.setup.ts keeps each role's signed-in session (git-ignored), for the specs that reuse it.
import path from "node:path";

export const ROLES = ["analyst", "developer", "buyer", "admin"] as const;
export type DemoRole = (typeof ROLES)[number];

export const session = (role: DemoRole) => path.join(__dirname, ".auth", `${role}.json`);
