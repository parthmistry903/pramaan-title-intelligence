// k6 load test of the map's viewport API (NFR-1: p95 ≤ 200 ms at 100 concurrent users). `make loadtest` runs it in
// k6's Docker image on the Compose network, against the api service directly.
import { check, sleep } from "k6";
import http from "k6/http";

const API = __ENV.API || "http://api:8000/api/v1";

export const options = {
  scenarios: {
    map: { executor: "ramping-vus", stages: [{ duration: "10s", target: 100 }, { duration: "60s", target: 100 }] },
  },
  thresholds: { "http_req_duration{name:viewport}": ["p(95)<200"], http_req_failed: ["rate<0.01"] },
};

// Sign in once, then aim the viewports at real parcels: every parcel's centre, from the heatmap's own request
export function setup() {
  const login = http.post(
    `${API}/auth/login`,
    JSON.stringify({ email: "analyst@pramaan.demo", password: "pramaan-demo" }),
    { headers: { "Content-Type": "application/json" } },
  );
  const params = { headers: { Authorization: `Bearer ${login.cookies.pramaan_session[0].value}` } };
  const points = http.get(`${API}/parcels?bbox=-180,-90,180,90&shape=point`, params).json();
  return { params, centres: points.features.map((feature) => feature.geometry.coordinates) };
}

// One user: look at a random parcel through a 1280 × 800 window at a random zoom where the map draws polygons
// (12 to 17), then take a second before moving the map again
export default function ({ params, centres }) {
  const [lon, lat] = centres[Math.floor(Math.random() * centres.length)];
  const zoom = 12 + Math.random() * 5;
  const degrees = 360 / (512 * 2 ** zoom); // longitude per pixel (MapLibre's 512-pixel tiles)
  const [dLon, dLat] = [640 * degrees, 400 * degrees * Math.cos((lat * Math.PI) / 180)];
  const bbox = [lon - dLon, lat - dLat, lon + dLon, lat + dLat].map((n) => n.toFixed(5)).join(",");
  const response = http.get(`${API}/parcels?bbox=${bbox}`, { ...params, tags: { name: "viewport" } });
  check(response, { "200 with features": (r) => r.status === 200 && r.json("features").length > 0 });
  sleep(1);
}
