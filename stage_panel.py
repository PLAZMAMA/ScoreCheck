"""Tk view of the current preparation and conversion stages."""

from time import perf_counter
from tkinter import ttk

from stages import duration


class StagePanel(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=(12, 16))
        self.rows = []
        self.started = None
        self.layout = None
        self.total = ttk.Label(self, text="—", font=("Helvetica", 16, "bold"))
        ttk.Label(self, text="Processing time", font=("Helvetica", 15, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        self.total.grid(row=0, column=1, sticky="e")
        self.sub = ttk.Label(self, text="Open a PDF to begin.", wraplength=300)
        self.sub.grid(row=1, column=0, columnspan=2, sticky="w", pady=(5, 10))
        self.body = ttk.Frame(self)
        self.body.grid(row=2, column=0, columnspan=2, sticky="new")
        self.body.columnconfigure(0, weight=1, minsize=161)
        self.body.columnconfigure(1, minsize=68)
        self.body.columnconfigure(2, minsize=78)
        self.columnconfigure(0, weight=1)
        self.after(150, self.tick)

    def build(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.groups = {}
        self.labels = []
        line = 0
        for row in self.rows:
            phase = row["phase"]
            if phase not in self.groups:
                ttk.Separator(self.body).grid(
                    row=line, column=0, columnspan=3, sticky="ew", pady=6
                )
                line += 1
                font = ("Helvetica", 13, "bold")
                ttk.Label(self.body, text=phase, font=font).grid(
                    row=line, column=0, sticky="w", pady=(2, 5)
                )
                total = ttk.Label(self.body, font=font)
                total.grid(row=line, column=1, columnspan=2, sticky="e")
                self.groups[phase] = total
                line += 1
            name = ttk.Label(self.body, text=row["stage"], font=("Helvetica", 12))
            state = ttk.Label(self.body, font=("Helvetica", 11, "bold"))
            elapsed = ttk.Label(self.body, font="TkFixedFont")
            name.grid(row=line, column=0, sticky="w", pady=2)
            state.grid(row=line, column=1, sticky="e")
            elapsed.grid(row=line, column=2, sticky="e")
            self.labels.append((state, elapsed))
            line += 1

    def show(self, snapshot):
        self.rows, self.started = snapshot
        layout = [(r["phase"], r["stage"]) for r in self.rows]
        if layout != self.layout:
            self.layout = layout
            self.build()
        self.render()

    def render(self):
        sums = {}
        current = None
        colors = {
            "Done": "#219569",
            "Running": "#287fd1",
            "Failed": "#e25142",
            "Blocked": "#888888",
            "Skipped": "#888888",
            "Pending": "#888888",
        }
        for r, (state, elapsed) in zip(self.rows, self.labels):
            value = r["seconds"]
            flag = r["state"]
            if flag == "Running":
                current = r["phase"] + " · " + r["stage"]
                value = (value or 0) + max(0, perf_counter() - self.started)
                if r.get("attempt", 1) > 1:
                    current += f" · attempt {r['attempt']}"
            label = flag
            if r.get("attempt", 1) > 1:
                label = f"{flag} ×{r['attempt']}"
            state.configure(text=label, foreground=colors[flag])
            elapsed.configure(text=duration(value) if value is not None else "—")
            if value is not None:
                sums[r["phase"]] = sums.get(r["phase"], 0) + value
        for phase, label in self.groups.items():
            label.configure(text=duration(sums[phase]) if phase in sums else "—")
        self.total.configure(text=duration(sum(sums.values())) if sums else "—")
        if current:
            self.sub.configure(text=current)
        elif len(self.groups) > 1:
            self.sub.configure(
                text="This run  "
                + duration(sum(v for k, v in sums.items() if k != "Source"))
                + "   ·   Source time included above"
            )
        else:
            self.sub.configure(text="Source preparation")

    def tick(self):
        if self.started is not None:
            self.render()
        self.after(150, self.tick)
