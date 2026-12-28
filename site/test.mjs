// Runs the simple page in Chrome with simulated providers and ChatGPT sign-in. From the ScoreCheck folder:
//   npm install --no-save playwright-core
//   node site/test.mjs /path/to/score.pdf /path/to/score.musicxml
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const [pdf, musicxml] = process.argv.slice(2);
const answer = readFileSync(musicxml, 'utf8');
const SITE = 'http://127.0.0.1:8798/site/';
const server = spawn('python3', ['-c', `
import sys; sys.path.insert(0, 'web')
from functools import partial; from http.server import ThreadingHTTPServer; import serve
ThreadingHTTPServer(('127.0.0.1', 8798), partial(serve.Handler, directory='.')).serve_forever()`],
  { cwd: fileURLToPath(new URL('..', import.meta.url)), stdio: 'ignore' });
// Another app, on another site (127.0.0.1 and localhost count as two), with the page in a frame.
const host = createServer((_, response) => response.writeHead(200, { 'content-type': 'text/html' }).end(`<!doctype html>
<iframe src="${SITE}" style="width:700px;height:640px"></iframe><script>
const frame = document.querySelector('iframe'), got = [];
onmessage = e => { if (e.source === frame.contentWindow && e.origin === '${new URL(SITE).origin}') got.push(e.data); };
frame.onload = () => frame.contentWindow.postMessage({ kind: 'hello', theme: 'dark' }, '${new URL(SITE).origin}');
</script>`)).listen(8797);
const browser = await chromium.launch({ channel: 'chrome', args: ['--host-resolver-rules=MAP hosted.test 127.0.0.1'] });
const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*' };
const stream = (...events) => ({ headers: cors, contentType: 'text/event-stream', body: events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('') });
const waitText = async (scope, selector, pattern) => {
  for (let i = 0; i < 50; i++, await sleep(100)) if (pattern.test(await scope.locator(selector).textContent())) return;
  assert.match(await scope.locator(selector).textContent(), pattern);
};

// The real converter, in the frame. The model's first correction is broken and must be sent back.
async function framed() {
  const page = await (await browser.newContext()).newPage();
  const replies = ['<bad>', answer];
  const asked = [];
  await page.route('https://api.anthropic.com/**', route => {
    asked.push(route.request());
    return route.fulfill(stream({ type: 'content_block_delta', delta: { text: replies.shift() } }, { type: 'message_delta', delta: { stop_reason: 'end_turn' } }));
  });
  await page.goto('http://localhost:8797/');
  await page.waitForFunction(() => got.some(m => m.kind === 'ready'));
  const site = page.frameLocator('iframe');
  assert.equal(await site.locator('html').getAttribute('data-theme'), 'dark');
  assert.ok(await site.locator('h1').isHidden());
  const height = () => page.evaluate(() => got.findLast(m => m.kind === 'height').height);
  const form = await height();
  assert.ok(form > 200 && form < 640, form);
  assert.match(await site.locator('#credits').innerText(), /^Uses homr \(https:\/\/github\.com\/liebharc\/homr\), licensed under AGPL-3\.0\./);
  await site.locator('#file').setInputFiles(pdf);
  await site.locator('#model').selectOption('key:claude-opus-5-6');
  await site.locator('#key').fill('sk-test');
  await site.locator('#convert').click();
  await page.waitForFunction(() => got.findLast(m => m.kind === 'busy').busy === true);
  await page.waitForFunction(form => got.findLast(m => m.kind === 'height').height < form, form);
  await site.locator('#play').waitFor({ timeout: 170000 });
  assert.equal(await site.locator('#error').textContent(), '');
  assert.match(await site.locator('#about').textContent(), /No conversion is perfect/);
  assert.deepEqual(asked.map(r => [r.headers()['x-api-key'], r.postDataJSON().output_config.effort]), [['sk-test', 'xhigh'], ['sk-test', 'xhigh']]);
  assert.ok(await site.locator('#pages img').count() > 0);
  assert.equal(await height(), 10000);
  await site.locator('#play').click();
  const [busy, score] = await page.evaluate(() => [got.findLast(m => m.kind === 'busy'), { ...got.at(-1), xml: new TextDecoder().decode(got.at(-1).xml) }]);
  assert.deepEqual(busy, { kind: 'busy', busy: false });
  assert.equal(score.kind, 'score');
  assert.match(score.name, /\.musicxml$/);
  assert.match(score.xml, /<score-partwise/);
  await site.locator('#play').press('Escape');
  assert.equal(await page.evaluate(() => got.at(-1).kind), 'close');
}

// From here the converter is a stub: a draft, then the model's answer if one was asked for.
const STUB = `
const page = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='), c => c.charCodeAt(0));
const at = (phase, stage) => postMessage({ kind: 'times', rows: [{ phase, stage, state: 'Running' }] });
const result = (title, xml) => postMessage({ kind: 'result', title, xml: new TextEncoder().encode(xml), pages: [page, page] });
onmessage = ({ data }) => {
  at('Draft', 'Transcribe with homr');
  result('Draft', 'draft');
  if (!data.correct) return postMessage({ kind: 'done' });
  at('Correction', 'Correct with model');
  const { port1, port2 } = new MessageChannel();
  port1.onmessage = ({ data: { answer, error } }) => {
    if (error) return postMessage({ kind: 'error', text: 'Error: ' + error });
    result('Corrected', answer);
    postMessage({ kind: 'done' });
  };
  postMessage({ kind: 'ask', prompt: 'Fix this', images: ['AAAA'] }, [port2]);
};`;
async function open() {
  const context = await browser.newContext();
  await context.route('**/site/converter.js', route => route.fulfill({ contentType: 'text/javascript', body: STUB }));
  const page = await context.newPage();
  await page.goto(SITE);
  await page.setInputFiles('#file', { name: 'My waltz.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') });
  return page;
}

async function alone() {
  const page = await open();
  const theme = () => page.getAttribute('html', 'data-theme');
  await page.goto(`${SITE}?theme=dark`);
  assert.equal(await theme(), 'dark');
  await page.click('#theme');
  assert.equal(await theme(), 'light');
  assert.equal(page.url(), `${SITE}?theme=light`);
  await page.setInputFiles('#file', { name: 'My waltz.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') });
  const drop = async name => page.dispatchEvent('body', 'drop', { dataTransfer: await page.evaluateHandle(name => {
    const data = new DataTransfer();
    data.items.add(new File(['%PDF-1.4'], name));
    return data;
  }, name) });
  assert.equal(await page.textContent('#name'), 'My waltz.pdf');
  await drop('notes.txt');
  assert.equal(await page.textContent('#error'), "That isn't a PDF.");
  assert.equal(await page.textContent('#name'), 'My waltz.pdf');
  await drop('Dropped.PDF');
  assert.ok(await page.isHidden('#error'));
  assert.equal(await page.textContent('#name'), 'Dropped.PDF');
  await page.click('#convert');
  await page.locator('#download').waitFor({ timeout: 5000 });
  assert.ok(await page.isHidden('#play'));  // there is no app to play it
  await page.click('#again');
  assert.match(await page.textContent('#error'), /You haven't kept this score/);
  const download = page.waitForEvent('download');
  await page.click('#download');
  assert.equal((await download).suggestedFilename(), 'Dropped.musicxml');
  await page.click('#again');  // kept, so nothing to ask
  assert.ok(await page.isVisible('#convert') && await page.isHidden('#error'));

  await page.context().unroute('**/site/converter.js');
  await page.context().route('**/site/converter.js', route => route.abort());
  await page.click('#convert');
  await waitText(page, '#error', /couldn't start\. Check your connection/);
  assert.ok(await page.isVisible('#convert'));
}

// Away from the user's own computer, a ChatGPT plan can't be chosen, so the page offers a launcher and says how to open it.
async function hosted(platform, says, not) {
  const context = await browser.newContext();
  await context.addInitScript(platform => Object.defineProperty(navigator, 'platform', { get: () => platform }), platform);
  await context.route('https://github.com/**', route => route.fulfill({ headers: { 'content-disposition': 'attachment; filename=ScoreCheck-main.zip' }, body: 'PK' }));
  const page = await context.newPage();
  await page.goto(SITE.replace('127.0.0.1', 'hosted.test'));
  assert.equal(await page.locator('#model option[value^=plan]').count(), 0);
  assert.ok(await page.isHidden('#steps'));
  const download = page.waitForEvent('download');
  await page.click('#runlocal');
  assert.equal((await download).suggestedFilename(), 'ScoreCheck-main.zip');
  const steps = await page.innerText('#steps');  // only what shows
  assert.match(steps, says);
  assert.doesNotMatch(steps, not);
}

async function byKey() {
  const page = await open();
  let hang = false;
  await page.route('https://api.openai.com/**', route => hang ? undefined : route.fulfill({ status: 401, headers: cors, json: { error: { message: 'bad key sk-test' } } }));
  await page.selectOption('#model', 'key:gpt-6.3-astra');
  await page.click('#convert');
  assert.ok(await page.isVisible('#convert'));  // a key is needed first
  for (const [id, says] of [['gpt-6.3-astra', /Create new secret key/], ['claude-opus-5-6', /Create Key/], ['gemini-4-neon', /no free tier/], ['gemini-4-hydrogen', /nothing to pay/]]) {
    await page.selectOption('#model', `key:${id}`);
    await page.click('#getkey');
    assert.match(await page.innerText('#keyhelp'), says);
    await page.keyboard.press('Escape');
    assert.ok(await page.isHidden('#keyhelp'));
  }
  await page.selectOption('#model', 'key:gpt-6.3-astra');
  await page.fill('#key', 'sk-test');
  await page.selectOption('#model', 'key:gpt-6.2-sol');
  assert.equal(await page.inputValue('#key'), 'sk-test');
  await page.selectOption('#model', 'key:claude-opus-5-6');
  assert.equal(await page.inputValue('#key'), '');  // another provider's
  await page.selectOption('#model', 'key:gpt-6.3-astra');
  await page.fill('#key', 'sk-test');
  await page.click('#convert');
  await waitText(page, '#error', /^The conversion stopped\. OpenAI refused the request \(HTTP 401\)\. bad key \[hidden\]$/);
  assert.match(await page.textContent('#about'), /homr's own draft/);  // kept
  await page.click('#again');
  await page.click('#again');
  hang = true;
  const cancelled = page.waitForEvent('requestfailed', r => r.url().startsWith('https://api.openai.com/'));
  await page.click('#convert');
  await waitText(page, '#step', /^Step 5 of 6: Correcting the draft with GPT-6\.3 Astra…$/);
  await page.click('#cancel');
  await cancelled;
  assert.match(await page.textContent('#about'), /homr's own draft/);
}

async function onPlan() {
  const page = await open();
  const context = page.context();
  let authorize, spent = false;
  const grants = [], bearers = [];
  await context.route('https://auth.openai.com/**', route => {
    authorize = new URL(route.request().url()).searchParams;
    const back = new URLSearchParams({ code: 'code-1', state: authorize.get('state'), client_id: 'oaiapp_1' });
    return route.fulfill({ contentType: 'text/html', body: `<script>location = '${authorize.get('redirect_uri')}?${back}'</script>` });
  });
  await context.route('**/openai/auth.openai.com/**', route => {
    grants.push(Object.fromEntries(new URLSearchParams(route.request().postData())));
    const claims = Buffer.from(JSON.stringify({ aud: 'oaiapp_1', nonce: authorize.get('nonce'), email: 'player@example.com' })).toString('base64url');
    // Tokens about to run out: each request takes new ones.
    return route.fulfill({ json: { access_token: `access-${grants.length}`, refresh_token: `refresh-${grants.length}`, expires_in: 60, scope: 'openid chatgpt.tokens.use.direct', id_token: `e30.${claims}.sig` } });
  });
  await context.route('**/openai/api.openai.com/v1/*', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: { models: [{ slug: 'gpt-6.3-astra' }] } });
    bearers.push(route.request().headers().authorization);
    return route.fulfill(spent ? { status: 429, json: { error: { message: 'Limit reached.' } } }
      : stream({ type: 'response.output_text.delta', delta: 'fixed' }, { type: 'response.completed' }));
  });
  assert.ok(await page.isHidden('#athome'));
  await page.selectOption('#model', 'plan:gpt-6.3-astra');
  await page.click('#convert');
  assert.equal(await page.textContent('#error'), 'Sign in to ChatGPT first.');
  await page.waitForSelector('#signin[href*=code_challenge]');
  await page.click('#signin');
  await waitText(page, '#email', /player@example\.com/);
  assert.equal(authorize.get('redirect_uri'), 'http://127.0.0.1:8798/web/callback.html');
  assert.doesNotMatch(await page.evaluate(() => JSON.stringify(localStorage)), /access-|refresh-/);
  await page.selectOption('#model', 'plan:gpt-6.2-sol');
  await page.click('#convert');
  assert.equal(await page.textContent('#error'), "Your ChatGPT plan doesn't offer GPT-6.2 Sol.");
  await page.selectOption('#model', 'plan:gpt-6.3-astra');
  await page.click('#convert');
  await waitText(page, '#about', /No conversion is perfect/);
  await page.click('#again');
  await page.click('#again');
  spent = true;
  await page.click('#convert');
  await waitText(page, '#error', /You reached a ChatGPT usage limit/);
  assert.deepEqual(grants.map(g => g.refresh_token ?? g.code), ['code-1', 'refresh-1', 'refresh-2']);
  assert.deepEqual(bearers, ['Bearer access-2', 'Bearer access-3']);
}

try {
  await sleep(1000);
  await Promise.all([framed(), alone(), hosted('MacIntel', /Run locally\.command[^]*Open Anyway/, /\.bat|python3/),
    hosted('Win32', /Run locally\.bat/, /Open Anyway|python3/), hosted('Linux x86_64', /python3 web\/serve\.py site/, /Open Anyway|\.bat/), byKey(), onPlan()]);
  console.log('Site checks passed.');
} finally {
  await browser.close();
  host.close();
  server.kill();
}
