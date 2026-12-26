"""A window that shows what takes up the RAM, with one button to free it. Double-click to start.

Looks like https://github.com/Anshuman-Singh-14/training-tracker
"""

import ctypes
import json
import os
import time
import tkinter as tk
from bisect import bisect

import ram

PAGE, CARD, GRID, AXIS = "#0b0b0b", "#191919", "#303030", "#474747"
STRIPES = "#272727", "#111111"  # every other row of the list
INK, SOFT, BLUE = "#efefef", "#9c9c9c", "#338ced"
GOOD, WARN, BAD = "#0aac23", "#fbb315", "#dc3c3d"
# Easy to tell apart next to each other, also for colour-blind people.
COLORS = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23")
OTHER, SYSTEM = "#7a7a7a", "#4a4a4a"
OTHER_NAME, SYSTEM_NAME = "Other apps", "Windows and shared"
TITLE = "RAM tracker"
SMALL, NORMAL = ("Segoe UI", 9), ("Segoe UI", 10)
STRONG, BIG = ("Segoe UI Semibold", 11), ("Segoe UI Semibold", 20)
IN_USE, BEHIND, MINIMISED = 2, 5, 15  # seconds between measurements
HISTORY = 600  # seconds
SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ram-tracker.json")


def gb(value: float) -> str:
    return f"{value / ram.GB:.1f} GB" if value >= 1000 * ram.MB else f"{value / ram.MB:.0f} MB"


def ago(seconds: float) -> str:
    if seconds < 1:
        return "now"
    return f"{seconds:.0f} sec ago" if seconds < 90 else f"{seconds / 60:.0f} min ago"


class Colors:
    """An app keeps its colour for as long as it is one of the big ones."""

    def __init__(self):
        self.slots: list[str | None] = [None] * len(COLORS)

    def update(self, apps: list[ram.App]) -> None:
        """Wants the biggest first. The limits have some slack, so colours don't flicker."""
        big = [a for a in apps if a.name not in ram.SYSTEM_ROWS and a.bytes > 40 * ram.MB]
        keep = {app.name for app in big[: len(COLORS) + 2]}
        self.slots = [name if name in keep else None for name in self.slots]
        for app in big[: len(COLORS)]:
            if app.bytes > 80 * ram.MB and app.name not in self.slots and None in self.slots:
                self.slots[self.slots.index(None)] = app.name

    def of(self, name: str) -> str:
        if name in ram.SYSTEM_ROWS:
            return SYSTEM
        return COLORS[self.slots.index(name)] if name in self.slots else OTHER

    def layers(self) -> list[tuple[str, str]]:
        big = [(name, color) for name, color in zip(self.slots, COLORS) if name]
        return [(SYSTEM_NAME, SYSTEM), *big, (OTHER_NAME, OTHER)]


class Card(tk.Canvas):
    def __init__(self, parent, scale: float, colors: Colors):
        super().__init__(parent, bg=CARD, width=100, height=100, highlightthickness=0)
        self.unit, self.colors = scale, colors
        self.bind("<Configure>", lambda _: self.draw())

    def text(self, x: float, y: float, text: str, anchor="nw", fill=SOFT, tags="") -> int:
        return self.create_text(x, y, text=text, anchor=anchor, fill=fill, font=SMALL, tags=tags)


class History(Card):
    """All RAM over time, as one coloured layer for each big app.

    Only the layers move with each measurement. The rest is drawn again when it changes.
    """

    def __init__(self, parent, scale: float, colors: Colors, total: int):
        super().__init__(parent, scale, colors)
        self.total = total
        self.points: list[tuple[float, dict[str, int]]] = []  # time, bytes by app
        self.heights: list[list[int]] = []  # for each point, the top of each layer in bytes
        self.marks: list[float] = []  # when RAM was freed
        self.pointer: int | None = None
        self.shown: object = None  # what the fixed parts were drawn for
        self.hovered: object = None
        self.bind("<Motion>", lambda event: self.point(event.x))
        self.bind("<Leave>", lambda _: self.point(None))

    def add(self, apps: list[ram.App]) -> None:
        now, values = time.time(), {SYSTEM_NAME: 0, OTHER_NAME: 0}
        for app in apps:
            small = OTHER_NAME if app.bytes < 40 * ram.MB else app.name
            name = SYSTEM_NAME if app.name in ram.SYSTEM_ROWS else small
            values[name] = values.get(name, 0) + app.bytes
        self.points.append((now, values))
        self.heights.append(self.stack(values))
        old = sum(moment < now - HISTORY for moment, _ in self.points)
        del self.points[:old], self.heights[:old]

    def stack(self, values: dict[str, int]) -> list[int]:
        tops, height = [], 0
        for name, _ in self.colors.layers()[:-1]:
            height += values.get(name, 0)
            tops.append(height)
        return [*tops, sum(values.values())]

    def draw(self) -> None:
        u = self.unit
        self.area = left, top, right, bottom = (
            46 * u, 40 * u, self.winfo_width() - 16 * u, self.winfo_height() - 74 * u
        )  # fmt: skip
        if not self.points or right - left < 50 or bottom - top < 30:
            return
        layers = self.colors.layers()
        if self.shown != (self.area, layers):
            self.shown = self.area, layers
            self.draw_fixed(layers)
        last = self.points[-1][0]
        scale = (right - left) / max(30, last - self.points[0][0])  # it zooms out as it fills
        self.places = [right - (last - moment) * scale for moment, _ in self.points]
        # At most one point for every 3 pixels. The newest is always there.
        columns, edge = [], float("inf")
        for number in range(len(self.points) - 1, -1, -1):
            if self.places[number] <= edge - 3 or number == 0:
                edge = self.places[number]
                columns.append((edge, self.heights[number]))
        if len(columns) == 1:
            columns.append((columns[0][0] - 3 * u, columns[0][1]))
        per_byte = (bottom - top) / self.total
        below = [n for x, _ in reversed(columns) for n in (x, bottom)]
        for layer, item in enumerate(self.items):
            line = [(x, bottom - tops[layer] * per_byte) for x, tops in columns]
            self.coords(item, *(n for spot in line for n in spot), *below)
            below = [n for spot in reversed(line) for n in spot]
        self.delete("mark")
        self.marks = [moment for moment in self.marks if moment >= self.points[0][0]]
        for moment in self.marks:
            x = right - (last - moment) * scale
            self.create_line(x, top, x, bottom, fill=INK, dash=(3, 3), tags="mark")
            self.text(x, top - 2, "freed", "s", tags="mark")
        self.coords(self.start, self.places[0], bottom + 4 * u)
        self.itemconfigure(self.start, text=ago(last - self.points[0][0]))
        self.itemconfigure(self.end, text="now" if self.places[0] < right - 130 * u else "")
        self.hovered = None
        self.hover()

    def draw_fixed(self, layers: list[tuple[str, str]]) -> None:
        self.delete("all")
        self.heights = [self.stack(values) for _, values in self.points]
        u = self.unit
        left, top, right, bottom = self.area
        self.text(12 * u, 10 * u, "RAM over time, GB")
        for part in (0, 0.25, 0.5, 0.75, 1):
            y = bottom - part * (bottom - top)
            self.create_line(left, y, right, y, fill=GRID)
            self.text(left - 6 * u, y, f"{self.total / ram.GB * part:.0f}", "e")
        # The outline in the colour of the card makes a gap between the layers.
        self.items = [self.create_polygon([0] * 6, fill=c, outline=CARD) for _, c in layers]
        self.start = self.text(0, 0, "")
        self.end = self.text(right, bottom + 4 * u, "", "ne")
        x, y = 12 * u, bottom + 26 * u
        for name, color in layers:
            text = self.text(x + 15 * u, y, name)
            if self.bbox(text)[2] > self.winfo_width() - 8 * u and x > 12 * u:
                x, y = 12 * u, y + 19 * u
                self.coords(text, x + 15 * u, y)
            self.create_rectangle(x, y + 4 * u, x + 10 * u, y + 14 * u, fill=color, width=0)
            x = self.bbox(text)[2] + 14 * u

    def point(self, x: int | None) -> None:
        self.pointer = x
        self.hover()

    def hover(self) -> None:
        if not self.shown:
            return
        number = None
        if self.pointer is not None:
            number = min(bisect(self.places, self.pointer), len(self.places) - 1)
            if number and self.pointer - self.places[number - 1] < self.places[number] - self.pointer:
                number -= 1
        if number == self.hovered:
            return
        self.hovered = number
        self.delete("hover")
        if number is None:
            return
        u = self.unit
        left, top, right, bottom = self.area
        x, tops = self.places[number], self.heights[number]
        rows = [(*layer, high - low) for layer, high, low in zip(self.colors.layers(), tops, [0, *tops])]
        wide, line = 220 * u, 19 * u
        box = x - wide - 10 * u if x > (left + right) / 2 else x + 10 * u
        self.create_line(x, top, x, bottom, fill=INK, tags="hover")
        self.create_rectangle(box, top, box + wide, top + (len(rows) + 1) * line + 10 * u,
                              fill=PAGE, outline=AXIS, tags="hover")  # fmt: skip
        y = top + 5 * u
        when = ago(self.points[-1][0] - self.points[number][0])
        self.text(box + 8 * u, y, f"{gb(tops[-1])} used, {when}", fill=INK, tags="hover")
        for name, color, value in reversed(rows):  # the top layer first
            y += line
            self.create_rectangle(box + 8 * u, y + 4 * u, box + 18 * u, y + 14 * u,
                                  fill=color, width=0, tags="hover")  # fmt: skip
            self.text(box + 24 * u, y, name, tags="hover")
            self.text(box + wide - 8 * u, y, gb(value), "ne", INK, "hover")


class Apps(Card):
    """One bar for each app, biggest first. Background apps have a box: close it or not.

    Only the rows that changed are drawn again. The order stays as it is while the pointer is
    over the list, so an app can't jump away from under it.
    """

    def __init__(self, parent, scale: float, colors: Colors, close: set[str], changed):
        super().__init__(parent, scale, colors)
        self.close, self.changed = close, changed
        self.apps: list[ram.App] = []
        self.first = 0
        self.pointed = False
        self.size: tuple[int, int] | None = None
        self.rows: list[tuple] = []  # what each row shows now
        self.top, self.line = 38 * scale, 27 * scale
        self.bind("<MouseWheel>", self.scroll)
        self.bind("<Button-1>", self.click)
        self.bind("<Motion>", self.move)
        self.bind("<Leave>", self.leave)

    def update_apps(self, apps: list[ram.App]) -> None:
        """Wants the biggest first."""
        if self.pointed:
            place = {app.name: number for number, app in enumerate(self.apps)}
            apps = sorted(apps, key=lambda app: place.get(app.name, len(place)))
        self.apps = apps

    def move(self, event) -> None:
        self.pointed = True
        self.configure(cursor="hand2" if self.at(event) else "")

    def leave(self, _) -> None:
        self.pointed = False

    def draw(self) -> None:
        u, size = self.unit, (self.winfo_width(), self.winfo_height())
        if size != self.size:
            self.size, self.rows = size, []
            self.delete("all")
            self.text(12 * u, 10 * u, "What takes it up")
            self.text(size[0] - 14 * u, 10 * u, "Button closes the ticked ones", "ne")
            self.more = self.text(12 * u, size[1] - 6 * u, "", "sw")
        fits = max(1, int((size[1] - self.top - 22 * u) / self.line))
        self.first = max(0, min(self.first, len(self.apps) - fits))
        most = max((app.bytes for app in self.apps), default=1) or 1
        room = max(0, size[0] - 330 * u)
        rows = []
        for app in self.apps[self.first : self.first + fits]:
            end = "in use" if app.open and app.name not in ram.SYSTEM_ROWS else ""
            if app.can_close:
                end = "ticked" if app.name in self.close else "box"
            long = round(max(2, app.bytes / most * room))
            rows.append((app.name, gb(app.bytes), long, self.colors.of(app.name), end))
        for number in range(max(len(rows), len(self.rows))):
            new = rows[number] if number < len(rows) else None
            if number >= len(self.rows) or new != self.rows[number]:
                self.delete(f"row{number}")
                if new:
                    self.draw_row(number, *new)
        self.rows = rows
        hidden = len(self.apps) - self.first - len(rows)
        self.itemconfigure(self.more, text=f"Scroll for {hidden} smaller ones" if hidden else "")

    def draw_row(self, number: int, name: str, size: str, long: int, color: str, end: str) -> None:
        u, wide, tag = self.unit, self.size[0], f"row{number}"
        y = self.top + (number + 0.5) * self.line
        self.create_rectangle(6 * u, y - self.line / 2, wide - 6 * u, y + self.line / 2,
                              fill=STRIPES[number % 2], width=0, tags=tag)  # fmt: skip
        self.text(36 * u, y, name, "w", INK, tag)
        self.create_rectangle(202 * u, y - 6.5 * u, 202 * u + long, y + 6.5 * u,
                              fill=color, width=0, tags=tag)  # fmt: skip
        self.text(wide - 64 * u, y, size, "e", INK, tag)
        if end in ("box", "ticked"):
            x, r, on = 21 * u, 7 * u, end == "ticked"
            self.create_rectangle(x - r, y - r, x + r, y + r, fill=BLUE if on else "",
                                  outline=BLUE if on else SOFT, tags=tag)  # fmt: skip
            if on:
                self.create_line(x - 4 * u, y, x - u, y + 3 * u, x + 4 * u, y - 4 * u,
                                 fill="white", width=2 * u, tags=tag)  # fmt: skip
        elif end:
            self.text(wide - 14 * u, y, end, "e", tags=tag)

    def at(self, event) -> str | None:
        """The app under the pointer, if it can be ticked."""
        number = int((event.y - self.top) // self.line)
        if 0 <= number < len(self.rows) and self.rows[number][-1] in ("box", "ticked"):
            return self.rows[number][0]
        return None

    def click(self, event) -> None:
        if name := self.at(event):
            self.close ^= {name}
            self.changed()
            self.draw()

    def scroll(self, event) -> None:
        self.first += -1 if event.delta > 0 else 1
        self.draw()


class Tracker:
    def __init__(self):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled screens
        ram.be_gentle()
        self.root = tk.Tk()
        self.root.title(TITLE)
        self.root.configure(bg=PAGE)
        self.root.report_callback_exception = self.problem
        u = self.scale = self.root.winfo_fpixels("1i") / 96
        self.root.minsize(int(820 * u), int(440 * u))
        wide = min(int(1120 * u), self.root.winfo_screenwidth() - 40)
        high = min(int(680 * u), self.root.winfo_screenheight() - 100)
        self.root.geometry(f"{wide}x{high}")
        try:
            with open(SAVED, encoding="utf-8") as file:
                self.close = set(json.load(file)["close"])
        except (OSError, ValueError, KeyError, TypeError):
            self.close = set(ram.CLOSE_AT_FIRST)
        self.meter, self.colors = ram.Meter(), Colors()
        self.total = ram.ram()[0]
        self.result: dict | Exception | None = None  # from the thread that frees
        self.freeing = False
        self.freed: tuple[float, dict] | None = None
        self.measured = 0.0
        self.timer: str | None = None
        self.build(int(6 * u))
        self.root.bind("<FocusIn>", self.back)
        self.root.bind("<Map>", self.back)
        self.tick()

    def build(self, gap: int) -> None:
        body = tk.Frame(self.root, bg=PAGE, padx=gap, pady=gap)
        body.pack(fill="both", expand=True)
        top = tk.Frame(body, bg=CARD, padx=2 * gap, pady=2 * gap)
        top.pack(fill="x", padx=gap, pady=gap)
        self.button = tk.Button(
            top, text="Free RAM", command=self.free, bg=BLUE, fg="white", activebackground="#1b64be",
            activeforeground="white", disabledforeground=SOFT, relief="flat", font=STRONG,
            padx=int(22 * self.scale), pady=int(8 * self.scale), cursor="hand2",
        )  # fmt: skip
        self.button.pack(side="right", padx=(2 * gap, 0))
        line = tk.Frame(top, bg=CARD)
        line.pack(fill="x")
        self.light = tk.Label(line, text="●", bg=CARD, font=BIG)
        self.light.pack(side="left")
        self.now = tk.Label(line, bg=CARD, fg=INK, font=BIG)
        self.now.pack(side="left", padx=gap)
        left = {"bg": CARD, "anchor": "w", "justify": "left"}
        self.message = tk.Label(top, fg=INK, font=NORMAL, **left)
        self.message.pack(fill="x")
        self.plan = tk.Label(top, fg=SOFT, font=SMALL, **left)
        self.plan.pack(fill="x")
        top.bind("<Configure>", self.wrap)

        area = tk.Frame(body, bg=PAGE)
        area.pack(fill="both", expand=True)
        area.rowconfigure(0, weight=1)
        self.history = History(area, self.scale, self.colors, self.total)
        self.apps = Apps(area, self.scale, self.colors, self.close, self.changed)
        for column, (card, weight) in enumerate(((self.history, 6), (self.apps, 5))):
            card.grid(row=0, column=column, sticky="nsew", padx=gap, pady=gap)
            area.columnconfigure(column, weight=weight, uniform="side")

    def wrap(self, event) -> None:
        width = max(300, event.width - self.button.winfo_reqwidth() - int(60 * self.scale))
        self.message.config(wraplength=width)
        self.plan.config(wraplength=width)

    def problem(self, _kind, error, _trace) -> None:
        self.message.config(text=f"Something went wrong: {error}")

    def changed(self) -> None:
        with open(SAVED, "w", encoding="utf-8") as file:
            json.dump({"close": sorted(self.close)}, file, indent=2)
        self.show_plan()

    # --- keeping it up to date ---

    def tick(self) -> None:
        """Measures often while you look at it, and seldom while you don't."""
        if self.timer:
            self.root.after_cancel(self.timer)
        minimised = self.root.state() == "iconic"
        looking = self.freeing or self.root.focus_displayof() or self.history.pointer is not None
        wait = MINIMISED if minimised else IN_USE if looking else BEHIND
        self.timer = self.root.after(wait * 1000, self.tick)  # first, so an error can't stop it
        self.measured = time.time()
        if self.freeing and self.result is not None:
            self.finish()
        apps = sorted(self.meter.measure().values(), key=lambda app: -app.bytes)
        self.used = sum(app.bytes for app in apps)
        self.colors.update(apps)
        self.history.add(apps)
        self.apps.update_apps(apps)
        if not minimised:
            self.show()

    def back(self, _) -> None:
        """The window is looked at again: show the newest at once."""
        if time.time() - self.measured > 1:
            self.tick()

    def show(self) -> None:
        part = 100 * self.used / self.total
        level, color = ("High", BAD) if part >= 85 else ("Getting full", WARN) if part >= 70 else ("Fine", GOOD)
        self.light.config(fg=color)
        self.now.config(text=f"{self.used / ram.GB:.1f} of {gb(self.total)} used, {part:.0f}%   {level}")
        self.show_result()
        self.show_plan()
        self.history.draw()
        self.apps.draw()

    def show_plan(self) -> None:
        going = [a.name for a in self.apps.apps if a.can_close and a.name in self.close]
        text = f"The button closes {', '.join(going)} and" if going else "The button"
        self.plan.config(text=f"{text} trims idle apps, which keep running. Nothing with a window open is closed.")

    # --- the button ---

    def free(self) -> None:
        from threading import Thread

        self.freeing, self.result = True, None
        self.button.config(state="disabled", text="Freeing…", bg=GRID)
        self.message.config(text="Freeing RAM. This takes a few seconds.")
        Thread(target=self.work, args=(set(self.close),), daemon=True).start()

    def work(self, close: set[str]) -> None:
        try:
            self.result = ram.free(close)
        except Exception as error:  # shown in the window
            self.result = error

    def finish(self) -> None:
        self.freeing = False
        self.button.config(state="normal", text="Free RAM", bg=BLUE)
        if isinstance(self.result, Exception):
            self.freed = None
            self.message.config(text=f"That didn't work: {self.result}")
        else:
            self.freed = time.time(), self.result
            self.history.marks.append(time.time())

    def show_result(self) -> None:
        """What it gave, and what is left of that now: apps take some RAM back when used again."""
        if self.freeing or not self.freed:
            return
        moment, result = self.freed
        left, age = result["before"] - self.used, time.time() - moment
        if age < 30 or "gain" not in result:  # Windows needs a while to take it all back
            result["gain"] = left
        worth = result["gain"] > 50 * ram.MB
        text = f"Freed {gb(result['gain'])}." if worth else "There was nothing much to free."
        if result["closed"]:
            text += f" Closed {', '.join(result['closed'])}."
        if result["busy"]:
            text += f" Left {', '.join(result['busy'])} alone, because it was busy."
        if worth and age > 60:
            text += f" Now {gb(left)} lower than before." if left > 0 else " Apps have taken it back since."
        self.message.config(text=text)


if __name__ == "__main__":
    if ram.only_one(TITLE):
        Tracker().root.mainloop()
