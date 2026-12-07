// A flag severity or a risk tier as a coloured chip that always carries its name (§12: colour never stands alone).
import type { RiskTier, Severity } from "@/lib/api";

export const SEVERITY_LABEL: Record<Severity, string> = { HIGH: "High", MEDIUM: "Medium", LOW: "Low" };
export const TIER_LABEL: Record<RiskTier, string> = {
  HIGH: "High risk",
  MEDIUM: "Medium risk",
  LOW: "Low risk",
  UNCLEAR: "Unclear",
};

export function SeverityChip({ severity }: { severity: Severity | null }) {
  if (!severity) return <span className="tier tier-none">No flags</span>;
  return <span className={`tier tier-${severity.toLowerCase()}`}>{SEVERITY_LABEL[severity]}</span>;
}

/** UNCLEAR is neutral and dashed (thin evidence, not a score); null means the parcel has not been scored yet */
export function RiskChip({ tier }: { tier: RiskTier | null }) {
  if (!tier) return <span className="tier tier-none">Not scored</span>;
  return <span className={`tier tier-${tier.toLowerCase()}`}>{TIER_LABEL[tier]}</span>;
}
