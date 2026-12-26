"""ScoreCheck — local PDF to MusicXML workbench."""

import os
import subprocess
import sys
import tempfile
import tkinter as tk
import webbrowser
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from pipeline import difference_count, pages, run_passes
from providers import PROVIDERS, Client
from stage_panel import StagePanel
from stages import StageLog, conversion_phases
from subscription import OpenCodeProvider, Subscription

ALL = "OpenCode · All providers"


class App:
    def __init__(self, root):
        self.root = root
        root.title("ScoreCheck  ·  Piano transcription")
        root.geometry(
            f"{min(1400, root.winfo_screenwidth() - 30)}x{min(860, root.winfo_screenheight() - 80)}"
        )
        root.minsize(970, 740)
        self.jobs = Queue()
        self.busy = False
        self.source = None
        self.pdf = None
        self.folder = None
        self.views = {}
        self.index = 0
        self.zoom = 1
        self.buttons = []
        self.provider = tk.StringVar(value="OpenAI")
        self.key = tk.StringVar()
        self.model = tk.StringVar()
        self.verify_scan = tk.BooleanVar(value=False)
        self.limit = tk.StringVar(value="32768")
        self.status = tk.StringVar(value="Choose a PDF to begin.")
        self.info = tk.StringVar(value="Local preview • No upload")
        self.view = tk.StringVar()
        self.page = tk.StringVar()
        self.base = Path.home() / "Documents" / "ScoreCheck"
        panel = ttk.Frame(root, padding=(20, 18))
        panel.pack(side="left", fill="y")

        def label(text):
            ttk.Label(panel, text=text, font=("Helvetica", 13, "bold")).pack(
                anchor="w", pady=(11, 3)
            )

        def button(parent, text, action):
            b = ttk.Button(parent, text=text, command=action)
            b.pack(fill="x", pady=2)
            self.buttons.append(b)
            return b

        ttk.Label(panel, text="ScoreCheck", font=("Helvetica", 24, "bold")).pack(
            anchor="w"
        )
        label("1   Source score")
        button(panel, "Open piano PDF…", self.choose)
        ttk.Label(panel, textvariable=self.info, wraplength=266).pack(anchor="w")
        label("2   Provider")
        self.mode = tk.StringVar(value="Subscription")
        self.modepick = ttk.Combobox(
            panel,
            values=(ALL, "Subscription", "API key"),
            textvariable=self.mode,
            state="readonly",
        )
        self.modepick.pack(fill="x", pady=(0, 4))
        self.modepick.bind("<<ComboboxSelected>>", self.mode_changed)
        self.catalog = {}
        self.search = tk.StringVar()
        self.findrow = ttk.Frame(panel)
        ttk.Label(self.findrow, text="Filter by provider name or ID").pack(anchor="w")
        searchrow = ttk.Frame(self.findrow)
        searchrow.pack(fill="x")
        self.refresh = ttk.Button(searchrow, text="Reload", command=self.load_catalog)
        self.refresh.pack(side="right")
        self.searchfield = ttk.Entry(searchrow, textvariable=self.search, width=16)
        self.searchfield.pack(side="left", expand=True, fill="x")
        self.buttons.extend([self.refresh, self.searchfield])
        self.search.trace_add("write", self.filter_providers)
        self.pick = ttk.Combobox(
            panel, textvariable=self.provider, values=list(PROVIDERS), state="readonly"
        )
        self.pick.pack(fill="x")
        self.pick.bind("<<ComboboxSelected>>", self.reset)
        self.options = ttk.Frame(panel)
        self.options.pack(fill="x")
        self.apibox = ttk.Frame(self.options)
        ttk.Label(self.apibox, text="API key  •  held in memory").pack(
            anchor="w", pady=(5, 0)
        )
        self.secret = ttk.Entry(self.apibox, textvariable=self.key, show="•")
        self.secret.pack(fill="x")
        row = ttk.Frame(self.apibox)
        row.pack(fill="x")
        ttk.Button(
            row,
            text="Get key ↗",
            command=lambda: webbrowser.open(PROVIDERS[self.provider.get()][3]),
        ).pack(side="left")
        connect = ttk.Button(row, text="Connect", command=self.connect)
        connect.pack(side="right")
        self.buttons.append(connect)
        self.subbox = ttk.Frame(self.options)
        self.connection = tk.StringVar()
        ttk.Label(self.subbox, textvariable=self.connection, wraplength=264).pack(
            anchor="w", pady=(6, 3)
        )
        row = ttk.Frame(self.subbox)
        row.pack(fill="x")
        for title, action in [
            ("Connect ↗", self.login),
            ("Refresh models", self.connect),
        ]:
            b = ttk.Button(row, text=title, command=action)
            b.pack(side="left", expand=True, fill="x")
            self.buttons.append(b)
        ttk.Label(panel, text="Vision model ID").pack(anchor="w", pady=(4, 0))
        self.models = ttk.Combobox(panel, textvariable=self.model, width=28)
        self.models.pack(fill="x")
        self.limits = row = ttk.Frame(self.apibox)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text="Max output tokens").pack(side="left")
        ttk.Entry(row, textvariable=self.limit, width=9).pack(side="right")
        self.reset()
        label("3   Transcribe and verify")
        verify = ttk.Checkbutton(panel, text="Verify scan (extra model calls)", variable=self.verify_scan)
        verify.pack(anchor="w")
        self.buttons.append(verify)
        button(panel, "Convert + correct", self.convert)
        button(panel, "Compare existing XML locally…", self.local)
        button(panel, "Choose output location…", self.location)
        button(panel, "Open results folder", self.open_folder)
        self.progress = ttk.Progressbar(panel, mode="indeterminate")
        self.progress.pack(fill="x", pady=(10, 6))
        ttk.Label(panel, textvariable=self.status, wraplength=260, justify="left").pack(
            anchor="w"
        )
        ttk.Separator(root, orient="vertical").pack(side="left", fill="y")
        self.source_times = []
        self.timeline = StagePanel(root)
        self.timeline.pack(side="right", fill="y")
        region = self.region = ttk.Frame(root, padding=10)
        region.pack(fill="both", expand=True)
        bar = ttk.Frame(region)
        bar.pack(fill="x", pady=(0, 7))
        self.tabs = ttk.Combobox(
            bar, textvariable=self.view, state="readonly", width=23
        )
        self.tabs.pack(side="left")
        self.tabs.bind("<<ComboboxSelected>>", self.draw)
        for txt, fn in [
            ("＋", lambda: self.scale(1.25)),
            ("−", lambda: self.scale(0.8)),
            ("Fit", lambda: self.scale(0)),
        ]:
            ttk.Button(bar, text=txt, command=fn, width=4).pack(side="right")
        ttk.Button(bar, text="‹", width=3, command=lambda: self.move(-1)).pack(
            side="left"
        )
        ttk.Label(bar, textvariable=self.page).pack(side="left")
        ttk.Button(bar, text="›", width=3, command=lambda: self.move(1)).pack(
            side="left"
        )
        self.toggle_button = ttk.Button(
            region, text="Hide stages ›", command=self.toggle_stages
        )
        self.toggle_button.pack(side="bottom", anchor="e")
        self.summary = tk.StringVar(
            value="Preview the source, both passes and their differences here."
        )
        ttk.Label(region, textvariable=self.summary, wraplength=550).pack(
            side="bottom", pady=5
        )
        box = ttk.Frame(region)
        box.pack(expand=True, fill="both")
        self.canvas = c = tk.Canvas(box, bg="#e1e7eb", highlightthickness=0)
        xbar = ttk.Scrollbar(box, command=c.xview, orient="horizontal")
        ybar = ttk.Scrollbar(box, command=c.yview)
        c.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        c.grid(row=0, column=0, sticky="nsew")
        xbar.grid(row=1, column=0, sticky="ew")
        ybar.grid(row=0, column=1, sticky="ns")
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        c.bind("<Configure>", self.draw)
        c.bind(
            "<MouseWheel>", lambda e: c.yview_scroll(-1 if e.delta > 0 else 1, "units")
        )
        c.bind("<ButtonPress-1>", lambda e: c.scan_mark(e.x, e.y))
        c.bind("<B1-Motion>", lambda e: c.scan_dragto(e.x, e.y, gain=1))
        self.poll()

    def toggle_stages(self):
        if self.timeline.winfo_manager():
            self.timeline.pack_forget()
            self.toggle_button.configure(text="‹ Show stages")
        else:
            self.timeline.pack(before=self.region, side="right", fill="y")
            self.toggle_button.configure(text="Hide stages ›")

    def show_times(self, snapshot):
        self.jobs.put(("times", snapshot))

    def mode_changed(self, *_):
        if self.mode.get() == ALL:
            self.findrow.pack(before=self.pick, fill="x", pady=(0, 4))
            self.search.set("")
            self.load_catalog()
        else:
            self.findrow.pack_forget()
            self.pick["values"] = list(PROVIDERS)
            self.provider.set("OpenAI")
            self.reset()

    def load_catalog(self):
        self.model.set("")
        self.models["values"] = ()
        self.status.set("Reading providers from OpenCode…")
        self.task(lambda: self.jobs.put(("catalog", OpenCodeProvider("").catalog())))

    def filter_providers(self, *_):
        query = self.search.get().lower().strip()
        names = [n for n in self.catalog if query in n.lower()]
        self.pick["values"] = names
        if self.provider.get() not in names:
            self.provider.set(names[0] if names else "")
        self.reset()

    def reset(self, *_):
        self.key.set("")
        self.model.set("")
        self.models["values"] = ()
        self.subbox.pack_forget()
        self.apibox.pack_forget()
        if self.mode.get() != "API key":
            self.connection.set("Managed by OpenCode")
            self.subbox.pack(fill="x")
            self.models.configure(state="normal")
            if self.mode.get() == ALL:
                record = self.catalog.get(self.provider.get())
                if not record:
                    self.status.set("No match. Clear the filter or reload providers.")
                    return
                auth = ", ".join(record["connected"]) or "no saved connection"
                self.connection.set(f"{auth} • {len(record['models'])} vision models")
                self.models["values"] = record["models"]
                if record["models"]:
                    self.model.set(record["models"][0])
                methods = ", ".join(record["methods"]) or "OpenCode configuration"
                self.status.set(
                    "Disabled in OpenCode."
                    if record["disabled"]
                    else f"Access via {methods}. Provider charges may apply."
                )
                return
            self.status.set(
                "Sign in through OpenCode or refresh models if already connected."
            )
            return
        self.apibox.pack(fill="x")
        self.models.configure(state="normal")
        self.model.set(PROVIDERS[self.provider.get()][2])
        self.models["values"] = ()
        self.status.set("Enter a key or set " + PROVIDERS[self.provider.get()][1] + ".")

    def client(self):
        if self.mode.get() == ALL:
            if self.provider.get() not in self.catalog:
                raise ValueError("Select an OpenCode provider.")
            return OpenCodeProvider(
                self.catalog[self.provider.get()]["id"], self.model.get()
            )
        if self.mode.get() == "Subscription":
            return Subscription(self.provider.get(), self.model.get())
        return Client(
            self.provider.get(), self.key.get(), self.model.get(), self.limit.get()
        )

    def lock(self, on):
        self.busy = on
        for b in self.buttons + [self.secret, self.models]:
            b.configure(state="disabled" if on else "normal")
        self.modepick.configure(state="disabled" if on else "readonly")
        self.pick.configure(state="disabled" if on else "readonly")
        if on:
            self.progress.start()
        else:
            self.progress.stop()

    def task(self, fn):
        if self.busy:
            return
        self.lock(True)

        def worker():
            try:
                fn()
            except Exception as exc:  # noqa: BLE001 - show worker failures in the UI
                self.jobs.put(("error", str(exc) or type(exc).__name__))
            finally:
                self.jobs.put(("done", None))

        Thread(target=worker, daemon=True).start()

    def update(self, msg):
        self.jobs.put(("status", msg))

    def poll(self):
        try:
            while True:
                k, v = self.jobs.get_nowait()
                if k == "times":
                    self.timeline.show(v)
                if k == "done":
                    self.lock(False)
                if k == "status":
                    self.status.set(v)
                if k == "error":
                    self.status.set("Stopped. Completed files are preserved.")
                    messagebox.showerror("ScoreCheck", v[:1200])
                if k == "catalog":
                    self.catalog = {f"{r['name']}  ·  {r['id']}": r for r in v}
                    if (
                        not self.provider.get() in self.catalog
                        and not self.search.get()
                    ):
                        self.provider.set(
                            next(
                                (
                                    name
                                    for name, r in self.catalog.items()
                                    if r["models"]
                                ),
                                "",
                            )
                        )
                    self.filter_providers()
                    if self.provider.get():
                        self.status.set(
                            f"{len(v)} OpenCode providers. Select a provider and check its billing before converting."
                        )
                if k == "models":
                    self.models["values"] = v
                    if v and self.model.get().split("#", 1)[0] not in v:
                        self.model.set(
                            next(
                                (
                                    s
                                    for s in v
                                    if s.startswith(
                                        ("gpt-4.1", "gemini-2.5-flash", "claude-sonnet")
                                    )
                                ),
                                v[0],
                            )
                        )
                    self.status.set(
                        f"Connected. {len(v)} model IDs listed. Choose one that supports images."
                    )
                    if self.mode.get() == "Subscription":
                        self.status.set(f"OpenCode connected • {len(v)} vision models.")
                if k == "source":
                    self.source, self.folder, self.pdf, self.source_times = v
                    name = self.pdf.name
                    files, data = self.source
                    bars = sum(len(s["bars"]) - 1 for p in data for s in p["systems"])
                    self.info.set(
                        f"{name} • {len(files)} pages\n{bars} estimated measures"
                        if bars
                        else f"{name} • Image mode, no paired staves detected"
                    )
                    self.views = {}
                    self.zoom = 1
                    self.index = 0
                    self.add(
                        "Original",
                        files,
                        "Local preview. Inspect source/evidence.json for extraction details.",
                    )
                    self.status.set("Ready. Your score is still local.")
                if k == "newrun":
                    self.views = {"Original": self.views["Original"]}
                    self.tabs["values"] = ["Original"]
                    self.view.set("Original")
                    self.draw()
                if k == "result":
                    title, r = v
                    if not r["pages"]:
                        self.status.set(
                            "Check failed. " + r["report"]["validationError"][:155]
                        )
                    else:
                        issues = difference_count(r["report"])
                        note = ("No reliable vector comparison for all pages. Review the page images."
                                if issues is None else f"{issues} estimated staff / measure differences. See comparison.json for details.")
                        if r["diff"]:
                            self.add(
                                title + " · difference",
                                r["diff"],
                                "Red = missing ink. Blue = added ink. Spacing changes also show up.",
                            )
                        self.add(title, r["pages"], note)
        except Empty:
            pass
        finally:
            self.root.after(90, self.poll)

    def add(self, title, files, caption):
        self.views[title] = (files, caption)
        self.tabs["values"] = list(self.views)
        self.view.set(title)
        self.draw()

    def draw(self, *_):
        c = self.canvas
        c.delete("all")
        if self.view.get() not in self.views:
            c.create_text(
                c.winfo_width() / 2,
                c.winfo_height() / 2,
                text="Open a PDF to preview the score",
                fill="#445769",
                font=("Helvetica", 17),
            )
            return
        files, caption = self.views[self.view.get()]
        self.index = max(0, min(self.index, len(files) - 1))
        self.page.set(f"{self.index + 1} / {len(files)}")
        self.summary.set(caption)
        with Image.open(files[self.index]) as im:
            w, h = c.winfo_width(), c.winfo_height()
            ratio = self.zoom * min((w - 16) / im.width, (h - 16) / im.height)
            img = im.resize(
                (max(1, int(im.width * ratio)), max(1, int(im.height * ratio))),
                Image.Resampling.LANCZOS,
            )
        self.photo = ImageTk.PhotoImage(img)
        w = max(w, img.width)
        h = max(h, img.height)
        c.create_image(w / 2, h / 2, image=self.photo)
        c.configure(scrollregion=(0, 0, w, h))

    def move(self, n):
        self.index += n
        self.draw()

    def scale(self, n):
        self.zoom = min(4, max(0.5, self.zoom * n)) if n else 1
        self.draw()

    def login(self):
        try:
            api = self.client()
        except ValueError as e:
            return messagebox.showinfo("Provider", str(e))
        self.status.set("Checking OpenCode sign-in methods…")
        self.task(lambda: self.update(api.login()))

    def connect(self):
        if self.mode.get() == ALL:
            return self.load_catalog()
        try:
            api = self.client()
        except ValueError as e:
            return messagebox.showerror("Connection", str(e))
        if isinstance(api, Subscription):
            self.models["values"] = ()
            self.model.set("")
            self.status.set("Looking up OpenCode vision models…")
        else:
            self.status.set("Checking API key…")
        self.task(lambda: self.jobs.put(("models", api.models())))

    def location(self):
        dest = filedialog.askdirectory()
        if dest:
            self.base = Path(dest)
            self.status.set("For newly opened PDFs use " + dest)

    def choose(self):
        path = filedialog.askopenfilename(filetypes=[("PDF", "*.pdf")])
        if not path:
            return

        def work():
            self.update("Rendering pages and extracting notation…")
            self.base.mkdir(parents=True, exist_ok=True)
            out = Path(tempfile.mkdtemp(prefix="score-", dir=self.base))
            log = StageLog(out, ["Source"], self.show_times)
            try:
                source = pages(Path(path), out / "source", log)
            finally:
                log.finish()
            self.jobs.put(("source", (source, out, Path(path), log.rows)))

        self.task(work)

    def open_folder(self):
        if not self.folder:
            return self.status.set("Open a PDF first.")
        if sys.platform == "win32":
            os.startfile(self.folder)
        else:
            subprocess.Popen(
                ["open" if sys.platform == "darwin" else "xdg-open", str(self.folder)]
            )

    def local(self):
        if not self.source:
            return self.status.set("Open a PDF first.")
        path = filedialog.askopenfilename(filetypes=[("MusicXML", "*.musicxml *.xml")])
        if path:
            self.start(local=path)

    def convert(self):
        if not self.source:
            return self.status.set("Open a PDF first.")
        try:
            api = self.client()
        except ValueError as e:
            return messagebox.showerror("Provider", str(e))
        if isinstance(api, Subscription) and not api.model:
            return messagebox.showinfo(
                "OpenCode",
                "Click Refresh models and select a vision model first.",
            )
        api.verify_scan = self.verify_scan.get()
        self.start(api=api)

    def start(self, api=None, local=None):
        def work():
            out = Path(tempfile.mkdtemp(prefix="run-", dir=self.folder))
            self.jobs.put(("newrun", None))
            log = StageLog(
                out,
                ["Local"] if local else conversion_phases(api),
                self.show_times,
                self.source_times,
            )
            try:
                for title, r in run_passes(
                    out, self.source, api, local, self.update, log, self.pdf
                ):
                    self.jobs.put(("result", (title, r)))
                    if not r["validated"] or not r["pages"] or not r["report"]:
                        return
            finally:
                log.finish()
            if r["pages"]:
                review = r.get("review", {}).get("status", "").replace("_", " ")
                self.update(("Review · " + review + ". " if review else "")
                            + "Finished. Review the renders and open the results folder to get your files.")

        self.task(work)


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
