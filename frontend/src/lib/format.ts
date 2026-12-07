// Numbers, money, dates and shares the way an Indian land record writes them: ₹12,99,67,000 and 29 Aug 1992 (§12);
// and each flag in plain words.
import type { FlagCode } from "@/lib/api";

const RUPEES = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const RUPEES_SHORT = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  notation: "compact",
  maximumFractionDigits: 1,
});
const WHOLE = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
// Dates arrive as "YYYY-MM-DD", which JavaScript reads as UTC midnight; formatting in UTC keeps the same day
const DAY = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const MOMENT = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });

export const rupees = (amount: string | number) => RUPEES.format(Number(amount));
export const rupeesShort = (amount: string | number) => RUPEES_SHORT.format(Number(amount)); // ₹2.7Cr, ₹4.5L
export const sqm = (area: number) => `${WHOLE.format(area)} m²`;
export const day = (iso: string) => DAY.format(new Date(iso));
export const moment = (iso: string) => MOMENT.format(new Date(iso)); // a timestamp, in the reader's own time zone

/** The local date `months` months and `days` days from today, as a date input's YYYY-MM-DD value */
export function isoDay(months: number, days: number) {
  const date = new Date();
  date.setMonth(date.getMonth() + months, date.getDate() + days);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}
export const percent = (p: number) => (p < 0.005 ? "<1%" : `${Math.round(p * 100)}%`);
export const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** A probability as a natural frequency, which lay readers judge more reliably than a percentage: "about 3 in 10" */
export function inTen(p: number) {
  const n = Math.round(p * 10);
  return n === 0 ? "fewer than 1 in 10" : n === 10 ? "nearly 10 in 10" : `about ${n} in 10`;
}

/** Each flag in plain words, and how to read its value (ARCHITECTURE §9) */
export const FLAGS: Record<FlagCode, [title: string, value: (v: number) => string]> = {
  BROKEN_LINK: ["Broken link in the chain", (v) => count(v, "party differs", "parties differ")],
  EXCLUDED_HEIR: ["Legal heir left out", (v) => count(v, "heir", "heirs")],
  UNRELEASED_CHARGE: ["Sold while mortgaged", rupees],
  CIRCULAR_FLIP: ["Circular flip", (v) => `${v} years`],
  RAPID_FLIP: ["Rapid flip", (v) => count(v, "day", "days")],
  ACTIVE_CHARGE: ["Active loan", rupees],
  SHORT_HISTORY: ["Short history", (v) => `${v} years`],
  LIEN_MISMATCH: ["Loan missing from the EC", rupees],
  RESTRICTED_OVERLAP: ["Restricted land", (v) => `${v}% of the parcel`],
  MUTATION_LAG: ["Late mutation", (v) => `${v} months`],
  ROR_MISMATCH: ["RoR not updated", (v) => count(v, "holder differs", "holders differ")],
  AREA_VARIANCE: ["Area mismatch", (v) => `${v}%`],
};
