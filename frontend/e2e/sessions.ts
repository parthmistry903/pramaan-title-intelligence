// Where auth.setup.ts keeps each role's signed-in session (git-ignored), for the specs that reuse it.
import path from "node:path";

export const session = (role: "analyst" | "buyer") => path.join(__dirname, ".auth", `${role}.json`);
