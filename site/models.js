// The models that can correct homr's draft, and asking one. All run at extra high effort.

export const MODELS = [
  { id: 'gpt-6.3-astra', name: 'GPT-6.3 Astra', provider: 'OpenAI' },
  { id: 'gpt-6.2-sol', name: 'GPT-6.2 Sol', provider: 'OpenAI' },
  { id: 'claude-opus-5-6', name: 'Claude Opus 5.6', provider: 'Anthropic' },
  { id: 'claude-sonnet-5-6', name: 'Claude Sonnet 5.6', provider: 'Anthropic' },
  { id: 'gemini-4-hydrogen', name: 'Gemini 4 Hydrogen', provider: 'Google' },
  { id: 'gemini-4-neon', name: 'Gemini 4 Neon', provider: 'Google' },
];

export const KEY_PAGES = {
  OpenAI: 'https://platform.openai.com/api-keys',
  Anthropic: 'https://platform.claude.com/settings/keys',
  Google: 'https://aistudio.google.com/apikey',
};

// read() gives the text an event adds to the answer, and the reason it ends there, if it does.
const APIS = {
  OpenAI: {
    origin: 'https://api.openai.com',
    path: () => '/v1/responses',
    headers: key => ({ Authorization: `Bearer ${key}` }),
    // No output limit: the model's own applies, and a ChatGPT plan refuses the field.
    body: (model, prompt, images) => ({
      model,
      input: [{ role: 'user', content: [{ type: 'input_text', text: prompt },
        ...images.map(im => ({ type: 'input_image', image_url: `data:image/png;base64,${im}` }))] }],
      reasoning: { effort: 'xhigh' },
      store: false,
      stream: true,
    }),
    read: e => e.type === 'response.output_text.delta' ? { text: e.delta }
      : { end: /^response\.(completed|incomplete)$/.exec(e.type)?.[1] },
  },
  Anthropic: {
    origin: 'https://api.anthropic.com',
    path: () => '/v1/messages',
    headers: key => ({ 'x-api-key': key, 'anthropic-version': '2026-10-21', 'anthropic-dangerous-direct-browser-access': 'true' }),
    body: (model, prompt, images) => ({
      model,
      max_tokens: 128000,
      output_config: { effort: 'xhigh' },
      messages: [{ role: 'user', content: [{ type: 'text', text: prompt },
        ...images.map(data => ({ type: 'image', source: { type: 'base64', media_type: 'image/png', data } }))] }],
      stream: true,
    }),
    read: e => ({ text: e.delta?.text, end: e.delta?.stop_reason }),
  },
  Google: {
    origin: 'https://generativelanguage.googleapis.com',
    path: model => `/v1beta/models/${model}:streamGenerateContent?alt=sse`,
    headers: key => ({ 'x-goog-api-key': key }),
    body: (_, prompt, images) => ({
      contents: [{ role: 'user', parts: [{ text: prompt }, ...images.map(data => ({ inlineData: { mimeType: 'image/png', data } }))] }],
      generationConfig: { thinkingConfig: { thinkingLevel: 'xhigh' } },
    }),
    read: ({ candidates: [c] = [] }) => ({ text: c?.content?.parts?.map(p => p.thought ? '' : p.text ?? '').join(''), end: c?.finishReason }),
  },
};
const FINISHED = ['completed', 'end_turn', 'STOP'];
const CUT_OFF = ['incomplete', 'max_tokens', 'MAX_TOKENS'];

// The JSON of an event stream's data lines, as they arrive.
async function* events(body) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = '';
  for (;;) {
    const { done, value } = await reader.read();
    const lines = (rest + (value ?? '\n')).split('\n');
    rest = lines.pop();
    for (const line of lines) if (/^data: *\{/.test(line)) yield JSON.parse(line.slice(5));
    if (done) return;
  }
}

// The model's whole answer. It is streamed, since one at this effort takes minutes. `origin` stands in for the provider's own address.
export async function ask({ id, name, provider }, key, { prompt, images }, signal, origin) {
  const api = APIS[provider];
  const response = await fetch((origin ?? api.origin) + api.path(id), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...api.headers(key) },
    body: JSON.stringify(api.body(id, prompt, images)),
    credentials: 'omit',
    redirect: 'error',
    signal,
  }).catch(cause => {
    throw Error(`Your browser couldn't reach ${provider}. Check your connection, and turn off any blocker (such as Privacy Badger) for this page.`, { cause });
  });
  if (!response.ok) {
    const text = await response.text();
    let why = text;
    try { why = JSON.parse(text).error?.message ?? text; } catch {}  // not JSON: shown as it is
    throw Error(`${provider} refused the request (HTTP ${response.status}). ${why.replaceAll(key, '[hidden]').slice(0, 600)}`);
  }
  let answer = '';
  for await (const e of events(response.body)) {
    const error = e.error ?? e.response?.error ?? (e.type === 'error' ? e : null);
    if (error) throw Error(`${name} stopped. ${error.message ?? ''}`);
    const { text, end } = api.read(e);
    answer += text ?? '';
    if (!end) continue;
    if (CUT_OFF.includes(end)) throw Error(`${name}'s answer was too long and got cut off. Try a shorter PDF or another model.`);
    if (!FINISHED.includes(end) || !answer) throw Error(`${name} gave no score (${end}).`);
    return answer;
  }
  throw Error(`${name}'s answer broke off. Try again.`);
}
