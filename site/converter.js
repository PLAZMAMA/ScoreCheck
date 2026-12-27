// Converts one PDF, in a worker of its own.
// In:  { pdf: Uint8Array, correct: boolean }
// Out: browser.py's messages (times, status, result), then done or error. With `correct`, a model corrects homr's
//      draft, and the page asks it, so no key comes in here: { kind: 'ask', prompt, images: PNGs in base64 },
//      with a port that takes { answer } or { error }.
import { unzipSync } from 'https://cdn.jsdelivr.net/npm/fflate@0.8.4/esm/browser.js';
import { started } from '../web/worker.js';

const CONVERT = `
import base64, js, browser
from pyodide.ffi import run_sync, to_js
from stages import conversion_phases

class Model:
    def generate(self, prompt, files):
        return run_sync(js.ask(prompt, to_js([base64.b64encode(f.read_bytes()).decode() for f in files])))

def convert(pdf, correct):
    client = Model() if correct else None
    try:
        browser.open_pdf("", pdf)
        browser.run(conversion_phases(client), client=client)
    except Exception as exc:
        browser.send("error", text=str(exc) or type(exc).__name__)
    else:
        browser.send("done")

convert
`;

self.ask = (prompt, images) => new Promise((resolve, reject) => {
  const { port1, port2 } = new MessageChannel();
  port1.onmessage = ({ data }) => data.error ? reject(Error(data.error)) : resolve(data.answer);
  postMessage({ kind: 'ask', prompt, images }, [port2]);
});

// server.js and web/serve.py pass these on from homr's release: GitHub does not let a page fetch them.
self.readModel = async name => {
  const response = await fetch(new URL('../models/' + name.replace(/\.onnx$/, '.zip'), import.meta.url));
  if (!response.ok) throw Error(`Could not download ${name} (HTTP ${response.status}).`);
  return Object.values(unzipSync(new Uint8Array(await response.arrayBuffer())))[0];
};

const convert = async ({ pdf, correct }) => {
  const { py } = await started;
  await (await py.runPythonAsync(CONVERT)).callPromising(pdf, correct);
};
self.onmessage = ({ data }) => convert(data).catch(error => postMessage({ kind: 'error', text: String(error.message || error) }));
