// Numbers, money, dates and shares the way an Indian land record writes them: ₹12,99,67,000 and 29 Aug 1992 (§12).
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
export const percent = (p: number) => (p < 0.005 ? "<1%" : `${Math.round(p * 100)}%`);
