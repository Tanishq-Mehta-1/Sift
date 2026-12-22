import { timingSafeEqual } from 'node:crypto';
import { isIP } from 'node:net';
import { Pool } from 'pg';
import { attachDatabasePool } from '@neon/functions';

const databaseUrl = process.env.DATABASE_URL;
const accessToken = process.env.SIFT_ACCESS_TOKEN;
const allowedOrigins = new Set((process.env.SIFT_ORIGIN || '').split(',').map(value => value.trim()).filter(Boolean));
const DEFAULT_SOURCES = [
  'https://magazine.sebastianraschka.com/feed',
  'https://spectrum.ieee.org/feeds/feed.rss',
];
const MAX_FEED_BYTES = 1_000_000;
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

function sourceUrl(value) {
  let url;
  try { url = new URL(value); }
  catch { throw new Error('Enter a valid RSS or Atom feed URL.'); }
  const hostname = url.hostname.toLowerCase().replace(/^\[|\]$/g, '');
  const localName = hostname === 'localhost' || hostname.endsWith('.localhost') ||
    hostname.endsWith('.local') || hostname.endsWith('.internal');
  const addressVersion = isIP(hostname);
  let privateAddress = addressVersion === 6 &&
    (hostname === '::' || hostname === '::1' || /^(fc|fd|fe[89ab])/i.test(hostname));
  if (addressVersion === 4) {
    const [a, b] = hostname.split('.').map(Number);
    privateAddress = a === 0 || a === 10 || a === 127 ||
      (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168) || (a === 100 && b >= 64 && b <= 127) || a >= 224;
  }
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || localName || privateAddress) {
    throw new Error('Use a public HTTP or HTTPS feed URL.');
  }
  url.hash = '';
  return url.toString();
}

async function validateFeed(url) {
  let response;
  try {
    response = await fetch(url, {
      headers: { accept: 'application/atom+xml, application/rss+xml, application/xml, text/xml' },
      redirect: 'error',
      signal: AbortSignal.timeout(8000),
    });
  } catch {
    throw new Error('Could not fetch that feed URL. Use a direct, reachable feed URL.');
  }
  if (!response.ok) throw new Error(`Feed returned HTTP ${response.status}.`);
  const contentLength = Number(response.headers.get('content-length') || 0);
  if (contentLength > MAX_FEED_BYTES) throw new Error('Feed is larger than 1 MB.');
  const body = new Uint8Array(await response.arrayBuffer());
  if (body.byteLength > MAX_FEED_BYTES) throw new Error('Feed is larger than 1 MB.');
  const xml = new TextDecoder().decode(body).replace(/^\uFEFF/, '').trimStart();
  const document = xml.replace(/^<\?xml[\s\S]*?\?>\s*/i, '').replace(/^(?:<!--[^]*?-->\s*)+/, '');
  const root = /^<([A-Za-z][A-Za-z0-9_.:-]*)\b([^>]*)>/.exec(document);
  if (!root) throw new Error('URL did not return an RSS or Atom document.');
  const name = root[1].toLowerCase();
  const attributes = root[2];
  const isRss = name === 'rss' && /<channel\b/i.test(document);
  const isAtom = name.endsWith(':feed') || name === 'feed';
  const hasAtomNamespace = /xmlns(?::[A-Za-z0-9_-]+)?=["']http:\/\/www\.w3\.org\/2005\/Atom["']/i.test(attributes);
  const isRdf = name.endsWith(':rdf') && /xmlns:rdf=["']http:\/\/www\.w3\.org\/1999\/02\/22-rdf-syntax-ns#["']/i.test(attributes);
  if (!isRss && !(isAtom && hasAtomNamespace) && !isRdf) {
    throw new Error('URL must return an RSS or Atom feed supported by feedparser.');
  }
}

async function getSources() {
  const result = await pool.query("SELECT value FROM settings WHERE key = 'sources'");
  if (!result.rows[0]) return DEFAULT_SOURCES;
  const value = JSON.parse(result.rows[0].value);
  if (!Array.isArray(value) || !value.every(source => typeof source === 'string')) {
    throw new Error('Stored feed sources are invalid.');
  }
  return value;
}

async function saveSources(sources) {
  await pool.query(
    "INSERT INTO settings (key, value) VALUES ('sources', $1) " +
    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
    [JSON.stringify(sources)]
  );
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
    const path = new URL(request.url).pathname.replace(/\/$/, '');
    const publicDigestRequest = request.method === 'GET' && path === '/public/digest';
    if (!publicDigestRequest && !authorized(request)) return json({ error: 'Unauthorized' }, 401, origin);
    try {
      if (publicDigestRequest) {
        const latest = await pool.query('SELECT day::text AS day, created_at, payload FROM digests ORDER BY day DESC LIMIT 1');
        const items = latest.rows[0]?.payload?.items || [];
        return json({
          day: latest.rows[0]?.day || null,
          updated_at: latest.rows[0]?.created_at || null,
          items: items.filter(item => item.status === 'keep'),
        }, 200, origin);
      }
      if (request.method === 'GET' && path === '/digest') {
        const latest = await pool.query('SELECT day::text AS day, created_at, payload FROM digests ORDER BY day DESC LIMIT 1');
        const stars = await pool.query('SELECT url_key FROM stars');
        const feedback = await pool.query('SELECT url_key, interest FROM interest_feedback');
        return json({ day: latest.rows[0]?.day || null, updated_at: latest.rows[0]?.created_at || null,
          items: latest.rows[0]?.payload?.items || [],
          stars: stars.rows.map(row => row.url_key), feedback: Object.fromEntries(feedback.rows.map(row => [row.url_key, row.interest])) }, 200, origin);
      }
      if (request.method === 'GET' && path === '/stars') {
        const result = await pool.query('SELECT item FROM stars ORDER BY starred_at DESC');
        return json({ items: result.rows.map(row => row.item) }, 200, origin);
      }
      if (request.method === 'GET' && path === '/sources') {
        return json({ sources: await getSources() }, 200, origin);
      }
      if (request.method === 'POST' && path === '/sources') {
        const body = await request.json();
        if (typeof body.url !== 'string') return json({ error: 'Enter a feed URL.' }, 400, origin);
        let url;
        try { url = sourceUrl(body.url.trim()); }
        catch (error) { return json({ error: error.message }, 400, origin); }
        const sources = await getSources();
        if (sources.includes(url)) return json({ sources, added: false }, 200, origin);
        try { await validateFeed(url); }
        catch (error) { return json({ error: error.message }, 400, origin); }
        sources.push(url);
        await saveSources(sources);
        return json({ sources, added: true }, 200, origin);
      }
      if (request.method === 'DELETE' && path === '/sources') {
        const url = new URL(request.url).searchParams.get('url');
        if (!url) return json({ error: 'Specify a feed URL to remove.' }, 400, origin);
        let normalized;
        try { normalized = sourceUrl(url); }
        catch (error) { return json({ error: error.message }, 400, origin); }
        const sources = (await getSources()).filter(source => source !== normalized);
        await saveSources(sources);
        return json({ sources }, 200, origin);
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
