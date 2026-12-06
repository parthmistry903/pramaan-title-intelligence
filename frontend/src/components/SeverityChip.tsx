// A flag severity as a coloured chip that always carries its name (§12: colour never stands alone).
import type { Severity } from "@/lib/api";

export const SEVERITY_LABEL: Record<Severity, string> = { HIGH: "High", MEDIUM: "Medium", LOW: "Low" };

export function SeverityChip({ severity }: { severity: Severity | null }) {
  if (!severity) return <span className="tier tier-none">No flags</span>;
  return <span className={`tier tier-${severity.toLowerCase()}`}>{SEVERITY_LABEL[severity]}</span>;
}
