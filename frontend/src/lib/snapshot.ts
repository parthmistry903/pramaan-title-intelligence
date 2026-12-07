// The snapshot site (P9): built with NEXT_PUBLIC_SNAPSHOT=1, the app is static and lib/api.ts asks this module instead of
// the API. It answers from the files `make snapshot` recorded from the real backend (public/snapshot/), and runs the
// escrow ledger in this tab with the lifecycle and money moves escrow.py exported. It computes no score, flag, price or
// assembly: it looks them up, and says so when a request was not recorded.
import type {
  Assembly,
  BasketQuote,
  Chain,
  Entry,
  Gaps,
  OptionDetail,
  OptionState,
  Parcel,
  Quote,
  Role,
  SearchHit,
  User,
  WhatIf,
} from "@/lib/api";
import { rupeesShort } from "@/lib/format";
import { DEMO_PASSWORD } from "@/lib/roles";

export const SNAPSHOT = process.env.NEXT_PUBLIC_SNAPSHOT === "1";
export const GITHUB = "https://github.com/parthmistry903/pramaan-title-intelligence";
export const CODESPACES = "https://codespaces.new/parthmistry903/pramaan-title-intelligence?quickstart=1";

type Account = "wallet" | "escrow" | "seller";
type Move = { debit: Account; credit: Account; amount: "premium" | "strike_less_premium" | "strike"; memo: string };
export type Meta = {
  model_version: string;
  seed: number;
  records_as_of: string;
  recorded_on: string; // the snapshot's frozen "today"
  commit: string;
  parcels: number;
  me: Record<Role, User>;
  search: SearchHit[]; // the showcase parcels, as GET /parcels/search answered for each
  site: number[];
  strike_percents: number[];
  terms: { days: number; expiry: string }[];
  starting_balance: string;
  accounts: Record<Account, string>; // "wallet:user:{}"
  escrow: Record<OptionState, Partial<Record<OptionState, Move[]>>>; // state → each allowed next state → its moves
};
type Issue = { premium_inr: string } | { detail: string }; // what POST /options answers about a quote
type Recorded = {
  parcel: Parcel;
  chain: Chain;
  gaps: Gaps;
  report: { sha256: string; body: string };
  whatif: Record<string, WhatIf>; // by the chosen cures, sorted and joined with commas
  quotes?: Record<string, { quote: Quote; issue: Issue }>; // by "strike|expiry"
};
type Site = { checks: Record<string, Assembly>; quotes: Record<string, BasketQuote> }; // "ids", "ids|share%|expiry"
type Body = Partial<{
  email: string;
  password: string;
  cures: string[];
  parcel_id: number;
  parcel_ids: number[];
  strike_inr: string;
  expiry_date: string;
  target_share: number;
  quote_id: string;
  to: OptionState;
  expected_version: number;
}>;

/** public/snapshot/meta.json, inlined at build time by next.config.ts */
export const RECORDED = (SNAPSHOT ? JSON.parse(process.env.SNAPSHOT_META ?? "null") : null) as Meta;

const LIVE = "Run Pramaan live (GitHub Codespaces or make up) for that.";
const json = (body: unknown, status = 200) =>
  new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const refuse = (status: number, detail: string) => json({ detail }, status);

const files = new Map<string, Promise<unknown>>();
/** A recorded file, fetched once; undefined when it was not recorded */
function load<T>(name: string) {
  if (!files.has(name)) {
    files.set(name, fetch(`/snapshot/${name}`).then((response) => (response.ok ? response.json() : undefined)));
  }
  return files.get(name) as Promise<T | undefined>;
}

// The signed-in demo role survives a reload of this tab; the deals below do not
const ROLE = "pramaan-snapshot-role";
let role: Role | null = null;
function me(): User | null {
  try {
    role ??= sessionStorage.getItem(ROLE) as Role | null;
  } catch {
    // storage is blocked: the role lives in memory only
  }
  return role ? RECORDED.me[role] : null;
}
function signIn(next: Role | null) {
  role = next;
  try {
    if (next) sessionStorage.setItem(ROLE, next);
    else sessionStorage.removeItem(ROLE);
  } catch {
    // as above
  }
}

// Background jobs: a recorded result, handed out under a job ID as the worker's would be
const jobs = new Map<string, unknown>();
function queue(result: unknown) {
  const id = `snapshot-${jobs.size + 1}`;
  jobs.set(id, result);
  return id;
}

/** What GET or POST /api/v1{path} answers, from the recording */
export async function snapshotFetch(path: string, init?: RequestInit): Promise<Response> {
  const url = new URL(path, "https://snapshot.invalid");
  const method = init?.method ?? "GET";
  const body: Body = init?.body ? JSON.parse(String(init.body)) : {};
  const key = new Headers(init?.headers).get("Idempotency-Key");
  const parts = url.pathname.split("/").filter(Boolean); // ["parcels", "12", "chain"]

  if (url.pathname === "/auth/login") {
    const found = Object.values(RECORDED.me).find((user) => user.email === body.email?.trim().toLowerCase());
    if (!found || body.password !== DEMO_PASSWORD) {
      return refuse(401, `This snapshot has the four demo accounts only (password ${DEMO_PASSWORD}). ${LIVE}`);
    }
    signIn(found.role);
    return json(found);
  }
  if (url.pathname === "/auth/logout") {
    signIn(null);
    return json(null, 204);
  }
  const user = me();
  if (!user) return refuse(401, "Not signed in");
  if (url.pathname === "/auth/me") return json(user);
  if (parts[0] === "jobs") {
    const done = jobs.has(parts[1]);
    return json({ job_id: parts[1], status: done ? "SUCCESS" : "PENDING", result: jobs.get(parts[1]) ?? null, error: null });
  }
  if (url.pathname === "/model/card") return json(await load("model-card.json"));
  if (parts[0] === "admin") {
    if (user.role !== "ADMIN") return refuse(403, "This needs the Admin role");
    if (method === "POST") {
      return refuse(501, `Retraining trains on the worker and re-scores all ${RECORDED.parcels} parcels. ${LIVE}`);
    }
    return json(await load(`admin/${parts[1]}.json`));
  }
  if (parts[0] === "parcels") return parcels(url, parts, method, body);
  if (parts[0] === "assembly") return assembly(parts[1], body);
  if (parts[0] === "options") {
    if (key && replies.has(key)) return replies.get(key)!.clone(); // a retried request gets its first answer (NFR-4)
    const answer = await options(parts, method, body, user);
    if (key && answer.ok) replies.set(key, answer.clone());
    return answer;
  }
  return refuse(404, `Not in this snapshot. ${LIVE}`);
}

async function parcels(url: URL, parts: string[], method: string, body: Body) {
  if (url.pathname === "/parcels/zones") return json(await load("world/zones.json"));
  if (url.pathname === "/parcels/search") return json(search(url.searchParams.get("q") ?? ""));
  if (url.pathname === "/parcels") {
    if (url.searchParams.get("shape") === "point") return json(await load("world/points.json"));
    return json(await viewport((url.searchParams.get("bbox") ?? "").split(",").map(Number)));
  }
  const [, id, section] = parts;
  const record = await load<Recorded>(`parcels/${Number(id)}.json`);
  if (!record) {
    return refuse(404, `This parcel's dossier was not recorded; the bright parcels on the map have theirs. ${LIVE}`);
  }
  if (method === "GET") {
    if (section === "report") {
      return new Response(record.report.body, { headers: { "X-Report-SHA256": record.report.sha256 } });
    }
    return json(section === "chain" ? record.chain : section === "gaps" ? record.gaps : record.parcel);
  }
  if (section === "whatif") {
    const answer = record.whatif[[...(body.cures ?? [])].sort().join(",")];
    return answer ? json(answer) : refuse(422, "These cures were not recorded together.");
  }
  if (section === "score") return json({ job_id: queue(record.parcel.risk) }, 202); // deterministic: the same score
  return refuse(404, `Not in this snapshot. ${LIVE}`);
}

/** GET /parcels/search's rule over the recorded parcels: every word is a ULPIN prefix (6+ digits), a survey number
 * ("12" also finds 12/1) or part of a village name; at most 8 hits */
function search(q: string) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (hit: SearchHit, word: string) =>
    (word.length >= 6 && hit.ulpin.startsWith(word)) ||
    hit.survey_no === word ||
    hit.survey_no.startsWith(`${word}/`) ||
    hit.village.toLowerCase().includes(word);
  return RECORDED.search.filter((hit) => words.every((word) => matches(hit, word))).slice(0, 8);
}

type Feature = { id: number; geometry: { coordinates: number[][][] }; properties: Record<string, unknown> };
let world: Promise<{ feature: Feature; box: number[] }[]> | null = null;
/** The recorded map's parcels whose bounding box meets the view's, each marked if its dossier was recorded */
async function viewport([west, south, east, north]: number[]) {
  world ??= load<{ features: Feature[] }>("world/polygons.json").then((collection) => {
    const recorded = new Set(RECORDED.search.map((hit) => hit.id));
    return (collection?.features ?? []).map((feature) => {
      const [lons, lats] = [0, 1].map((axis) => feature.geometry.coordinates[0].map((point) => point[axis]));
      feature.properties.recorded = recorded.has(feature.id);
      return { feature, box: [Math.min(...lons), Math.min(...lats), Math.max(...lons), Math.max(...lats)] };
    });
  });
  const inView = ({ box }: { box: number[] }) => box[0] <= east && box[2] >= west && box[1] <= north && box[3] >= south;
  return { type: "FeatureCollection", features: (await world).filter(inView).map(({ feature }) => feature) };
}

async function assembly(action: string, body: Body) {
  const site = (await load<Site>("assembly.json")) ?? { checks: {}, quotes: {} };
  const ids = [...(body.parcel_ids ?? [])].sort((a, b) => a - b).join(",");
  if (action === "check") {
    const found = site.checks[ids];
    return found ? json(found) : refuse(404, `This snapshot recorded one site (Jejuri, surveys 33 to 37). ${LIVE}`);
  }
  const quote = site.quotes[`${ids}|${Math.round((body.target_share ?? 0) * 100)}|${body.expiry_date}`];
  return quote ? json({ job_id: queue(quote) }, 202) : refuse(422, "This share and last day were not recorded.");
}

// ---- The escrow ledger, in this tab. A recorded quote becomes an option, and each move books the legs escrow.py
// exported for it. Money is counted in paise, so floating point loses no rupee. The clock stays at the recording day,
// before every recorded expiry, so the moves allowed are the lifecycle's own (escrow.allowed). ----

const deals: OptionDetail[] = [];
const ledger: (Entry & { option_id: number })[] = [];
const replies = new Map<string, Response>(); // Idempotency-Key → its first answer
const quoted = new Map<string, { quote: Quote; issue: Issue }>(); // job ID → the recorded quote behind it

const paise = (rupees: string) => Math.round(Number(rupees) * 100);
const inRupees = (amount: number) => (amount / 100).toFixed(2);
const allowed = (state: OptionState) => Object.keys(RECORDED.escrow[state]) as OptionState[];
const account = (kind: Account, id: number) => RECORDED.accounts[kind].replace("{}", String(id));

/** Debits − credits of the user's wallet: the starting balance the seed posts, then this tab's legs */
function balance(user: User) {
  const wallet = account("wallet", user.id);
  const legs = ledger.filter((leg) => leg.account === wallet);
  return legs.reduce((sum, leg) => sum + paise(leg.debit_inr) - paise(leg.credit_inr), paise(RECORDED.starting_balance));
}

async function options(parts: string[], method: string, body: Body, user: User) {
  const now = new Date().toISOString();
  const mine = deals.filter((deal) => deal.holder_id === user.id);
  const deal = mine.find((option) => option.id === Number(parts[1]));
  if (method === "GET") {
    if (!parts[1]) return json({ balance_inr: inRupees(balance(user)), options: [...mine].reverse() });
    return deal ? json(deal) : refuse(404, "No option of yours with this ID");
  }
  if (parts[1] === "quote") {
    const record = await load<Recorded>(`parcels/${body.parcel_id}.json`);
    const recorded = record?.quotes?.[`${body.strike_inr}|${body.expiry_date}`];
    if (!recorded) return refuse(422, "This strike and last day were not recorded: choose one of the listed ones.");
    const id = queue({ ...recorded.quote, holder_id: user.id }); // a quote belongs to whoever asked for it
    quoted.set(id, recorded);
    return json({ job_id: id }, 202);
  }
  if (!parts[1]) return issue(body, user, now);
  if (!deal) return refuse(404, "No option of yours with this ID");
  const to = body.to!;
  if (deal.version !== body.expected_version) {
    return refuse(409, `This option changed since you read it: it is now ${deal.state}, version ${deal.version}`);
  }
  const moves = RECORDED.escrow[deal.state][to];
  if (!moves) return refuse(409, `An option that is ${deal.state} cannot become ${to}`);
  const [strike, premium] = [paise(deal.strike_inr), paise(deal.premium_inr)];
  const amounts = { premium, strike, strike_less_premium: strike - premium };
  const owners = { wallet: user.id, escrow: deal.id, seller: deal.seller_party_id };
  const needed = moves.filter((move) => move.credit === "wallet").reduce((sum, move) => sum + amounts[move.amount], 0);
  if (needed > balance(user)) {
    const [need, have] = [needed, balance(user)].map((amount) => rupeesShort(amount / 100));
    return refuse(422, `Not enough virtual funds: this needs ${need}; your wallet holds ${have}`);
  }
  const txn_id = crypto.randomUUID();
  for (const move of moves) {
    const [leg, sum] = [{ txn_id, option_id: deal.id, memo: move.memo, created_at: now }, inRupees(amounts[move.amount])];
    ledger.push({ ...leg, account: account(move.debit, owners[move.debit]), debit_inr: sum, credit_inr: "0.00" });
    ledger.push({ ...leg, account: account(move.credit, owners[move.credit]), debit_inr: "0.00", credit_inr: sum });
  }
  Object.assign(deal, { state: to, version: deal.version + 1, updated_at: now, allowed: allowed(to) });
  deal.history = [...deal.history, { state: to, version: deal.version, at: now }];
  deal.entries = ledger.filter((leg) => leg.option_id === deal.id);
  return json(deal);
}

/** POST /options: an option from a recorded quote, at the premium the backend set for it (or its 422) */
function issue(body: Body, user: User, now: string) {
  const recorded = quoted.get(body.quote_id ?? "");
  if (!recorded) return refuse(404, "No finished quote of yours with this ID: price the parcel again");
  if ("detail" in recorded.issue) return refuse(422, recorded.issue.detail);
  const quote = { ...recorded.quote, holder_id: user.id };
  const deal: OptionDetail = {
    id: deals.length + 1,
    kind: "SINGLE",
    parcel_ids: [quote.parcel_id],
    holder_id: user.id,
    seller_party_id: quote.seller_party_id,
    strike_inr: quote.strike_inr,
    premium_inr: recorded.issue.premium_inr,
    expiry_date: quote.expiry_date,
    state: "ISSUED",
    version: 1,
    quote,
    history: [{ state: "ISSUED", version: 1, at: now }],
    created_at: now,
    updated_at: now,
    allowed: allowed("ISSUED"),
    entries: [],
  };
  deals.push(deal);
  return json(deal, 201);
}
