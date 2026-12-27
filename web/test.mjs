// Runs the page in Chrome with simulated providers and ChatGPT sign-in. From the ScoreCheck folder:
//   npm install --no-save playwright-core
//   node web/test.mjs /path/to/score.pdf /path/to/score.musicxml
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const [pdf, musicxml] = process.argv.slice(2);
const answer = readFileSync(musicxml, 'utf8');
const root = fileURLToPath(new URL('..', import.meta.url));
const server = spawn('python3', ['-m', 'http.server', '8799', '--bind', '127.0.0.1'], { cwd: root, stdio: 'ignore' });
const browser = await chromium.launch({ channel: 'chrome' });
try {
  await sleep(1000);
  const context = await browser.newContext();
  const page = await context.newPage();
  page.on('dialog', dialog => dialog.accept());
  const requests = [];
  const replies = ['<bad>', answer];  // the first correction must be rejected and retried
  await context.route(/api\.(openai|anthropic)\.com/, route => {
    const request = route.request();
    const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*' };
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 200, headers: cors });
    requests.push(request);
    if (spent && request.method() === 'POST') return route.fulfill({ status: 429, headers: cors,
      json: { error: { code: 'subscription_sharing_usage_limit_exceeded', message: 'Limit reached.' } } });
    if (request.headers().authorization?.startsWith('Bearer access-')) return route.fulfill(request.method() === 'GET'
      ? { headers: cors, json: { models: [{ slug: 'gpt-b', visibility: 'list' }, { slug: 'gpt-x', visibility: 'hide' }, { slug: offered, visibility: 'list' }] } }
      : { headers: cors, body: stream(answer) });
    if (request.url().endsWith('/v1/models') && request.headers()['x-api-key'] === 'wrong')
      return route.fulfill({ status: 401, headers: cors, json: { error: { message: 'invalid key wrong' } } });
    if (request.method() === 'GET') return route.fulfill({ headers: cors, json: { data: [{ id: 'model-b' }, { id: 'model-a' }] } });
    route.fulfill({ headers: cors, json: { output: [{ content: [{ type: 'output_text', text: replies.shift() }] }] } });
  });
  // ChatGPT: a sign-in tab, tokens that expire at once, and streamed answers.
  const grants = [];
  let asked, allowed = 'openid chatgpt.tokens.use.direct', offered = 'gpt-6.3-astra', spent = false;
  await context.route(/auth\.openai\.com/, route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/authorize')) {
      asked = url.searchParams;
      const back = new URLSearchParams({ code: 'code-1', state: asked.get('state'), client_id: 'oaiapp_1' });
      return route.fulfill({ contentType: 'text/html', body: `<script>location = '${asked.get('redirect_uri')}?${back}'</script>` });
    }
    const form = Object.fromEntries(new URLSearchParams(route.request().postData()));
    grants.push({ path: url.pathname.split('/').pop(), ...form });
    const claims = Buffer.from(JSON.stringify({ aud: 'oaiapp_1', nonce: asked.get('nonce'), email: 'player@example.com' }));
    route.fulfill({ headers: { 'access-control-allow-origin': '*' }, json: url.pathname.endsWith('/revoke') ? {} : {
      access_token: `access-${grants.length}`, refresh_token: `refresh-${grants.length}`, expires_in: 60,
      scope: allowed, id_token: `e30.${claims.toString('base64url')}.sig` } });
  });
  const stream = text => [
    { type: 'response.created', response: {} },
    ...text.match(/[^]{1,5000}/g).map(delta => ({ type: 'response.output_text.delta', delta })),
    { type: 'response.completed', response: { output: [] } },
  ].map(event => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join('');

  const status = () => page.textContent('#status');
  const idle = () => page.waitForSelector('#progress[hidden]', { state: 'attached', timeout: 300000 });
  const pick = async (button, file) => {
    const chooser = page.waitForEvent('filechooser');
    await page.click(button);
    await (await chooser).setFiles(file);
    await page.waitForSelector('#progress:not([hidden])', { state: 'attached' });
    await idle();
  };
  const views = () => page.locator('#view option').allTextContents();

  await page.goto('http://127.0.0.1:8799/web/');
  assert.ok(await page.isHidden('#signin'));  // nothing to click before it works
  await page.emulateMedia({ colorScheme: 'light' });
  await page.click('#theme');
  assert.equal(page.url(), 'http://127.0.0.1:8799/web/?theme=dark');
  assert.equal(await page.getAttribute('html', 'data-theme'), 'dark');
  await page.waitForSelector('#fields:enabled', { timeout: 120000 });

  assert.equal(await page.inputValue('#provider'), '');
  assert.ok(await page.isHidden('#key') && await page.isHidden('#signin') && await page.isHidden('#model'));
  await page.selectOption('#provider', 'Anthropic');
  await page.fill('#key', 'wrong');
  await page.click('#connect');
  await idle();
  assert.match(await status(), /Anthropic HTTP 401 — invalid key \[hidden\]/);
  assert.equal(requests[0].headers()['anthropic-dangerous-direct-browser-access'], 'true');
  await page.fill('#key', 'right');
  await page.click('#connect');
  await idle();
  assert.match(await status(), /2 model IDs/);

  await pick('#open', pdf);
  await pick('#compare', musicxml);
  assert.deepEqual(await views(), ['Original', 'Local · difference', 'Local']);

  requests.length = 0;
  await page.selectOption('#provider', '');
  assert.ok(await page.isHidden('#verify'));
  await page.click('#convert');
  await idle();
  assert.match(await status(), /^Finished/);
  assert.deepEqual(await views(), ['Original', 'Draft · difference', 'Draft']);
  assert.ok(await page.isEnabled('#save'));
  assert.equal(requests.length + grants.length, 0);

  await page.selectOption('#provider', 'ChatGPT');
  assert.ok(await page.isVisible('#verify') && !await page.isChecked('#verify'));
  await page.click('#convert');
  assert.match(await status(), /Sign in to ChatGPT first/);
  const signin = async outcome => {
    const popup = page.waitForEvent('popup');
    await page.click('#signin');
    await (await popup).waitForEvent('close');
    await page.waitForFunction(text => document.querySelector('#status').textContent.includes(text), outcome);
    await idle();
  };
  allowed = 'openid';
  await signin('without permission to use your ChatGPT plan');
  assert.ok(await page.isVisible('#signin') && await page.isHidden('#account'));
  allowed = 'openid chatgpt.tokens.use.direct';
  grants.length = 0;
  await signin('uses GPT-6.3 Astra at medium thinking effort');
  assert.equal(asked.get('client_id'), 'dynamic_agent_client');
  assert.equal(asked.get('redirect_uri'), 'http://127.0.0.1:8799/web/callback.html');
  assert.equal(asked.get('code_challenge'), createHash('sha256').update(grants[0].code_verifier).digest('base64url'));
  assert.equal(grants[0].client_id, 'oaiapp_1');
  assert.equal(await page.textContent('#email'), 'player@example.com');
  assert.match(await page.textContent('#account'), /Uses GPT-6.3 Astra at medium thinking effort/);
  assert.ok(await page.isHidden('#model'));  // the model is fixed
  assert.doesNotMatch(await page.evaluate(() => JSON.stringify(localStorage)), /access-|refresh-/);
  requests.length = 0;
  await page.click('#convert');
  await idle();
  assert.match(await status(), /^Finished/);
  assert.deepEqual(await views(), ['Original', 'Draft · difference', 'Draft', 'Corrected · difference', 'Corrected']);
  assert.equal(requests.length, 1);
  const sent = requests[0].postDataJSON();
  assert.ok(sent.stream === true && sent.store === false && !('max_output_tokens' in sent) && sent.model === 'gpt-6.3-astra');
  assert.deepEqual(sent.reasoning, { effort: 'medium' });
  // Each request refreshed the expired token with the newest refresh token.
  assert.deepEqual(grants.slice(1).map(g => [g.grant_type, g.refresh_token]), [['refresh_token', 'refresh-1'], ['refresh_token', 'refresh-2']]);
  assert.equal(requests[0].headers().authorization, 'Bearer access-3');

  // Out of usage: say so, and keep homr's draft.
  spent = true;
  await page.click('#convert');
  await idle();
  assert.match(await status(), /reached a ChatGPT usage limit.*Manage usage.*Limit reached/s);
  assert.deepEqual(await views(), ['Original', 'Draft · difference', 'Draft']);
  assert.ok(await page.isEnabled('#save'));
  spent = false;

  const last = `refresh-${grants.length}`;
  await page.click('#signout');
  await idle();
  assert.match(await status(), /Signed out of ChatGPT/);
  assert.deepEqual([grants.at(-1).path, grants.at(-1).token], ['revoke', last]);
  offered = 'gpt-other';
  await signin('does not offer GPT-6.3 Astra');
  await page.click('#convert');
  assert.match(await status(), /does not offer GPT-6.3 Astra/);
  assert.deepEqual(await views(), ['Original', 'Draft · difference', 'Draft']);  // nothing ran
  await page.click('#signout');
  await idle();
  assert.ok(await page.isVisible('#signin') && await page.isHidden('#account'));

  await page.selectOption('#provider', 'OpenAI');
  assert.equal(await page.inputValue('#key'), '');
  await page.fill('#key', 'test');
  requests.length = 0;
  await page.click('#convert');
  await idle();
  assert.match(await status(), /^Finished/);
  assert.deepEqual(await views(), ['Original', 'Draft · difference', 'Draft', 'Corrected · difference', 'Corrected']);
  const content = requests.map(r => r.postDataJSON().input[0].content);
  assert.equal(content.length, 2);
  assert.match(content[1][0].text, /Validation errors:/);
  assert.ok(content[0].length >= 3 && content[0].slice(1).every(c => c.image_url.startsWith('data:image/png;base64,iVBOR')));

  const saved = page.waitForEvent('download');
  await page.click('#save');
  assert.match(readFileSync(await (await saved).path(), 'utf8'), /<\/score-partwise>\s*$/);
  console.log('Web checks passed.');
} finally {
  await browser.close();
  server.kill();
}
