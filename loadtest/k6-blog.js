// k6 load test for MHBlogs: browse (home, list, search, post, API list),
// log in (JWT, once per virtual user) and like/unlike a post (a write).
//
//   k6 run -e BASE_URL=https://staging.example.com -e VUS=50 loadtest/k6-blog.js
//
// Needs verified users USER_PREFIX0@USER_DOMAIN ... (USER_COUNT of them) with
// password USER_PASSWORD. Run it against a local or staging copy with DRF
// throttling off, never the public demo: it writes likes, and the per-IP
// throttles and login limits would (correctly) answer 429.
import http from 'k6/http';
import { check, group, sleep } from 'k6';
import { Rate, Trend } from 'k6/metrics';

const BASE = (__ENV.BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
const VUS = parseInt(__ENV.VUS || '50', 10);
const USERS = parseInt(__ENV.USER_COUNT || '60', 10);
const PREFIX = __ENV.USER_PREFIX || 'bench';
const DOMAIN = __ENV.USER_DOMAIN || 'x.com';
const PASSWORD = __ENV.USER_PASSWORD || 'DemoPass123!';
// vu: every virtual user logs in on its first iteration (a login storm while
// ramping up). setup: users log in once before the test, like visitors who
// are already signed in.
const LOGIN_MODE = __ENV.LOGIN_MODE || 'vu';

export const errors = new Rate('errors');
const endpoints = {};
for (const name of ['home', 'blog_list', 'blog_page', 'search', 'post_detail', 'api_list', 'login', 'like']) {
  endpoints[name] = new Trend(`t_${name}`, true);
}

export const options = {
  scenarios: {
    browse: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: __ENV.RAMP || '20s', target: VUS },
        { duration: __ENV.HOLD || '40s', target: VUS },
        { duration: '5s', target: 0 },
      ],
      gracefulRampDown: '10s',
    },
  },
  thresholds: {
    http_req_duration: ['p(95)<800'],
    errors: ['rate<0.01'],
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'max'],
};

function login(index) {
  const user = `${PREFIX}${index % USERS}@${DOMAIN}`;
  return http.post(`${BASE}/api/token/`, JSON.stringify({ email: user, password: PASSWORD }),
    { headers: { 'Content-Type': 'application/json' }, tags: { name: 'login' } });
}

export function setup() {
  const res = http.get(`${BASE}/api/blogs/?page_size=100`);
  const slugs = res.json('results').map((p) => p.slug);
  const tokens = [];
  if (LOGIN_MODE === 'setup') {
    for (let i = 0; i < USERS; i++) { tokens.push(login(i).json('access')); }
  }
  return { slugs, tokens };
}

function hit(name, res, expected = 200) {
  endpoints[name].add(res.timings.duration);
  const ok = check(res, { [`${name} ${expected}`]: (r) => r.status === expected });
  errors.add(!ok);
  return ok;
}

let token = null;

export default function (data) {
  const slug = data.slugs[Math.floor(Math.random() * data.slugs.length)];

  group('browse', () => {
    hit('home', http.get(`${BASE}/`, { tags: { name: 'home' } }));
    hit('blog_list', http.get(`${BASE}/blogs/`, { tags: { name: 'blog_list' } }));
    const page = 1 + Math.floor(Math.random() * 20);
    hit('blog_page', http.get(`${BASE}/blogs/?page=${page}`, { tags: { name: 'blog_page' } }));
    hit('post_detail', http.get(`${BASE}/blogs/${slug}/`, { tags: { name: 'post_detail' } }));
    hit('api_list', http.get(`${BASE}/api/blogs/`, { tags: { name: 'api_list' } }));
    if (Math.random() < 0.3) {
      const words = ['django', 'redis', 'docker', 'caching', 'api', 'celery'];
      const q = words[Math.floor(Math.random() * words.length)];
      hit('search', http.get(`${BASE}/blogs/?search=${q}`, { tags: { name: 'search' } }));
    }
  });

  group('login and like', () => {
    if (!token && data.tokens.length) {
      token = data.tokens[(__VU - 1) % data.tokens.length];
    }
    if (!token) {
      const res = login(__VU - 1);
      if (hit('login', res)) { token = res.json('access'); }
    }
    if (token) {
      const res = http.post(`${BASE}/api/blogs/${slug}/like/`, null,
        { headers: { Authorization: `Bearer ${token}` }, tags: { name: 'like' } });
      hit('like', res);
    }
  });

  sleep(1 + Math.random() * 2);   // think time
}
