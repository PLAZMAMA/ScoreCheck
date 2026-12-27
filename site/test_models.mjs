// Offline checks, with simulated providers: node --test site/test_models.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ask, MODELS } from './models.js';
import server from './server.js';
import { stepOf } from './steps.js';

let sent;
const reply = response => {
  globalThis.fetch = async (url, init) => {
    sent = { url, headers: init?.headers, body: init?.body && JSON.parse(init.body) };
    if (response instanceof Error) throw response;
    return response;
  };
};
// The provider answers with these events, in pieces that do not line up with them.
const answer = (...events) => {
  const bytes = new TextEncoder().encode(events.map(e => `event: x\r\ndata: ${JSON.stringify(e)}\r\n\r\n`).join('').trimEnd());
  reply(new Response(new ReadableStream({
    start(c) {
      for (let i = 0; i < bytes.length; i += 7) c.enqueue(bytes.slice(i, i + 7));
      c.close();
    },
  })));
};
const asked = id => ask(MODELS.find(m => m.id === id), 'secret', { prompt: 'Fix it', images: ['AAAA'] }, new AbortController().signal);
const openai = delta => ({ type: 'response.output_text.delta', delta });
const claude = delta => ({ type: 'content_block_delta', delta });
const gemini = (text, more, finishReason) => ({ candidates: [{ content: { parts: [{ text, ...more }] }, finishReason }] });

test('GPT is asked at extra high effort and its streamed answer joined', async () => {
  answer({ type: 'response.created', response: { error: null } }, openai('<sco♯'), openai('re/>'), { type: 'response.completed', response: {} });
  assert.equal(await asked('gpt-6.3-astra'), '<sco♯re/>');
  assert.equal(sent.url, 'https://api.openai.com/v1/responses');
  assert.equal(sent.headers.Authorization, 'Bearer secret');
  assert.deepEqual([sent.body.model, sent.body.reasoning, sent.body.store, sent.body.stream], ['gpt-6.3-astra', { effort: 'xhigh' }, false, true]);
  assert.ok(!('max_output_tokens' in sent.body));
  assert.match(JSON.stringify(sent.body), /data:image\/png;base64,AAAA/);
});

test("Claude is asked at extra high effort and its thinking left out", async () => {
  answer({ type: 'message_start' }, claude({ type: 'thinking_delta', thinking: 'hm' }), claude({ type: 'text_delta', text: '<score/>' }),
    { type: 'message_delta', delta: { stop_reason: 'end_turn' } }, { type: 'message_stop' });
  assert.equal(await asked('claude-opus-5-6'), '<score/>');
  assert.equal(sent.url, 'https://api.anthropic.com/v1/messages');
  assert.equal(sent.headers['x-api-key'], 'secret');
  assert.deepEqual([sent.body.model, sent.body.output_config, sent.body.max_tokens], ['claude-opus-5-6', { effort: 'xhigh' }, 128000]);
});

test('Gemini is asked at extra high effort and its thoughts left out', async () => {
  answer(gemini('hm', { thought: true }), gemini('<score'), gemini('/>', {}, 'STOP'));
  assert.equal(await asked('gemini-4-hydrogen'), '<score/>');
  assert.equal(sent.url, 'https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:streamGenerateContent?alt=sse');
  assert.deepEqual(sent.body.generationConfig, { thinkingConfig: { thinkingLevel: 'xhigh' } });
});

test('an unfinished answer is never taken for a score', async () => {
  for (const [id, error, ...events] of [
    ['gpt-6.2-sol', /broke off/, openai('<sco')],
    ['gpt-6.2-sol', /cut off/, openai('<sco'), { type: 'response.incomplete', response: {} }],
    ['claude-sonnet-5-6', /cut off/, claude({ text: '<sco' }), { type: 'message_delta', delta: { stop_reason: 'max_tokens' } }],
    ['gemini-4-neon', /cut off/, gemini('<sco', {}, 'MAX_TOKENS')],
    ['claude-opus-5-6', /Claude Opus 5\.6 gave no score \(refusal\)/, { type: 'message_delta', delta: { stop_reason: 'refusal' } }],
    ['claude-opus-5-6', /Claude Opus 5\.6 stopped\. Overloaded/, { type: 'error', error: { message: 'Overloaded' } }],
    ['gpt-6.3-astra', /GPT-6\.3 Astra stopped\. Server error/, { type: 'response.failed', response: { error: { message: 'Server error' } } }],
    ['gpt-6.3-astra', /Too fast/, { type: 'error', message: 'Too fast' }],
  ]) {
    answer(...events);
    await assert.rejects(asked(id), error);
  }
});

test('a refused request says why, without the key', async () => {
  reply(Response.json({ error: { message: 'Incorrect API key: secret' } }, { status: 401 }));
  await assert.rejects(asked('gpt-6.3-astra'), { message: 'OpenAI refused the request (HTTP 401). Incorrect API key: [hidden]' });
  reply(new Response('Bad gateway', { status: 502 }));
  await assert.rejects(asked('gemini-4-neon'), { message: 'Google refused the request (HTTP 502). Bad gateway' });
  reply(new TypeError('Failed to fetch'));
  await assert.rejects(asked('gpt-6.3-astra'), /couldn't reach OpenAI/);
});

test("each of the pipeline's stages belongs to a step", () => {
  const steps = (model, ...stages) => stages.map(([phase, stage]) => stepOf(phase, stage, model)).map(s => `${s.at + 1}/${s.of} ${s.text}`);
  assert.deepEqual(steps(undefined, ['', ''], ['Source', 'Render original pages'], ['Draft', 'Transcribe with homr'], ['Draft', 'Engrave with MuseScore']),
    ['1/4 Getting the converter ready', '2/4 Rendering the PDF', '3/4 Reading the notes with homr', '4/4 Engraving the score']);
  assert.deepEqual(steps('GPT', ['Draft', 'Transcribe with model'], ['Draft', 'Compare with original'], ['Correction', 'Validate MusicXML'], ['Correction', 'Save report']),
    ['3/6 Reading the notes with GPT', '4/6 Checking the draft', '5/6 Correcting the draft with GPT', '6/6 Engraving the score']);
});

test("the server passes on homr's models and nothing else", async () => {
  const get = (path, init) => server.fetch(new Request('https://app.test' + path, init));
  reply(new Response('PK'));
  const model = await get('/models/segnet_1-fp16.zip');
  assert.equal(sent.url, 'https://github.com/liebharc/homr/releases/download/onnx_checkpoints/segnet_1-fp16.zip');
  assert.match(model.headers.get('Cache-Control'), /immutable/);
  for (const path of ['/models/', '/models/x.onnx', '/models/../x.zip', '/models/..%2Fx.zip', '/models/a/b.zip', '/x']) assert.equal((await get(path)).status, 404);
  assert.equal((await get('/models/x.zip', { method: 'POST' })).status, 404);
  for (const down of [new Response('', { status: 404 }), new Error('down')]) {
    reply(down);
    const failed = await get('/models/x.zip');
    assert.deepEqual([failed.status, failed.headers.get('Cache-Control')], [502, null]);
  }
  assert.equal((await get('/')).headers.get('Location'), 'https://app.test/site/');
});
