// The simple page: choose a PDF and a model, watch the progress, get the score. converter.js does the work.
//
// Another app can show it in a frame (_headers says which). They talk by messages:
//   in:  { kind: 'hello', theme: 'light' | 'dark' }, whenever the app shows the frame. ?theme= in the frame's address wins over it.
//   out: { kind: 'ready' }, the answer to hello; { kind: 'height', height }, what the page would fill (the app sets the limit);
//        { kind: 'busy', busy }, while leaving would lose a conversion or its score; { kind: 'score', name, xml: Uint8Array }, to play; { kind: 'close' }, on Escape
import { account, askOnPlan, onSignIn, signInUrl, signOut } from './chatgpt.js';
import { ask, KEY_PAGES, MODELS } from './models.js';
import { stepOf } from './steps.js';

const $ = id => document.getElementById(id);
// How to get a key from each provider: [what to do, what to look for, a page to do it on].
const PASTE = ['Come back here and paste it into the API key field.', '••••••••••••'];
const KEY_STEPS = {
  OpenAI: () => [
    ['Sign in to the OpenAI Platform, or make an account. It is separate from a ChatGPT plan, which does not include API use.', 'Log in', KEY_PAGES.OpenAI],
    ['On the billing page, add payment details and buy credits ($5 or more).', 'Add payment details', 'https://platform.openai.com/account/billing'],
    ['On the API keys page, create a new secret key.', 'Create new secret key', KEY_PAGES.OpenAI],
    ['Copy the key now: it is shown only once.', 'Copy'],
    PASTE,
  ],
  Anthropic: () => [
    ['Sign in to the Claude Console, or make an account. It is billed separately from a Claude plan.', 'Sign in', KEY_PAGES.Anthropic],
    ['On the Billing page, buy credits.', 'Buy credits', 'https://platform.claude.com/spending/billing'],
    ['On the API keys page, create a key.', 'Create Key', KEY_PAGES.Anthropic],
    ['Copy the key now: it is shown only once.', 'Copy'],
    PASTE,
  ],
  Google: model => [
    ['Sign in to Google AI Studio with your Google account, and accept the terms if asked.', 'Sign in', KEY_PAGES.Google],
    model.id === 'gemini-4-neon'
      ? [`${model.name} has no free tier: set up billing for your project and buy credits (usually $5 or more).`, 'Set up billing', 'https://aistudio.google.com/billing']
      : [`${model.name} works on the free tier, so there is nothing to pay. On that tier Google may use what you send to improve its products.`, 'Free tier'],
    ['On the API keys page, create a key and choose a project. New accounts may already have one.', 'Create API key', KEY_PAGES.Google],
    ['Copy the key.', 'Copy'],
    PASTE,
  ],
};
const local = ['127.0.0.1', 'localhost'].includes(location.hostname);  // a ChatGPT plan is only for the user's own computer
let tell = () => {};  // sends the app around this frame a message
let framed = false;
let stop = null;  // ends the conversion under way
let result = null;  // { name, xml, draft }
let unsaved = false;  // the result was neither played nor downloaded
let provider;  // whose key is in the key field

const group = (label, pay, models) => {
  const el = document.createElement('optgroup');
  el.label = label;
  el.append(...models.map(m => new Option(`${m.name} (extra high)`, `${pay}:${m.id}`)));
  $('model').append(el);
};
const of = name => MODELS.filter(m => m.provider === name);
if (local) group('ChatGPT plan', 'plan', of('OpenAI'));
$('athome').hidden = local;
const os = /Mac|Win/.exec(navigator.platform)?.[0].replace('Win', 'Windows') ?? 'Linux';
for (const el of document.querySelectorAll('[data-os]')) el.hidden = el.dataset.os !== os;
for (const name in KEY_PAGES) group(`${name} API key`, 'key', of(name));

function chosen() {
  const [pay, id] = $('model').value.split(':');
  return [pay, MODELS.find(m => m.id === id)];
}

// What the chosen way of converting needs, and where the PDF goes.
function pick() {
  const [pay, model] = chosen();
  const byPlan = pay === 'plan';
  const loopback = location.hostname === '127.0.0.1';
  if (model?.provider !== provider) $('key').value = '';
  provider = model?.provider;
  $('homr').hidden = pay !== '';
  $('bykey').hidden = $('key').disabled = pay !== 'key';
  $('elsewhere').hidden = !byPlan || loopback;
  $('signedout').hidden = !byPlan || !loopback || !!account;
  $('signedin').hidden = !byPlan || !account;
  for (const el of document.querySelectorAll('.provider')) el.textContent = provider;
  if (pay === 'key') {
    $('keypage').href = KEY_PAGES[provider];
    $('keysteps').replaceChildren(...KEY_STEPS[provider](model).map(([text, label, url]) => {
      const li = document.createElement('li');
      li.append(text, ' ');
      if (url) li.append(Object.assign(document.createElement('a'), { href: url, target: '_blank', rel: 'noopener noreferrer', textContent: 'Open page' }));
      const picture = Object.assign(document.createElement('span'), { className: 'picture', ariaHidden: 'true' });
      picture.append(Object.assign(document.createElement('span'), { textContent: label }));
      li.append(picture);
      return li;
    }));
  }
  $('loopback').href = location.href.replace('localhost', '127.0.0.1');
  $('email').textContent = account?.email;
  if (!$('signedout').hidden) signInUrl().then(url => { $('signin').href = url; });
}

function fail(text) {
  $('error').textContent = text;
  $('error').hidden = !text;
}

function named() {
  const [file] = $('file').files;
  $('name').textContent = file?.name ?? 'Choose or drop a PDF';
  $('browse').textContent = file ? 'Change' : 'Browse';
  fail('');
}

function show(view) {
  for (const el of document.querySelectorAll('[data-view]')) el.hidden = el.dataset.view !== view;
  $('play').hidden = view !== 'result' || !framed;
  $('main').focus();  // the button that had it is gone
  busy();
}
const busy = () => tell({ kind: 'busy', busy: !!stop || unsaved });
const fit = () => tell({ kind: 'height', height: $('keyhelp').open || result && !stop ? 10000 : $('body').scrollHeight + document.querySelector('footer').offsetHeight });

function clear() {
  for (const page of $('pages').children) URL.revokeObjectURL(page.src);
  $('pages').replaceChildren();
  result = null;
  unsaved = false;
  fail('');
}

async function convert() {
  const [pay, model] = chosen();
  const [file] = $('file').files;
  const key = $('key').value.trim();
  if (pay === 'plan' && !account) return fail('Sign in to ChatGPT first.');
  if (pay === 'plan' && !account.models.includes(model.id)) return fail(`Your ChatGPT plan doesn't offer ${model.name}.`);
  clear();

  const worker = new Worker(new URL('converter.js', import.meta.url), { type: 'module' });
  const cancelled = new AbortController();
  const started = Date.now();
  let section = '';  // a long score is corrected in sections
  let at = stepOf('', '', model?.name);
  const tick = () => {
    $('bar').max = at.of;
    $('bar').value = at.at;
    const text = `Step ${at.at + 1} of ${at.of}: ${at.text}${section}…`;
    if ($('step').textContent !== text) $('step').textContent = text;
    const s = Math.floor((Date.now() - started) / 1000);
    $('clock').textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  };
  const timer = setInterval(tick, 1000);
  const end = error => {
    if (!stop) return;
    clearInterval(timer);
    cancelled.abort();
    worker.terminate();
    stop = null;
    unsaved = !!result;
    fail(error);
    $('about').textContent = result?.draft ? "This is homr's own draft: the correction didn't finish." : document.querySelector('#form > .note').textContent;
    show(result ? 'result' : 'form');
  };
  stop = () => end('');

  const on = {
    times({ rows }) {
      const now = rows.find(r => r.state === 'Running');
      if (now) at = stepOf(now.phase, now.stage, model?.name);
    },
    status({ text }) {
      section = /section (\d+ of \d+)/.exec(text)?.[1].replace(/^/, ', part ') ?? '';
    },
    ask(question, [port]) {
      (pay === 'plan' ? askOnPlan(model, question, cancelled.signal) : ask(model, key, question, cancelled.signal))
        .then(answer => port.postMessage({ answer }), error => port.postMessage({ error: error.message }));
    },
    result({ title, xml, pages }) {
      clear();
      result = { name: file.name.replace(/\.pdf$/i, '') + '.musicxml', xml, draft: !!model && title !== 'Corrected' };
      $('pages').append(...pages.map((page, i) => Object.assign(new Image(), { src: URL.createObjectURL(new Blob([page], { type: 'image/png' })), alt: `Page ${i + 1}` })));
    },
    done: () => end(''),
    error: ({ text }) => end(`The conversion stopped. ${text.replace(/^Error: /, '')}`),
  };
  worker.onerror = e => end(`The converter couldn't start. ${e.message ?? 'Check your connection and try again.'}`);
  worker.onmessage = ({ data, ports }) => {
    if (!stop) return;
    on[data.kind]?.(data, ports);
    tick();
  };
  tick();
  show('busy');
  try {
    worker.postMessage({ pdf: new Uint8Array(await file.arrayBuffer()), correct: !!model });
  } catch {
    end("This PDF couldn't be read. Choose it again.");
  }
}

$('model').onchange = pick;
$('getkey').onclick = () => { $('keyhelp').showModal(); fit(); };
$('keyhelp').onclose = fit;
// The theme button may have changed the address since pick().
$('loopback').onclick = () => { $('loopback').href = location.href.replace('localhost', '127.0.0.1'); };
$('runlocal').onclick = () => {  // the link downloads. A Mac blocks the launcher before it can say anything, so the page explains.
  $('steps').hidden = false;
  $('steps').focus();
};
$('file').onchange = named;
// A PDF can be dropped anywhere on the page. Without this, the browser would leave the page to open it.
addEventListener('dragover', event => {
  if (!event.dataTransfer.types.includes('Files')) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = $('form').hidden ? 'none' : 'copy';
  $('drop').classList.add('over');
});
addEventListener('dragleave', event => { if (!event.relatedTarget) $('drop').classList.remove('over'); });
addEventListener('drop', event => {
  if (!event.dataTransfer.types.includes('Files')) return;
  event.preventDefault();
  $('drop').classList.remove('over');
  if ($('form').hidden) return;
  const pdf = [...event.dataTransfer.files].find(file => /\.pdf$/i.test(file.name));
  if (!pdf) return fail("That isn't a PDF.");
  const only = new DataTransfer();
  only.items.add(pdf);
  $('file').files = only.files;
  named();
});
$('form').onsubmit = event => { event.preventDefault(); convert(); };
$('cancel').onclick = () => stop();
$('signout').onclick = () => signOut().then(() => '', error => error.message).then(error => { fail(error); pick(); });
onSignIn(error => { if (!stop && !result) fail(error ?? ''); pick(); });
$('again').onclick = () => {
  const warning = "You haven't kept this score. To discard it, press Convert another again.";
  if (unsaved && $('error').textContent !== warning) return fail(warning);  // a frame can't ask with confirm()
  clear();
  show('form');
};
$('download').onclick = () => {
  const a = Object.assign(document.createElement('a'), { download: result.name, href: URL.createObjectURL(new Blob([result.xml], { type: 'application/vnd.recordare.musicxml+xml' })) });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  unsaved = false;
  fail('');
  busy();
};
$('play').onclick = () => {
  unsaved = false;
  busy();
  tell({ kind: 'score', name: result.name, xml: result.xml });
};
const sizes = new ResizeObserver(fit);
for (const el of document.querySelectorAll('#body > *')) sizes.observe(el);
addEventListener('beforeunload', event => { if (stop || unsaved) event.preventDefault(); });
addEventListener('keydown', event => { if (event.key === 'Escape' && !$('keyhelp').open) tell({ kind: 'close' }); });
addEventListener('message', ({ data, source, origin }) => {
  if (parent === self || source !== parent || data?.kind !== 'hello') return;
  tell = message => parent.postMessage(message, origin);
  framed = true;
  if (!/^(light|dark)$/.test(new URLSearchParams(location.search).get('theme'))) document.documentElement.dataset.theme = data.theme;
  $('play').hidden = !result || !!stop;
  tell({ kind: 'ready' });
  fit();
  busy();
});

// Compiled WebAssembly waits for the page's promises, which is what lets Python call it.
$('old').hidden = 'Suspending' in WebAssembly;
$('convert').disabled = !$('old').hidden;
pick();
named();  // the browser may keep the file on a reload
