"""Optional terminal presentation. Never print credential values."""

import os
import sys
from contextlib import contextmanager, nullcontext

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.progress import BarColumn, Progress, TaskProgressColumn, TextColumn
    from rich.table import Table
    from rich.text import Text
except ImportError:
    Console = None

console = None


def configure(plain=False):
    global console
    console = None
    if Console and not plain and sys.stdout.isatty() and os.getenv("TERM") != "dumb":
        console = Console(highlight=False, markup=False)


def panel(title, rows, danger=False):
    if not console:
        print(title)
        for label, value in rows:
            print(f"  {label}  {value}")
        return
    color = "bright_red" if danger else "cyan"
    grid = Table.grid(padding=(0, 2), expand=True)
    grid.add_column(style="bold " + color)
    grid.add_column(ratio=1)
    for label, value in rows:
        grid.add_row(Text(label), Text(value))
    console.print(
        Panel(
            grid,
            title=Text(title, style="bold"),
            title_align="left",
            border_style=color,
            padding=(1, 2),
            width=min(console.width, 72),
        )
    )


def welcome(rows, ready):
    panel("SpoolUp  /  1 of 4", rows)
    if ready:
        print("Ready to configure your Pi. Nothing is erased until you approve.")
    else:
        print("Resolve the items marked !, then check again.")
    print("Already set up? Type find to locate your Pi.  Ctrl+C to quit.\n")


def review(host, card):
    panel(
        "3 of 4  /  Review before erasing",
        [
            ("Target", str(card)),
            ("Image", "OctoPi 1.1.0   /   SHA-256 verified"),
            ("Server", f"{host}.local"),
            ("SSH", f"Key only · ~/.ssh/octopi-setup/{host}/"),
            ("macOS", "May ask for access to the selected card."),
            ("Warning", "Every partition on this card will be erased."),
        ],
        danger=True,
    )


def status(message):
    if console:
        return console.status(Text(message), spinner="line")
    print(message, flush=True)
    return nullcontext()


@contextmanager
def progress():
    if console:
        with Progress(
            TextColumn("{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=console,
        ) as bar:
            task = bar.add_task("Waiting for Imager", total=None)
            yield lambda stage, pct: bar.update(
                task, description=stage, total=100, completed=pct
            )
    else:
        yield lambda stage, pct: print(f"{stage} {pct}%", flush=True)
