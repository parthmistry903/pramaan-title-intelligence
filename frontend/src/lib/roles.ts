// The four roles in plain words, shared by the login page and the Overview (ARCHITECTURE §3, FR-12).
import type { IconName } from "@/components/Icon";
import type { Role } from "@/lib/api";

// One-click demo accounts: the same emails and password as backend/app/data/seed.py. Public by design.
export const DEMO_PASSWORD = "pramaan-demo";

export const ROLES: Record<Role, { label: string; icon: IconName; demoEmail: string; job: string; gives: string }> = {
  ANALYST: {
    label: "Analyst",
    icon: "analyst",
    demoEmail: "analyst@pramaan.demo",
    job: "Verify collateral title",
    gives: "Gap flags tied to their source records, a calibrated risk score and a SHAP audit trail.",
  },
  DEVELOPER: {
    label: "Developer",
    icon: "developer",
    demoEmail: "developer@pramaan.demo",
    job: "Assemble adjoining parcels",
    gives: "Contiguity checks, holdout parcels and a basket option price for the whole site.",
  },
  BUYER: {
    label: "Buyer",
    icon: "buyer",
    demoEmail: "buyer@pramaan.demo",
    job: "Check a seller's title",
    gives: "A plain-language scorecard, a clear cue to bring in an advocate, and a bayana sandbox.",
  },
  ADMIN: {
    label: "Admin",
    icon: "admin",
    demoEmail: "admin@pramaan.demo",
    job: "Seed, retrain and monitor",
    gives: "The admin console and the model card: data, retraining, latency and drift.",
  },
};
