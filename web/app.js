const $ = id => document.getElementById(id);
const worker = new Worker('worker.js', { type: 'module' });
let providers = {};
let name = '';        // the open PDF's name, without .pdf
let views = {};       // title -> { urls, caption }
let index = 0, zoom = 1;
let xml = null;       // latest validated MusicXML
let unsaved = false;  // results exist only in this tab
let busy = true;
let plan = null;      // the signed-in ChatGPT account: { email, available }
let pending = null;   // the ChatGPT sign-in under way
const NO_ASTRA = 'Your ChatGPT plan does not offer GPT-6.3 Astra, which ScoreCheck uses. Choose homr only or an API key instead.';
let rows = [], started = null;

function say(text, error = false) {
  $('status').textContent = text;
  $('status').classList.toggle('error', error);
}

function lock(on) {
  busy = on;
  $('fields').disabled = on;
  $('progress').hidden = !on;
}

function send(action, ...args) {
  lock(true);
  worker.postMessage({ action, args });
}

function download(data, filename, type) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([data], { type }));
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  unsaved = false;
}

function pick(accept, use) {
  const input = document.createElement('input');
  input.type = 'file';
  input.accept = accept;
  input.onchange = async () => use(input.files[0], new Uint8Array(await input.files[0].arrayBuffer()));
  input.click();
}

// Preview

function add(title, pages, caption) {
  views[title] = { urls: pages.map(p => URL.createObjectURL(new Blob([p], { type: 'image/png' }))), caption };
  $('view').replaceChildren(...Object.keys(views).map(t => new Option(t)));
  $('view').disabled = false;
  $('view').value = title;
  draw();
}

function clear(keep = {}) {
  for (const [title, view] of Object.entries(views)) if (!keep[title]) view.urls.forEach(URL.revokeObjectURL);
  views = keep;
}

function draw() {
  const view = views[$('view').value];
  if (!view) return;
  index = Math.max(0, Math.min(index, view.urls.length - 1));
  $('page').src = view.urls[index];
  $('page').alt = `${$('view').value}, page ${index + 1}`;
  $('page').hidden = false;
  $('empty').hidden = true;
  $('number').textContent = `${index + 1} / ${view.urls.length}`;
  $('caption').textContent = view.caption;
}

function fit() {
  const { naturalWidth: w, naturalHeight: h } = $('page');
  if (w) $('page').style.width = zoom * w * Math.min(($('desk').clientWidth - 16) / w, ($('desk').clientHeight - 16) / h) + 'px';
}

$('page').onload = fit;
new ResizeObserver(fit).observe($('desk'));
$('view').onchange = draw;
$('prev').onclick = () => { index--; draw(); };
$('next').onclick = () => { index++; draw(); };
$('in').onclick = () => { zoom = Math.min(4, zoom * 1.25); fit(); };
$('out').onclick = () => { zoom = Math.max(0.5, zoom * 0.8); fit(); };
$('fit').onclick = () => { zoom = 1; fit(); };

// Processing time

function duration(s) {
  if (s < 1) return s >= 0.001 ? `${Math.round(s * 1000)} ms` : '<1 ms';
  if (s < 59.995) return `${s.toFixed(2)} s`;
  const tenths = Math.round(s * 10);
  return `${Math.floor(tenths / 600)}:${(tenths % 600 / 10).toFixed(1).padStart(4, '0')}`;
}

function showTimes() {
  const sums = {}, table = [];
  let current = '';
  for (const r of rows) {
    const tries = r.attempt > 1 ? ` ×${r.attempt}` : '';
    let seconds = r.seconds;
    if (r.state === 'Running') {
      seconds = (seconds ?? 0) + (performance.now() - started) / 1000;
      current = `${r.phase} · ${r.stage}${tries}`;
    }
    if (!(r.phase in sums)) { sums[r.phase] = null; table.push([r.phase]); }
    if (seconds != null) sums[r.phase] += seconds;
    table.push([r.stage, r.state + tries, seconds == null ? '—' : duration(seconds), r.state]);
  }
  $('times').replaceChildren(...table.map(([label, state, time, flag]) => {
    const tr = document.createElement('tr');
    const cells = state ? [label, state, time] : [label, sums[label] == null ? '—' : duration(sums[label])];
    cells.forEach((text, i) => {
      const cell = document.createElement(state ? 'td' : 'th');
      if (!state && i) cell.colSpan = 2;
      if (i === 1 && flag) cell.className = flag;
      cell.textContent = text;
      tr.append(cell);
    });
    return tr;
  }));
  const total = Object.values(sums).reduce((a, b) => a + (b ?? 0), 0);
  $('total').textContent = duration(total);
  $('current').textContent = current || (Object.keys(sums).length > 1
    ? `This run ${duration(total - sums.Source)} · Source time included above` : 'Source preparation');
}

setInterval(() => { if (started != null) showTimes(); }, 200);

// Controls

const local = location.hostname === '127.0.0.1';  // the only address ChatGPT returns a sign-in to

function resetProvider() {
  const choice = $('provider').value;
  const chatgpt = choice === 'ChatGPT', key = choice in providers;
  $('key').value = '';
  $('model').value = key ? providers[choice].model : '';
  $('models').replaceChildren();
  $('getkey').href = key ? providers[choice].keys : '';
  $('email').textContent = plan?.email ?? '';
  $('signin').hidden = !chatgpt || !local || plan;
  $('account').hidden = !chatgpt || !plan;
  $('keyfields').hidden = $('modelfield').hidden = $('limitfield').hidden = !key;
  $('verifyfield').hidden = !choice;
  $('convert').textContent = choice ? 'Convert + correct' : 'Convert with homr';
  $('about').textContent = !choice ? 'No account needed. The score stays in this tab.'
    : key ? 'Sends the score to the provider. Charges may apply.'
    : local ? 'Sends the score to OpenAI and uses your ChatGPT plan, not an API key.'
    : location.hostname === 'localhost' ? `To sign in, open ${location.href.replace('localhost', '127.0.0.1')} instead.`
    : 'ChatGPT sign-in works only when ScoreCheck runs on your own computer.';
}

// ChatGPT sign-in: https://developers.openai.com/siwc/token-sharing-open-source/sign-in

const encode = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes)))
  .replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '');
const random = () => encode(crypto.getRandomValues(new Uint8Array(32)));

const saved = (() => { try { return localStorage; } catch { return {}; } })();  // site data can be blocked

// A plain link, ready before the click: browsers block or hide windows that scripts open.
async function prepareSignin() {
  // Neither of these is a secret. OpenAI wants both reused, so each sign-in is not a new app.
  saved.host ??= 'urn:uuid:' + crypto.randomUUID();
  const client = saved.client;
  pending = { client, state: random(), nonce: random(), verifier: random(), redirect: new URL('callback.html', location.href).href };
  const { state, nonce, verifier, redirect } = pending;
  $('signin').href = 'https://auth.openai.com/api/accounts/authorize?' + new URLSearchParams({
    ...(client ? { client_id: client } : { client_id: 'dynamic_agent_client', agent_name_hint: 'ScoreCheck' }),
    ext_agent_host_id: saved.host,
    response_type: 'code',
    redirect_uri: redirect,
    scope: 'openid profile email offline_access resource.invoke chatgpt.tokens.use.direct',
    resource: 'https://api.openai.com/v1',
    state,
    nonce,
    code_challenge_method: 'S256',
    code_challenge: encode(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))),
  });
}
if (local) prepareSignin();
$('signin').onclick = () => say('Finish signing in in the ChatGPT tab.');
new BroadcastChannel('chatgpt').onmessage = ({ data }) => {  // from callback.html
  const reply = new URLSearchParams(data);
  if (!pending || reply.get('state') !== pending.state) return;
  const { client, verifier, redirect, nonce } = pending;
  const issued = reply.get('client_id') ?? client;
  const failed = !reply.get('code') || !issued || (client && issued !== client);
  if (failed) delete saved.client;
  prepareSignin();  // for the next attempt
  if (failed) return say('ChatGPT sign-in was not completed. ' + (reply.get('error_description') ?? reply.get('error') ?? ''), true);
  say('Signing in to ChatGPT…');
  send('signin', issued, reply.get('code'), verifier, redirect, nonce);
};
$('signout').onclick = () => send('signout');

$('provider').onchange = resetProvider;
$('connect').onclick = () => {
  say('Checking API key…');
  send('models', $('provider').value, $('key').value);
};
$('open').onclick = () => {
  if (unsaved && !confirm('Opening another PDF discards the current results. Continue without downloading them?')) return;
  pick('.pdf,application/pdf', (file, data) => {
    name = file.name.replace(/\.pdf$/i, '');
    unsaved = false;
    xml = null;
    clear();
    $('page').hidden = true;
    $('empty').hidden = false;
    $('convert').disabled = $('compare').disabled = $('save').disabled = $('archive').disabled = true;
    send('open', file.name, data);
  });
};
$('compare').onclick = () => pick('.musicxml,.xml', (_, data) => send('compare', data));
$('convert').onclick = () => {
  const choice = $('provider').value;
  if (choice === 'ChatGPT' && !plan) return say('Sign in to ChatGPT first.', true);
  if (choice === 'ChatGPT' && !plan.available) return say(NO_ASTRA, true);
  if (choice in providers && !$('key').value.trim()) return say('Enter an API key first.', true);
  if (choice in providers && !$('model').value.trim()) return say('Choose a model first.', true);
  send('convert', choice, $('key').value, $('model').value, $('limit').value, $('verify').checked);
};
$('save').onclick = () => download(xml, name + '.musicxml', 'application/vnd.recordare.musicxml+xml');
$('archive').onclick = () => send('archive');
addEventListener('beforeunload', event => { if (unsaved || (busy && name)) event.preventDefault(); });

const on = {
  ready(m) {
    providers = m.providers;
    $('provider').replaceChildren(new Option('Nothing • homr only', ''), new Option('ChatGPT plan', 'ChatGPT'),
      ...Object.keys(providers).map(p => new Option(p + ' API key', p)));
    resetProvider();
    say('Choose a PDF to begin.');
    lock(false);
  },
  status: m => say(m.text),
  times(m) {
    rows = m.rows;
    started = m.elapsed == null ? null : performance.now() - m.elapsed * 1000;
    showTimes();
  },
  source(m) {
    index = 0;
    zoom = 1;
    $('info').textContent = `${m.name} • ${m.pages.length} ${m.pages.length === 1 ? 'page' : 'pages'} • ` +
      (m.bars ? `${m.bars} estimated measures` : 'image mode, no paired staves detected');
    add('Original', m.pages, 'Local preview. Extraction details are in source/evidence.json in the .zip.');
    $('convert').disabled = $('compare').disabled = false;
    say('Ready. Your score is still local.');
  },
  models(m) {
    $('models').replaceChildren(...m.models.map(id => new Option(id)));
    say(`Connected. ${m.models.length} model IDs listed. Choose one that supports images.`);
  },
  signedin(m) {
    plan = m;
    saved.client = m.client;
    if ($('provider').value === 'ChatGPT') resetProvider();
    if (plan.available) say('Signed in. ScoreCheck uses GPT-6.3 Astra at medium thinking effort on your ChatGPT plan.');
    else say(NO_ASTRA, true);
  },
  signedout() {
    plan = null;
    delete saved.client;  // so the next sign-in can be another account
    prepareSignin();
    if ($('provider').value === 'ChatGPT') resetProvider();
  },
  newrun() {
    xml = null;
    $('save').disabled = true;
    $('archive').disabled = false;
    clear({ Original: views.Original });
    $('view').replaceChildren(new Option('Original'));
    draw();
  },
  result(m) {
    xml = m.xml;
    unsaved = true;
    $('save').disabled = false;
    if (m.diff.length) add(m.title + ' · difference', m.diff, 'Red = missing ink. Blue = added ink. Spacing changes also show up.');
    const differences = m.differences == null ? "Vector comparison unavailable" : `${m.differences} estimated staff / measure differences`;
    add(m.title, m.pages, `${differences}, ${m.timing} timing warnings. See comparison.json in the .zip for details.`);
  },
  archive(m) { download(m.data, name + '-scorecheck.zip', 'application/zip'); },
  error: m => say('Stopped. ' + m.text.slice(0, 1200), true),
  done: () => lock(false),
  fatal(m) { $('progress').hidden = true; say('ScoreCheck could not start.\n' + m.text, true); },
};
worker.onmessage = ({ data }) => on[data.kind](data);
worker.onerror = event => on.fatal({ text: event.message || 'Its tools could not be loaded. Check your connection.' });
if (!('Suspending' in WebAssembly)) {
  on.fatal({ text: 'This browser is too old. Use Chrome or Edge 137, Firefox 153, Safari 27, or later.' });
}
