import { timingSafeEqual } from 'node:crypto';
import { Pool } from 'pg';
import { attachDatabasePool } from '@neon/functions';

const databaseUrl = process.env.DATABASE_URL;
const accessToken = process.env.SIFT_ACCESS_TOKEN;
const allowedOrigins = new Set((process.env.SIFT_ORIGIN || '').split(',').map(value => value.trim()).filter(Boolean));
if (!databaseUrl) throw new Error('DATABASE_URL is required');
if (!accessToken) throw new Error('SIFT_ACCESS_TOKEN is required');
if (!allowedOrigins.size) throw new Error('SIFT_ORIGIN is required');
const pool = new Pool({ connectionString: databaseUrl, options: '-c search_path=sift,public', max: 5 });
attachDatabasePool(pool);

function json(value, status = 200, origin = null) {
  const headers = { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' };
  if (origin && allowedOrigins.has(origin)) {
    headers['access-control-allow-origin'] = origin;
    headers.vary = 'Origin';
  }
  return new Response(JSON.stringify(value), { status, headers });
}

function authorized(request) {
  const provided = request.headers.get('authorization')?.replace(/^Bearer /, '') || '';
  const a = Buffer.from(provided);
  const b = Buffer.from(accessToken);
  return a.length === b.length && timingSafeEqual(a, b);
}

function keyFor(link) {
  const url = new URL(link);
  url.hash = '';
  for (const key of [...url.searchParams.keys()]) {
    if (/^(utm_|mtm_|hsa_)/i.test(key) ||
        ['fbclid', 'gclid', 'msclkid', 'mc_eid', 'yclid', '_hsenc', '_hsmi', 'igsh', 'si'].includes(key.toLowerCase())) {
      url.searchParams.delete(key);
    }
  }
  return url.toString();
}

async function itemFor(link) {
  const result = await pool.query(
    "SELECT item FROM digests, jsonb_array_elements(payload->'items') AS item " +
    "WHERE item->>'link' = $1 LIMIT 1", [link]
  );
  if (result.rows[0]?.item) return result.rows[0].item;
  const saved = await pool.query('SELECT item FROM stars WHERE url_key = $1', [keyFor(link)]);
  return saved.rows[0]?.item;
}

export default {
  async fetch(request) {
    const origin = request.headers.get('origin');
    if (origin && !allowedOrigins.has(origin)) return json({ error: 'Forbidden origin' }, 403);
    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: {
        'access-control-allow-origin': origin,
        'access-control-allow-methods': 'GET, POST, PUT, DELETE, OPTIONS',
        'access-control-allow-headers': 'Authorization, Content-Type',
        'access-control-max-age': '3600',
        vary: 'Origin',
      } });
    }
    if (!authorized(request)) return json({ error: 'Unauthorized' }, 401, origin);
    const path = new URL(request.url).pathname.replace(/\/$/, '');
    try {
      if (request.method === 'GET' && path === '/digest') {
        const latest = await pool.query('SELECT day::text AS day, payload FROM digests ORDER BY day DESC LIMIT 1');
        const stars = await pool.query('SELECT url_key FROM stars');
        const feedback = await pool.query('SELECT url_key, interest FROM interest_feedback');
        return json({ day: latest.rows[0]?.day || null, items: latest.rows[0]?.payload?.items || [],
          stars: stars.rows.map(row => row.url_key), feedback: Object.fromEntries(feedback.rows.map(row => [row.url_key, row.interest])) }, 200, origin);
      }
      if (request.method === 'GET' && path === '/stars') {
        const result = await pool.query('SELECT item FROM stars ORDER BY starred_at DESC');
        return json({ items: result.rows.map(row => row.item) }, 200, origin);
      }
      if (path === '/taste') {
        if (request.method === 'GET') {
          const result = await pool.query("SELECT value FROM settings WHERE key = 'taste'");
          return json({ taste: result.rows[0]?.value || '' }, 200, origin);
        }
        if (request.method === 'PUT') {
          const body = await request.json();
          if (typeof body.taste !== 'string' || body.taste.length > 4000) return json({ error: 'Taste must be under 4000 characters' }, 400, origin);
          await pool.query("INSERT INTO settings (key, value) VALUES ('taste', $1) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", [body.taste]);
          return json({ taste: body.taste }, 200, origin);
        }
      }
      if (path === '/prompt') {
        if (request.method === 'GET') {
          const result = await pool.query("SELECT value FROM settings WHERE key = 'prompt'");
          return json({ prompt: result.rows[0]?.value || '' }, 200, origin);
        }
        if (request.method === 'PUT') {
          const body = await request.json();
          if (typeof body.prompt !== 'string' || !body.prompt.trim() || body.prompt.length > 8000) {
            return json({ error: 'Prompt must contain 1–8000 characters' }, 400, origin);
          }
          const prompt = body.prompt.trim();
          await pool.query("INSERT INTO settings (key, value) VALUES ('prompt', $1) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", [prompt]);
          return json({ prompt }, 200, origin);
        }
      }
      if (request.method === 'POST' && path === '/feedback') {
        const body = await request.json();
        if (typeof body.link !== 'string' || !['interested', 'not_interested', null].includes(body.interest)) return json({ error: 'Invalid feedback' }, 400, origin);
        const item = await itemFor(body.link);
        if (!item) return json({ error: 'Article not found' }, 404, origin);
        const key = keyFor(body.link);
        if (body.interest === null) await pool.query('DELETE FROM interest_feedback WHERE url_key = $1', [key]);
        else await pool.query(
          'INSERT INTO interest_feedback (url_key, title, original_url, interest) VALUES ($1, $2, $3, $4) ' +
          'ON CONFLICT (url_key) DO UPDATE SET title = EXCLUDED.title, original_url = EXCLUDED.original_url, interest = EXCLUDED.interest, updated_at = now()',
          [key, item.title, body.link, body.interest]
        );
        return json({ link: body.link, interest: body.interest }, 200, origin);
      }
      if (request.method === 'POST' && path === '/star') {
        const body = await request.json();
        if (typeof body.link !== 'string' || typeof body.starred !== 'boolean') return json({ error: 'Invalid star' }, 400, origin);
        const item = await itemFor(body.link);
        if (!item) return json({ error: 'Article not found' }, 404, origin);
        const key = keyFor(body.link);
        if (body.starred) await pool.query('INSERT INTO stars (url_key, item) VALUES ($1, $2) ON CONFLICT (url_key) DO UPDATE SET item = EXCLUDED.item', [key, item]);
        else await pool.query('DELETE FROM stars WHERE url_key = $1', [key]);
        return json({ link: body.link, starred: body.starred }, 200, origin);
      }
      return json({ error: 'Not found' }, 404, origin);
    } catch (error) {
      console.error(error);
      return json({ error: 'Request failed' }, 500, origin);
    }
  },
};
