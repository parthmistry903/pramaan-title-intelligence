// The snapshot site's term pickers (P9): the strikes and last days `make snapshot` priced, in place of the live app's free
// inputs, because a static site can only show prices the backend recorded.
import { day, rupees } from "@/lib/format";
import { RECORDED } from "@/lib/snapshot";

type Pick = { id: string; value: string; onChange: (value: string) => void };

/** The strike as a share of the parcel's value: the same rupee amounts the recorder sent */
export function StrikeSelect({ id, value, onChange, worth }: Pick & { worth: number }) {
  return (
    <select id={id} className="input mono" value={value} onChange={(event) => onChange(event.target.value)}>
      {RECORDED.strike_percents.map((pct) => {
        const strike = String(Math.round((worth * pct) / 100));
        return (
          <option key={pct} value={strike}>
            {rupees(strike)} · {pct}% of the value
          </option>
        );
      })}
    </select>
  );
}

export function ExpirySelect({ id, value, onChange }: Pick) {
  return (
    <select id={id} className="input" value={value} onChange={(event) => onChange(event.target.value)}>
      {RECORDED.terms.map(({ days, expiry }) => (
        <option key={expiry} value={expiry}>
          {day(expiry)} · {Math.round(days / 30.4)} months
        </option>
      ))}
    </select>
  );
}
