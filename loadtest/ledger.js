// k6 concurrency run on the escrow ledger (NFR-4, NFR-5): 50 clients pay the same bayana at the same instant with one
// Idempotency-Key, and must all get the same answer while the ledger records the payment once; then 50 clients race to
// move one option with keys of their own, and exactly one may win. `make loadtest` runs it after the map's test.
import { check, sleep } from "k6";
import { Counter } from "k6/metrics";
import http from "k6/http";

const API = __ENV.API || "http://api:8000/api/v1";
const CLIENTS = 50;
const KILLARI = "76.593,18.060,76.614,18.081"; // the cheapest village: each run pays two small bayanas
const wins = new Counter("race_wins");
const conflicts = new Counter("race_conflicts");
http.setResponseCallback(http.expectedStatuses({ min: 200, max: 399 }, 409)); // the race's losers are told 409: expected

export const options = {
  scenarios: {
    replay: { executor: "per-vu-iterations", vus: CLIENTS, iterations: 1, exec: "replay" },
    race: { executor: "per-vu-iterations", vus: CLIENTS, iterations: 1, exec: "race", startTime: "5s" },
  },
  thresholds: { checks: ["rate==1"], race_wins: ["count==1"], race_conflicts: [`count==${CLIENTS - 1}`] },
};

// The buyer prices a low-risk parcel once and issues two options from that quote, one for each scenario
export function setup() {
  const login = http.post(
    `${API}/auth/login`,
    JSON.stringify({ email: "buyer@pramaan.demo", password: "pramaan-demo" }),
    { headers: { "Content-Type": "application/json" } },
  );
  const headers = { Authorization: `Bearer ${login.cookies.pramaan_session[0].value}`, "Content-Type": "application/json" };
  const { features } = http.get(`${API}/parcels?bbox=${KILLARI}`, { headers }).json();
  const parcel = features.find((feature) => feature.properties.risk_tier === "LOW").id;
  const quote = http.post(`${API}/options/quote`, JSON.stringify({ parcel_id: parcel }), { headers }).json("job_id");
  while (http.get(`${API}/jobs/${quote}`, { headers }).json("status") !== "SUCCESS") sleep(0.2);
  const issue = (name) =>
    http.post(`${API}/options`, JSON.stringify({ quote_id: quote }), {
      headers: { ...headers, "Idempotency-Key": `k6-${name}-${quote}` },
    }).json("id");
  // Every client waits for the same instant, so the requests arrive together
  return { headers, replayed: issue("replayed"), raced: issue("raced"), at: Date.now() + 3000 };
}

/** Pay the option's bayana into escrow at the instant `at` (ms) */
function pay(data, option, key, at) {
  sleep(Math.max(0, at - Date.now()) / 1000);
  const body = JSON.stringify({ to: "ESCROW_LOCKED", expected_version: 1 });
  return http.post(`${API}/options/${option}/transition`, body, { headers: { ...data.headers, "Idempotency-Key": key } });
}

export function replay(data) {
  const response = pay(data, data.replayed, `k6-pay-${data.replayed}`, data.at); // the same key from every client
  check(response, { "a replay gets the first answer": (r) => r.status === 200 && r.json("version") === 2 });
}

export function race(data) {
  const response = pay(data, data.raced, `k6-race-${data.raced}-${__VU}`, data.at + 5000); // a key of its own
  if (response.status === 200) wins.add(1);
  check(response, { "one move wins, the rest are told it changed (409)": (r) => [200, 409].includes(r.status) });
  if (response.status === 409) conflicts.add(1);
}

// Each option's ledger: one payment of two balanced legs, however many requests arrived
export function teardown(data) {
  for (const option of [data.replayed, data.raced]) {
    const { entries, premium_inr } = http.get(`${API}/options/${option}`, { headers: data.headers }).json();
    const total = (side) => entries.reduce((sum, leg) => sum + Number(leg[side]), 0);
    check(entries, {
      "one payment: two legs in one transaction": (legs) => legs.length === 2 && legs[0].txn_id === legs[1].txn_id,
      "debits equal credits, the bayana": () => total("debit_inr") === total("credit_inr") &&
        total("debit_inr") === Number(premium_inr),
    });
  }
}
