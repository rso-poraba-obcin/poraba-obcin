// Load test of the public read side (requirement 20): opening the map and municipality profiles.
//
//   docker run --rm --network poraba-obcin_default -v ./loadtest:/loadtest grafana/k6:1.4.2 \
//     run -e NAME=before /loadtest/map-profile.js
//
// Three load levels run one after another, 20 seconds each. Every virtual user sends the next
// request as soon as the previous one is answered, so requests/s show the capacity of the system.
// The requests go through the UI's nginx, the same way as in a browser. The summary is printed
// and saved to loadtest/results/<NAME>.json.

import http from 'k6/http';
import { check } from 'k6';

const BASE = __ENV.BASE_URL || 'http://ui:8080';
const NAME = __ENV.NAME || 'latest';
const LEVELS = [5, 20, 50]; // virtual users
const SECONDS = 20;
const PAUSE = 3;
const ENDPOINTS = ['years', 'map', 'profile', 'recipients'];

const scenarios = {};
const thresholds = { http_req_failed: ['rate<0.01'], checks: ['rate>0.99'] };
LEVELS.forEach((vus, i) => {
  const scenario = `users_${vus}`;
  scenarios[scenario] = {
    executor: 'constant-vus',
    vus,
    duration: `${SECONDS}s`,
    startTime: `${i * (SECONDS + PAUSE)}s`,
    gracefulStop: '2s',
  };
  // k6 only keeps the numbers of a subgroup if a threshold mentions it; these always pass.
  thresholds[`http_reqs{scenario:${scenario}}`] = ['count>=0'];
  thresholds[`http_req_duration{scenario:${scenario}}`] = ['max>=0'];
  ENDPOINTS.forEach((e) => {
    thresholds[`http_req_duration{scenario:${scenario},endpoint:${e}}`] = ['max>=0'];
  });
});

export const options = {
  scenarios,
  thresholds,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max', 'count'],
};

function get(endpoint, path) {
  const res = http.get(`${BASE}/api/v1${path}`, { tags: { endpoint, name: endpoint } });
  check(res, { 'status is 200': (r) => r.status === 200 });
  return res;
}

export function setup() {
  const years = get('years', '/years').json().map((y) => y.year);
  const codes = get('map', `/municipalities?year=${years[0]}`).json().map((m) => m.sifra);
  return { years, codes };
}

const pick = (list) => list[Math.floor(Math.random() * list.length)];

// One visit: open the map, look at another year, open two municipalities.
export default function visit({ years, codes }) {
  get('years', '/years');
  get('map', `/municipalities?year=${years[years.length - 1]}`);
  get('map', `/municipalities?year=${pick(years)}`);
  for (let i = 0; i < 2; i += 1) {
    const code = pick(codes);
    const year = pick(years);
    get('profile', `/municipalities/${code}?year=${year}`);
    get('recipients', `/municipalities/${code}/recipients?year=${year}&limit=20`);
  }
}

export function handleSummary(data) {
  const rows = [];
  LEVELS.forEach((vus) => {
    const reqs = data.metrics[`http_reqs{scenario:users_${vus}}`].values.count;
    [''].concat(ENDPOINTS).forEach((e) => {
      const tag = e ? `,endpoint:${e}` : '';
      const v = data.metrics[`http_req_duration{scenario:users_${vus}${tag}}`].values;
      const round = (x) => Math.round(x * 10) / 10;
      rows.push({
        users: vus,
        endpoint: e || 'all',
        requests_per_second: e ? null : round(reqs / SECONDS),
        median_ms: round(v.med),
        p95_ms: round(v['p(95)']),
        p99_ms: round(v['p(99)']),
      });
    });
  });
  const failed = data.metrics.http_req_failed.values.rate;
  const line = (cells) => cells.map((c) => String(c === null ? '' : c).padStart(11)).join('');
  const text = [
    `\n${NAME}: failed requests ${(failed * 100).toFixed(2)} %`,
    line(['users', 'endpoint', 'req/s', 'median ms', 'p95 ms', 'p99 ms']),
    ...rows.map((r) => line(Object.values(r))),
  ].join('\n');
  return {
    stdout: `${text}\n`,
    [`/loadtest/results/${NAME}.json`]: JSON.stringify({ name: NAME, failed, rows }, null, 2),
  };
}
