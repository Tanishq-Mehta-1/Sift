const apiBase = window.SIFT_API_URL;
const savedToken = localStorage.getItem('sift-token') || sessionStorage.getItem('sift-token') || '';
const state = { token: savedToken, items: [], starItems: [], stars: new Set(), feedback: {}, sources: [], view: 'feed' };
if (savedToken && !localStorage.getItem('sift-token')) localStorage.setItem('sift-token', savedToken);
const $ = selector => document.querySelector(selector);

function message(text) { $('#message').textContent = text; }
function forgetDevice() {
  localStorage.removeItem('sift-token'); sessionStorage.removeItem('sift-token');
  state.token = ''; state.items = []; state.starItems = []; state.stars.clear(); state.feedback = {};
  $('#cards').replaceChildren(); $('#star-cards').replaceChildren();
  $('#taste-text').value = ''; $('#prompt-text').value = '';
  $('#logout').hidden = true; $('#auth').hidden = false;
}
function keyFor(link) {
  const url = new URL(link);
  url.hash = '';
  for (const key of [...url.searchParams.keys()]) {
    if (/^(utm_|mtm_|hsa_)/i.test(key) || ['fbclid','gclid','msclkid','mc_eid','yclid','_hsenc','_hsmi','igsh','si'].includes(key.toLowerCase())) url.searchParams.delete(key);
  }
  return url.toString();
}
async function api(path, method = 'GET', body) {
  if (!apiBase) throw new Error('Set SIFT_API_URL in web/config.js');
  const response = await fetch(new URL(path, apiBase), {
    method, headers: { authorization: `Bearer ${state.token}`, 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 401) {
    forgetDevice();
  }
  if (!response.ok) throw new Error((await response.json()).error || `Request failed (${response.status})`);
  return response.json();
}
function sourceFor(link) {
  try { return new URL(link).hostname.replace(/^www\./, ''); } catch { return 'Article'; }
}
function button(label, className, onClick) {
  const element = document.createElement('button');
  element.type = 'button'; element.textContent = label; element.className = className;
  element.addEventListener('click', onClick);
  return element;
}
function card(item) {
  const key = keyFor(item.link);
  const article = document.createElement('article');
  article.className = 'card' + (item.image_url ? ' has-image' : ' no-image');
  article.tabIndex = 0;
  article.setAttribute('aria-label', `Open ${item.title}`);
  article.addEventListener('click', event => {
    if (!event.target.closest('button, a')) window.open(item.link, '_blank', 'noopener,noreferrer');
  });
  article.addEventListener('keydown', event => {
    if (event.target === article && event.key === 'Enter') window.open(item.link, '_blank', 'noopener,noreferrer');
  });
  const body = document.createElement('div'); body.className = 'card-body';
  const top = document.createElement('div'); top.className = 'card-top';
  const source = document.createElement('span'); source.className = 'source'; source.textContent = sourceFor(item.link);
  const star = button(state.stars.has(key) ? '★' : '☆', 'star' + (state.stars.has(key) ? ' selected' : ''), async () => {
    const next = !state.stars.has(key);
    try { await api('star', 'POST', { link: item.link, starred: next });
      if (next) { state.stars.add(key); state.starItems = [item, ...state.starItems.filter(starItem => keyFor(starItem.link) !== key)]; }
      else { state.stars.delete(key); state.starItems = state.starItems.filter(starItem => keyFor(starItem.link) !== key); }
      render();
    } catch (error) { message(error.message); }
  });
  star.setAttribute('aria-label', state.stars.has(key) ? 'Remove star' : 'Star article');
  top.append(source, star);
  const title = document.createElement('h3');
  const link = document.createElement('a'); link.href = item.link; link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = item.title;
  title.append(link);
  const summary = document.createElement('p'); summary.className = 'summary';
  summary.textContent = item.summary || item.why_it_matters || '';
  const actions = document.createElement('div'); actions.className = 'card-actions';
  for (const [choice, label] of [['interested', 'Interested'], ['not_interested', 'Not interested']]) {
    const selected = state.feedback[key] === choice;
    actions.append(button(label, 'vote' + (selected ? ' selected' : ''), async () => {
      const next = selected ? null : choice;
      try { await api('feedback', 'POST', { link: item.link, interest: next });
        if (next) state.feedback[key] = next; else delete state.feedback[key]; render();
      } catch (error) { message(error.message); }
    }));
  }
  body.append(top, title, summary, actions); article.append(body);
  if (item.image_url) {
    const image = document.createElement('img'); image.className = 'card-image'; image.src = item.image_url; image.alt = '';
    image.loading = 'lazy'; image.referrerPolicy = 'no-referrer';
    image.addEventListener('error', () => { image.remove(); article.classList.remove('has-image'); article.classList.add('no-image'); });
    article.append(image);
  }
  return article;
}
function render() {
  const feed = $('#cards'); feed.replaceChildren();
  const kept = state.items.filter(item => item.status === 'keep');
  const imagesFirst = items => items
    .map((item, index) => ({ item, index }))
    .sort((a, b) => Number(Boolean(b.item.image_url)) - Number(Boolean(a.item.image_url)) || a.index - b.index)
    .map(({ item }) => item);
  imagesFirst(kept).forEach(item => feed.append(card(item)));
  if (!kept.length) feed.textContent = 'No stories yet. The next scheduled digest will appear here.';
  const stars = $('#star-cards'); stars.replaceChildren();
  imagesFirst(state.starItems).forEach(item => stars.append(card(item)));
  if (!state.starItems.length) stars.textContent = 'Star a story to find it here later.';
}
function renderSources() {
  const list = $('#sources-list');
  list.replaceChildren();
  if (!state.sources.length) {
    const empty = document.createElement('li');
    empty.textContent = 'No RSS or Atom feeds added.';
    list.append(empty);
    return;
  }
  for (const source of state.sources) {
    const row = document.createElement('li'); row.className = 'source-row';
    const url = document.createElement('span'); url.className = 'source-url'; url.textContent = source;
    const remove = button('Remove', 'source-remove', async () => {
      remove.disabled = true;
      $('#sources-message').textContent = 'Removing feed…';
      try {
        const result = await api(`sources?url=${encodeURIComponent(source)}`, 'DELETE');
        state.sources = result.sources;
        renderSources();
        $('#sources-message').textContent = 'Feed removed.';
      } catch (error) {
        remove.disabled = false;
        $('#sources-message').textContent = error.message;
      }
    });
    remove.setAttribute('aria-label', `Remove ${source}`);
    row.append(url, remove);
    list.append(row);
  }
}
async function refresh() {
  if (!state.token) { $('#auth').hidden = false; return; }
  message('Loading your digest…');
  try {
    const [digest, stars, taste, prompt, sources] = await Promise.all([
      api('digest'), api('stars'), api('taste'), api('prompt'),
      api('sources').catch(error => ({ sources: [], error })),
    ]);
    state.items = digest.items; state.starItems = stars.items;
    state.stars = new Set(digest.stars); state.feedback = digest.feedback;
    state.sources = sources.sources;
    renderSources();
    $('#sources-message').textContent = sources.error ? sources.error.message : '';
    $('#taste-text').value = taste.taste; $('#taste-count').textContent = `${taste.taste.length} / 4000`;
    $('#prompt-text').value = prompt.prompt; $('#prompt-count').textContent = `${prompt.prompt.length} / 8000`;
    $('#auth').hidden = true; $('#logout').hidden = false; message(''); render();
  } catch (error) { message(error.message); }
}
function show(view) {
  state.view = view;
  for (const name of ['feed', 'stars', 'taste']) $(`#${name}-view`).hidden = name !== view;
  document.querySelectorAll('[data-view]').forEach(button => button.classList.toggle('active', button.dataset.view === view));
  location.hash = view;
}
document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => show(button.dataset.view)));
$('#auth-form').addEventListener('submit', event => {
  event.preventDefault();
  state.token = $('#token').value.trim();
  localStorage.setItem('sift-token', state.token);
  sessionStorage.removeItem('sift-token');
  $('#token').value = '';
  refresh();
});
$('#logout').addEventListener('click', () => {
  forgetDevice();
  message('This browser no longer remembers your token.');
});
$('#taste-text').addEventListener('input', () => { $('#taste-count').textContent = `${$('#taste-text').value.length} / 4000`; });
$('#prompt-text').addEventListener('input', () => { $('#prompt-count').textContent = `${$('#prompt-text').value.length} / 8000`; });
$('#save-taste').addEventListener('click', async () => {
  try { await api('taste', 'PUT', { taste: $('#taste-text').value }); message('Taste saved. The next digest will use it.'); }
  catch (error) { message(error.message); }
});
$('#save-prompt').addEventListener('click', async () => {
  try { await api('prompt', 'PUT', { prompt: $('#prompt-text').value }); message('Prompt saved. The next digest will use it.'); }
  catch (error) { message(error.message); }
});
$('#source-form').addEventListener('submit', async event => {
  event.preventDefault();
  const input = $('#source-url');
  const submit = event.submitter || event.target.querySelector('button[type="submit"]');
  submit.disabled = true;
  $('#sources-message').textContent = 'Checking feed…';
  try {
    const result = await api('sources', 'POST', { url: input.value.trim() });
    state.sources = result.sources;
    input.value = '';
    renderSources();
    $('#sources-message').textContent = result.added
      ? 'Feed added. It will be used in the next digest.'
      : 'That feed is already in your list.';
  } catch (error) {
    $('#sources-message').textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});
$('#theme').addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next; localStorage.setItem('sift-theme', next);
});
document.documentElement.dataset.theme = localStorage.getItem('sift-theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
show(['feed', 'stars', 'taste'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'feed');
refresh();
