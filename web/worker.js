// Python (Pyodide), MuseScore and ONNX Runtime, off the page's thread. browser.py drives them.
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs';
import * as ort from 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.31.1/dist/ort.webgpu.min.mjs';
import WebMscore from 'https://cdn.jsdelivr.net/npm/webmscore@1.2.1/webmscore.cdn.mjs';

// The desktop app's own files, one folder up.
const SHARED = ['generation.py', 'score_events.py', 'verification.py', 'scan_guide.py',
  'pipeline.py', 'notation.py', 'sections.py', 'providers.py', 'stages.py',
  'schema/musicxml.xsd', 'schema/xlink.xsd', 'schema/xml.xsd'];
const LOCAL = ['browser.py', 'onnxruntime.py'];

self.musescore = async (source, data, target) => {
  // Its constructor reads document.baseURI, which a worker lacks. Other libraries must not see a document.
  self.document = { baseURI: import.meta.url };
  const loading = WebMscore.load(source, data);
  delete self.document;
  const score = await loading;
  try {
    return await (target === 'pdf' ? score.savePdf() : score.saveMsc(target));
  } finally { score.destroy(); }
};

// The segmentation model is fp16 and runs far faster on a GPU that supports that.
const gpu = navigator.gpu?.requestAdapter().then(a => a?.features.has('shader-f16'), () => false);

self.readModel = async name => {  // site/converter.js gets them elsewhere
  const response = await fetch(new URL('models/' + name, import.meta.url));
  if (!response.ok) throw Error(`Missing homr model ${name}. Run web/get-models.sh.`);
  return response.arrayBuffer();
};
self.loadModel = async name => ort.InferenceSession.create(await self.readModel(name), {
  executionProviders: name.startsWith('segnet') && await gpu ? ['webgpu', 'wasm'] : ['wasm'],
  logSeverityLevel: 3,
});
const ARRAYS = { float32: Float32Array, float16: Uint16Array, int64: BigInt64Array };
self.tensor = (type, bytes, dims) => new ort.Tensor(type, new ARRAYS[type](bytes.buffer), dims);
self.tensorBytes = ({ data }) => new Uint8Array(data.buffer, data.byteOffset, data.byteLength);

// As with urllib, the timeout covers each wait for data, not the whole answer.
self.request = async (url, options, seconds) => {
  const abort = new AbortController();
  let timer;
  const wait = promise => {
    clearTimeout(timer);
    timer = setTimeout(() => abort.abort(Error(`No data for ${seconds} seconds.`)), seconds * 1000);
    return promise;
  };
  try {
    const response = await wait(fetch(url, { ...options, signal: abort.signal }));
    const reader = response.body.getReader();
    const parts = [];
    for (let part; !(part = await wait(reader.read())).done;) parts.push(part.value);
    return {
      ok: response.ok, status: response.status, reason: response.statusText,
      body: new Uint8Array(await new Blob(parts).arrayBuffer()),
    };
  } finally { clearTimeout(timer); }
};

export const started = (async () => {
  const py = await loadPyodide();
  const files = [...SHARED.map(f => ['../' + f, f]), ...LOCAL.map(f => [f, f])];
  py.FS.mkdirTree('/app/schema');
  await Promise.all([
    py.loadPackage(['micropip', 'numpy', 'lxml', 'pillow', 'cryptography', 'charset-normalizer']),
    ...files.map(async ([url, name]) => {
      const response = await fetch(new URL(url, import.meta.url));
      if (!response.ok) throw Error(`Could not load ${name} (HTTP ${response.status}).`);
      py.FS.writeFile('/app/' + name, new Uint8Array(await response.arrayBuffer()));
    }),
  ]);
  await py.runPythonAsync(`
import sys, micropip
sys.path.insert(0, "/app")
# deps=False: Pyodide supplies the rest, some at versions older than these packages ask for.
await micropip.install(
    ["pdfplumber==0.11.11", "pdfminer.six==20260107", "pypdfium2==5.16.0"], deps=False)
`);
  return { py, handle: py.pyimport('browser').handle };
})();
started.catch(error => postMessage({ kind: 'fatal', text: String(error.message || error) }));

// serve.py passes ChatGPT requests on, because blockers stop them in the browser. It answers 401: no key sent.
self.findRelay = async () => {
  const relay = new URL('../openai/', import.meta.url);
  const response = await fetch(relay).catch(() => null);
  return response?.status === 401 ? relay.href : 'https://';
};

// One at a time: a ChatGPT sign-in can finish while a conversion is running.
let last = started;
self.onmessage = ({ data }) => {
  last = last.catch(() => {}).then(async () => (await started).handle.callPromising(data));
};
