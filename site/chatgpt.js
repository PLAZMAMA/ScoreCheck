// Asking OpenAI's models on the user's own ChatGPT plan: https://developers.openai.com/siwc/token-sharing-open-source
// OpenAI allows that to apps on the user's own computer and returns a sign-in only to 127.0.0.1, so the hosted site cannot offer it.
import { ask } from './models.js';

const RELAY = '/openai/';  // web/serve.py passes these on: Privacy Badger and other blockers stop a page from sending them
const API = 'https://api.openai.com/v1';

const encode = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes)))
  .replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '');
const random = () => encode(crypto.getRandomValues(new Uint8Array(32)));
// Neither `host` nor `client` is a secret. OpenAI wants both reused, so each sign-in is not a new app. web/app.js shares them.
const saved = (() => { try { return localStorage; } catch { return {}; } })();  // site data can be blocked

export let account = null;  // who is signed in, and the models their plan offers
let tokens = null;  // in memory only: OpenAI bars tokens from browser storage
let pending = null;

// The sign-in page's address, for a plain link that is there before the click: browsers block windows opened by scripts.
export async function signInUrl() {
  saved.host ??= 'urn:uuid:' + crypto.randomUUID();
  const client = saved.client;
  pending = { client, state: random(), nonce: random(), verifier: random(), redirect: new URL('../web/callback.html', location.href).href };
  const { state, nonce, verifier, redirect } = pending;
  return 'https://auth.openai.com/api/accounts/authorize?' + new URLSearchParams({
    ...(client ? { client_id: client } : { client_id: 'dynamic_agent_client', agent_name_hint: 'ScoreCheck' }),
    ext_agent_host_id: saved.host,
    response_type: 'code',
    redirect_uri: redirect,
    scope: 'openid profile email offline_access resource.invoke chatgpt.tokens.use.direct',
    resource: API,
    state,
    nonce,
    code_challenge_method: 'S256',
    code_challenge: encode(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))),
  });
}

// `changed` hears of a sign-in, or why one failed. The sign-in ends in web/callback.html.
export function onSignIn(changed) {
  new BroadcastChannel('chatgpt').onmessage = ({ data }) => {
    const reply = new URLSearchParams(data);
    if (!pending || reply.get('state') !== pending.state) return;
    finish(reply, pending).then(() => changed(), error => changed(error.message));
    pending = null;
  };
}

async function finish(reply, { client, nonce, verifier, redirect }) {
  const refuse = why => { forget(); throw Error(why); };
  const code = reply.get('code');
  const issued = reply.get('client_id') ?? client;
  if (!code || !issued || (client && issued !== client))
    refuse(`The ChatGPT sign-in wasn't completed. ${reply.get('error_description') ?? reply.get('error') ?? ''}`);
  const t = await getTokens(issued, { grant_type: 'authorization_code', code, code_verifier: verifier, redirect_uri: redirect });
  // Straight from OpenAI over TLS, which OpenID Connect accepts instead of a signature check.
  const payload = atob(t.id_token.split('.')[1].replaceAll('-', '+').replaceAll('_', '/'));
  const claims = JSON.parse(new TextDecoder().decode(Uint8Array.from(payload, c => c.charCodeAt(0))));
  if (claims.nonce !== nonce || String(claims.aud) !== issued) refuse('ChatGPT answered a different sign-in. Try again.');
  if (!t.scope.split(' ').includes('chatgpt.tokens.use.direct'))
    refuse('Signed in, but without permission to use your ChatGPT plan. Try again and allow it.');
  const response = await fetch(`${RELAY}api.openai.com/v1/models`, { headers: { Authorization: `Bearer ${t.access_token}` }, credentials: 'omit' });
  if (!response.ok) throw Error(`Couldn't read your ChatGPT plan's models (HTTP ${response.status}). Try again.`);
  const { models } = await response.json();
  saved.client = issued;
  account = { email: claims.email ?? '', models: models.map(m => m.slug) };
}

const oauth = (path, form) =>
  fetch(`${RELAY}auth.openai.com/api/accounts/oauth/${path}`, { method: 'POST', body: new URLSearchParams(form), credentials: 'omit' });

async function getTokens(client, grant) {
  const response = await oauth('token', { client_id: client, resource: API, ...grant });
  if (!response.ok) {
    if (response.status === 400 || response.status === 401) forget();
    throw Error(`ChatGPT refused the sign-in (HTTP ${response.status}). Sign in again.`);
  }
  const t = await response.json();
  tokens = { client, key: t.access_token, refresh: t.refresh_token, expires: Date.now() + t.expires_in * 1000 };
  return t;
}

export async function askOnPlan(model, question, signal) {
  if (tokens?.expires < Date.now() + 300000) await getTokens(tokens.client, { grant_type: 'refresh_token', refresh_token: tokens.refresh });
  if (!tokens) throw Error('Sign in to ChatGPT again.');
  try {
    return await ask(model, tokens.key, question, signal, `${RELAY}api.openai.com`);
  } catch (error) {
    if (!/HTTP 429|usage.limit|rate.limit|quota/i.test(error.message)) throw error;
    throw Error(`You reached a ChatGPT usage limit, either your plan's or the one set for this app. Check it under Manage usage. ${error.message}`, { cause: error });
  }
}

function forget() {
  account = tokens = null;
  delete saved.client;  // the next sign-in can be another account's
}

export async function signOut() {
  const t = tokens;
  forget();
  const response = t && await oauth('revoke', { token: t.refresh, token_type_hint: 'refresh_token', client_id: t.client }).catch(() => null);
  if (!response?.ok) throw Error("Signed out here, but ChatGPT didn't confirm it. Disconnect ScoreCheck in ChatGPT's settings.");
}
