# ScoreCheck

A local Python desktop app for testing short piano PDF transcriptions. Start with one or two pages.

## Run the simple page on your computer

The page then offers **ChatGPT plan** sign-in, which the hosted page can't. [Download the ZIP](https://github.com/PLAZMAMA/ScoreCheck/archive/refs/heads/main.zip) and open it. It needs Python 3.9 or later.

- **Mac:** double-click **Run locally.command**. **The first time, macOS blocks it.** Click **Done**, not Move to Trash. Open System Settings, choose **Privacy & Security**, scroll down and click **[Open Anyway](https://support.apple.com/en-us/102445)**. If macOS offers to install the command line developer tools, which include Python, accept and open the file again.
- **Windows:** extract the whole ZIP, then double-click **Run locally.bat**. If Windows warns you, choose **More info**, then **Run anyway**.
- **Linux:** run `python3 web/serve.py site` in the folder.

Keep the window that opens while you use ScoreCheck. [More about the page](#simple-page-and-hosted-site).

## On this Mac

Double-click **Launch ScoreCheck.command** in the extracted folder. The launcher looks for a local virtual environment, the installed Codex Python runtime and then Python on your PATH. It can use the Poppler tools in that runtime. It installs nothing. Both OpenCode modes also need Node.js and OpenCode v2. If needed, run the following from Terminal in the extracted directory.

```sh
bash "Launch ScoreCheck.command"
```

## Draft with homr

By default, the first pass runs [homr](https://github.com/liebharc/homr) locally. Normally only the second (correction) pass calls a model. Install it once. The first run downloads its models.

```sh
uv tool install --python 3.12 "homr[cpu]==1.0.0"
```

If `homr` is not on PATH or in `~/.local/bin`, set HOMR_BIN to its full path. If the homr draft fails MusicXML 4.0 validation, the model transcribes the draft instead. If homr finds no staves, the run stops with an error.

## First test without an API key

1. Select **Open piano PDF** and choose the original score. View pages with the arrows, zoom with + and drag to pan.
2. Select **Compare existing XML locally** and pick an uncompressed MusicXML file for that score. This uses Poppler, pdfplumber and MuseScore locally.
3. Choose **Local · difference** in the preview list. Red shows source ink missing from the render. Blue shows added ink. Black shows agreement. Open the results folder for the detailed report.

## Connect to any OpenCode provider

1. Choose **OpenCode · All providers** in the first provider menu. This loads the live OpenCode catalog. Filter by name or ID and select the provider from the dropdown.
2. For an existing connection, choose an available vision model. To add credentials, click **Connect**. OpenCode handles the interactive choices in Terminal, including OAuth and API keys where supported. For environment-only integrations, follow the displayed instructions and restart the OpenCode service after changing its environment.
3. Click **Refresh models** after connecting. **Reload** also refreshes the entire catalog. If no vision models appear, check your OpenCode credentials and enabled models. Text-only providers can be connected, but this converter requires a chat model that accepts images and returns text.
4. Select **Convert + correct**. Verify the full provider/model ID before selecting it, because your score is sent without a further prompt. OpenCode uses its configured credentials, including keys and environment variables. Charges may apply. Select **Subscription** instead if you want ScoreCheck's separate subscription-only checks.

Both catalog and model availability depend on your local OpenCode version, account and configuration. Configure custom endpoints in your global OpenCode profile. Sessions run in a temporary directory, so settings scoped to an unrelated project are not loaded. The UI shows available credential types, not a guarantee that an account is valid. For routes without interactive login, configure access in OpenCode itself.

## Use a subscription through OpenCode

Choose **Subscription** and a provider. If already signed in through OpenCode, click **Refresh models**. Otherwise click **Connect** and finish the official login in Terminal or the browser. On macOS you may see a prompt to let the launcher open Terminal. Click **Refresh models** after sign-in, pick an image-capable model and select **Convert + correct**.

- **OpenAI** uses OpenCode’s ChatGPT sign-in. Use an eligible ChatGPT plan. In OpenCode itself you can instead run `/connect` and choose OpenAI → Sign in with ChatGPT.
- **Anthropic** uses Claude Agent. Install Claude Code and sign in with your Claude account. If ScoreCheck launches Claude login, click **Connect** a second time after finishing to connect Claude Agent. The equivalent manual steps are `claude auth login` and selecting Claude Agent in OpenCode’s `/connect`.
- **Google** requires an OpenCode version and account offering the Google AI Ultra pilot. Version 2.4.6 on the test Mac does not expose this option. The app checks for an Ultra OAuth method. Google access with an API key remains available separately. Review Google’s pilot data terms before using it. Content may be reviewed by humans.

Check [OpenCode provider support](https://opencode.ai/docs/providers/) for current requirements. You need Node.js 22 or later and OpenCode **v2** on PATH. The ZIP includes the official OpenCode 2.4.6 Promise client runtime for [SDK access](https://opencode.ai/docs/build/sdk/). No npm install is required for the ZIP. To restore dependencies from source, run `npm ci --ignore-scripts` in the app directory. This integration targets v2.4.6. Other releases may change sign-in methods or API details.

The Python adapter calls the Node bridge over standard input. Sign-in uses the provider’s CLI flow. The SDK discovers the local OpenCode service or starts it, checks connections and model capabilities, and creates a separate session per pass. The bridge supplies PNGs inline, denies built-in OpenCode tools, reads the result and requests session removal afterward. OpenCode may continue running. Its settings, plugins, logs and provider policies apply. Use a trusted profile. No provider session cookies are copied by ScoreCheck.

The app blocks missing credentials and detected key or environment connections for the selected integration in subscription mode. It never switches to the direct API automatically. Review your active OpenCode account, plan limits, overage settings and routing before submitting. Two passes can involve additional provider requests. If available models or credentials change, refresh the list. OpenCode manages output limits.

On macOS both OpenCode modes give the model one tool of ScoreCheck's own: Python for cropping, enlarging and measuring the pages and for editing the draft. It runs in the system sandbox (`sandbox-exec`). It can read and write only its work folder, and read the Python installation and system files. It has no network and cannot see your other files. Each call stops after 120 seconds. On other systems, in API mode and in the web app the model gets no tool and works from the images alone. Expect more time and plan usage with the tool.

Run `node test_sdk.mjs` to exercise mocked subscription, error handling and the sandbox without accounts or model usage.

## Use a direct API key

Choose **API key** in the authentication selector.


1. Select OpenAI, Google or Anthropic. **Get key** opens the provider's key page in your browser. Paste an API key into the masked field or start the app with OPENAI_API_KEY, GEMINI_API_KEY or ANTHROPIC_API_KEY set. The app uses API authentication. It cannot use a chat subscription login or session cookies. Keys entered in the app remain in memory and are cleared on provider changes or exit.
2. **Connect** checks the key by requesting the model list. It sends no sheet music. The dropdown can include text-only models and may omit models on subsequent result pages. Choose an image-capable model or type its exact API ID. If your key can generate but cannot list models, enter the ID directly. Adjust the output budget to the model's limit.
3. **Convert + correct** sends the score to the provider immediately, without a confirmation prompt. homr writes the draft locally. The correction pass allows up to three validation attempts per section. See the retry and verification options below for additional requests. A long score is corrected in sections (see below), with up to three requests for each. Standard correction includes source images, extracted evidence, the draft XML and its renders. Full comparison feedback and difference maps are included only when all pages have paired vector events. If the homr draft fails validation, the model gets up to three attempts at the draft. Correction starts only after successful validation, rendering and comparison. A correction that leaves notes in a two-staff score without voice or staff tags also counts as failed. If correction fails validation, it is retried with the rejected XML and validation diagnostics. After three failed attempts the run stops. Local comparison never sends requests. Provider policies apply to all uploaded content. Only submit authorized scores.
   Models can decline to return a very long score in one reply. If the homr draft is over 120 KB of compact XML, the model corrects it in sections, one request at a time, and ScoreCheck joins them. Cuts fall only between measures: at a page start if possible, else at a system start, else at another barline. If any section fails, the run stops without a corrected score. The draft generation request itself is never split.
4. Review **Draft** and **Corrected**. Both attempts are kept. A second pass can introduce errors. API failures or truncated outputs stop the run. For context, image or output limits try a smaller PDF, a model with larger limits or an appropriate output budget.

## Command line and agents

`./scorecheck` runs the same conversion without the window. It sends the score to the provider without asking, and requests may be billable.

```sh
./scorecheck models --provider OpenAI
./scorecheck convert score.pdf --provider OpenAI --model MODEL_ID -o score.musicxml
OPENAI_API_KEY=... ./scorecheck convert score.pdf --mode api --provider OpenAI
```

`--mode` is `subscription` (default), `api` or `opencode`. Except in `api` mode, add `#effort` to the model to set its reasoning effort, such as `openai/gpt-6.3-astra#xhigh`. Without it the model runs at OpenCode's default. A wrong effort is an error that lists the choices. Sign in to OpenCode first, in the app or in OpenCode itself. In `opencode` mode, `models` without `--provider` lists the provider IDs.

stdout is one JSON object and progress goes to stderr. The exit code is 0 on success, 1 on failure and 2 on bad usage. On success it has `musicxml`, `run_dir`, `differences` and `timing_warnings`. A null differences value means vector comparison was unavailable on at least one page. On failure it has `error`, and `musicxml` if a validated draft exists (see `stage`). An existing `-o` file is never overwritten. A run can take several minutes.

## Verify a scan

Select **Verify scan (extra model calls)** in the desktop or web app, or add `--verify-scan` to a conversion. It is off by default. In the desktop OpenCode model field you can type a model with an effort suffix. The following example uses the selected subscription and consumes plan usage.

```sh
./scorecheck convert score.pdf --provider OpenAI --model 'openai/gpt-6.3-astra#xhigh' --verify-scan
```

1. Before homr runs, the model reads each original page in a separate request. It receives that one page, the event format and the preceding page's musical state. The model must return a valid compact table of systems, bars and visible events. Malformed JSON or invalid fields get one more attempt. If reading still fails, the run stops. Each page is checkpointed under `reading/`.
2. ScoreCheck compares the table with the draft and records `corrected/draft-disagreements.json`. With matching inventories, sections receive the relevant originals and event rows, and each correction must preserve the agreed measure count. If the inventories differ, the model gets the full source inventory to reconcile it. On macOS the isolated Python tool can load `reading.json`, `score_events.py` and `scan_guide.py` to check a correction before saving it. The guide estimates skew, staff centers, barlines, pitch steps, stem support and rest positions. It needs NumPy for the measurements.
3. After MuseScore renders the correction, ScoreCheck compares visible events and checks individual voices. When the inventories align, one optional review request covers up to 12 measures with the most flags. It sends measure XML, the reading and paired images with the original above the rendering. Both crops use a common staff scale. Uncertain crop boundaries fall back to page images. If the counts disagree or there are no flags, the review request is skipped.
4. The reviewer can suggest stem and rest position edits by note index or replace a flagged measure. The harness checks scope, signatures, non-note content, schema, voice tags, timing, ties and source disagreements. It renders the result again before publishing it as `corrected/score.musicxml`. A rejected repair or a failed review keeps the previous correction. When a repair succeeds, `before-review/` retains the previous XML and renders. Compare these two versions separately in a benchmark.

The CLI returns a `review` field in this mode. Inspect `review/review.json` for all flags, selected ordinals and any remaining disagreements. Status `unaligned` needs a manual count check. Status `kept_candidate` means a review or repair failed, with the failed step recorded. Counts and inferred barlines are estimates. Matching counts alone cannot establish correct alignment. Voice gaps, displaced rests, tie endpoints near repeats and partial voices can be intentional.

### Recover an interrupted run

```sh
./scorecheck convert score.pdf --provider OpenAI --model 'openai/gpt-6.3-astra#xhigh' \
  --verify-scan --resume-from /path/to/score-PRIOR
```

Point to the previous CLI `run_dir`, or the desktop `run-…` folder containing `corrected/` or `reading/`. Each invocation writes a new run. It reruns local processing and reuses only matching, validated page readings, correction sections or whole corrections. It checks input image hashes, prompt, requested settings, implementation and output hashes. Earlier runs without checkpoints cannot be resumed. A flagged post-render review runs again. Resume may therefore make billable requests.

Each provider attempt writes `generation-*.json` in its phase folder with requested settings, input and prompt hashes, sizes, duration, failure category, and tool-call counts when tools were offered. Provider status and request IDs are recorded when available on failures. A returned response must still pass validation. The harness retries a 429, 502 or 503 once only with a short explicit retry delay (up to 30 seconds) and no quota or billing indication. It does not automatically replay ambiguous timeouts. Raw scores, rejected responses and tool logs elsewhere in the run folder can contain sensitive material.

### Evaluate completed scores and failures

From this checkout, use the sibling benchmark's existing visual report. Optional result set names restrict the comparison.

```sh
python3 benchmark_summary.py ../results/visual-scan.json gpt-6.3-astra-medium-harness gpt-6.3-astra-xhigh-harness
```

**All inputs** keeps the scorer's failed-file penalties. **Completed** uses each result set's successful scores. **Paired** includes only scores completed by every selected set. Rates average per score and perfect measures are pooled. The command reads the existing report without changing the benchmark or running a provider.

## Web app

`web/` is the same app as a static page. There is no server code: Python, homr, MuseScore and the PDF tools run inside the browser tab. Use a current Chrome, Edge, Firefox or Safari (at least 137, 137, 153 and 27).

```sh
web/get-models.sh   # once: downloads homr's models (146 MB) into web/models
python3 web/serve.py
```

Run both from this folder. The second opens http://127.0.0.1:8765/web/ in your browser. The first visit also downloads the tools from jsDelivr and PyPI, so it needs a connection.

Under **Correct homr's draft with**, choose one:

- **Nothing • homr only** (default) needs no account and sends the score nowhere. You get homr's draft and its comparison with the original. homr leaves out tempo markings and can miss dynamics or add slurs, so review the result.
- **ChatGPT plan** signs in through OpenAI's [plan usage preview](https://developers.openai.com/siwc/token-sharing-open-source). OpenAI allows it for open-source and locally run apps and returns the sign-in only to 127.0.0.1, so it works at the address above, not at localhost or on a public site. For a hosted copy, ask OpenAI for access first. It always uses GPT-6.3 Astra at medium thinking effort. Its requests to OpenAI go through web/serve.py on your computer, because Privacy Badger and other blockers stop them in the browser. With another web server they go directly. The sign-in lasts until you close or reload the tab. ChatGPT's settings limit or disconnect the app.
- **OpenAI, Google or Anthropic API key** works at any address. The key stays in the tab's memory and goes only to the provider.

What differs from the desktop app:

- There are no OpenCode modes, so Claude and Google subscriptions work only in the desktop app.
- Results live in the tab until you download them: the MusicXML alone, or a .zip with the same folders as the desktop app. Closing or reloading the tab discards them. The page warns first.
- MuseScore is an older web build (4.0). Its note spacing is tightened so systems keep their breaks, but beam angles differ, so expect more estimated differences than on the desktop, even for a correct score.
- homr is slower than on the desktop: about 20 to 30 seconds a page on an M-series Mac, more without a GPU the browser can use.

The page loads pipeline.py, generation.py, verification.py, score_events.py, scan_guide.py, notation.py, sections.py, providers.py, stages.py and schema/ from this folder, so changes there apply to both apps. web/browser.py replaces the two things a browser lacks: external programs and urllib. web/onnxruntime.py lets homr use onnxruntime-web.

To host it, upload those files and `web/` with the same layout to any static host that accepts 53 MB files. homr is AGPL-3.0 and the MuseScore build is GPL, so check their terms before you make it public. The simple page below is ready to host.

Both this page and the simple one below follow the system's light or dark theme. The button at the top switches it, and `?theme=light` or `?theme=dark` in the address chooses it.

`web/test.mjs` runs the page in Chrome with simulated providers and ChatGPT sign-in. Its first lines show how.

## Simple page and hosted site

`site/` is a simpler page on the same converter: choose or drop a PDF, pick a model, watch the steps, get the score. It has none of the comparison tools. It is the one to host. Locally, `python3 web/serve.py site` opens it at http://127.0.0.1:8765/site/, without `web/get-models.sh`.

| Convert with | Models, all at extra high effort | Needs |
|---|---|---|
| homr only | none | Nothing. The PDF stays on the device. |
| API key | GPT-6.3 Astra, GPT-6.2 Sol, Claude Opus 5.6, Claude Sonnet 5.6, Gemini 4 Hydrogen, Gemini 4 Neon | A key from the provider, which gets the PDF's pages and charges for them. The key stays in the tab's memory. |
| ChatGPT plan | GPT-6.3 Astra, GPT-6.2 Sol | The page at 127.0.0.1. OpenAI returns a sign-in nowhere else, so the hosted site has a **Run locally** button instead. It downloads `main` from GitHub, launchers included. |

It needs the same browsers as the web app. The first conversion downloads about 130 MB of homr's models, and the browser keeps them.

`npx wrangler deploy` puts it on Cloudflare as a Worker named scorecheck (`wrangler.jsonc`). `.assetsignore` picks the files that go up, and `site/server.js` passes on homr's models, which are too large for static files there.

Another app can show the page in a frame and play its scores, as Smart Score does. `_headers` lists the apps that may, and the first lines of `site/app.js` list the messages.

`node --test site/test_models.mjs` and `node site/test.mjs` check it. The second runs a real conversion in Chrome; its first lines show how.

## Results

The default location is Documents/ScoreCheck. Choose a different location before opening a PDF. Each PDF gets a new score folder and each conversion a separate run folder. These files persist until you remove them.

- source/ contains page images, pdfinfo text and evidence.json. Scans keep their own resolution, up to 4000 pixels on the long edge. Other PDFs are drawn at 200 dpi. The source PDF is untouched.
- run-…/draft/ and run-…/corrected/ contain score.musicxml, score.pdf, images, evidence.json and comparison.json when successful. Offline runs use local/. Check invalid.txt for a rejected response.
- work-…/ in those folders is what the model's Python worked on, with one folder per attempt. The .log file next to it has every program it ran and the output.
- comparison.json lists missing and extra glyphs, displaced symbols, path changes, estimated measure differences, page differences and timing warnings. The first page entry contains score-wide timing checks for gaps, overlaps, written durations, displaced rests and tie endpoints. Scans with no vector events have no symbol counts. Raw pixel differences remain available locally and are sensitive to layout.

## Portable setup

Use Python 3.11 or later with Tk, Poppler (pdfinfo and pdftoppm) on PATH and MuseScore Studio 4. On macOS install MuseScore in Applications and use Homebrew for Poppler if needed. If the MuseScore executable is elsewhere, set MUSESCORE_BIN to its full path. Run these commands from this folder using a Python installation with Tk support.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scorecheck.py
```

The optional offline integration test takes an existing PDF and its MusicXML. It uses simulated API responses and local MuseScore exports.

```sh
python -m unittest discover
node test_sdk.mjs
python test_local.py /path/to/score.pdf /path/to/score.musicxml
```

## Scope and implementation

- scorecheck.py implements the Tk interface. providers.py connects directly to [OpenAI](https://developers.openai.com/api/docs/guides/images-vision), [Google](https://ai.google.dev/gemini-api/docs/image-understanding) and [Anthropic](https://platform.claude.com/docs/en/build-with-claude/vision).
- notation.py generalizes the original PDF coordinate analysis and comparison scripts. It works best with embedded SMuFL glyphs, horizontal five-line staves and a piano grand staff. It groups aligned heads, infers pitches from clefs and staff positions, estimates duration from flags, beams and dots, and suggests simple voice assignments. Multi-voice writing, accidentals, ties, clef changes and complex rhythms need visual review. It does not include a hard-coded transcription.
- Scans, outlines and nonstandard encodings may yield few or no useful glyphs. The model still receives the page images. Page reflow and differences in fonts, margins or staff scale can overwhelm geometric comparisons. A zero count does not certify a transcription.
- tool.mjs is the model's sandboxed Python.
- sections.py splits long drafts between measures and joins the corrected sections. Run `python test_sections.py` to test it offline.
- pipeline.py contains the prompt, Poppler and MuseScore commands, XML parsing and timing checks. The bundled [W3C MusicXML 4.0 schemas](https://github.com/w3c/musicxml/tree/v4.0/schema) retain their original notices. Validation checks structure. Pickup measures, tuplets and complex meters can require manual review.

## Processing time

The right panel lists stages for the source PDF and each pass. **Running** shows a live timer. **Done** and **Failed** show measured durations. **Skipped** means the stage did not run. Select **Hide stages** for more preview space and **Show stages** to restore the panel.

The top total counts source preparation once and adds the current run. The run subtotal excludes source preparation. These figures sum timed work, including model response waits. They exclude idle time between opening a PDF and starting a run. Model times also include prompt preparation and provider communication.

**Open results folder** shows the source timings in timings.json and a separate run-…/timings.json for each conversion or local comparison. Files record seconds for each stage and are updated as stages finish. A skipped stage has a null duration. The timing data stays local.

Repeated stages show an attempt count and cumulative elapsed time. See timings.json for individual durations, invalid-N.txt for each rejected output and validation-N.json for its diagnostic. For a score corrected in sections, these are invalid-SECTION-N.txt and validation-SECTION-N.json, and each corrected section is kept as section-SECTION.musicxml. **Blocked** means the correction pass never started.

## License

ScoreCheck is licensed under [AGPL-3.0](LICENSE). The MusicXML schemas in schema/ keep their own W3C notices. [OpenCode's license](licenses/OPENCODE-LICENSE.txt) covers its client, which npm installs.
