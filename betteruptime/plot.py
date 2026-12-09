import asyncio
import io
from heapq import nsmallest  # this is standard library
from typing import Dict, Optional, Tuple

import discord
import pandas as pd


async def plot(sr: pd.Series) -> Tuple[discord.File, Optional[float]]:
    """Plot the series using Matplotlib and return a Discord file and optional labelled threshold.

    This offloads the blocking work to a thread pool to avoid blocking the event loop.
    """
    loop = asyncio.get_event_loop()
    return await asyncio.wait_for(loop.run_in_executor(None, _plot, sr), timeout=60.0)


BACKGROUND = "black"
FOREGROUND = "white"


def _plot(sr: pd.Series) -> Tuple[discord.File, Optional[float]]:
    from matplotlib.figure import Figure

    fig = Figure(figsize=(8, 5), dpi=100, facecolor=BACKGROUND)
    ax = fig.subplots()
    ax.set_facecolor(BACKGROUND)
    for spine in ax.spines.values():
        spine.set_color(FOREGROUND)
    ax.tick_params(colors=FOREGROUND, labelsize=10)

    x = sr.index
    y = sr.values.astype(float)

    ax.plot(x, y, color="#1f77b4", linewidth=2)
    ax.fill_between(x, y, 0, color="#1f77b4", alpha=0.08)

    ax.set_ylabel("Percentage uptime", color=FOREGROUND)
    ax.set_xlabel("Date", color=FOREGROUND)
    fig.autofmt_xdate()
    ax.set_ylim(bottom=0)
    ax.set_title("Daily uptime", color=FOREGROUND)

    # annotate low values (<99.7)
    low_values: Dict[pd.Timestamp, float] = {}
    for i, value in enumerate(y):
        if value < 99.7:
            date = x[i]
            low_values[date] = float(value)

    # pick (date, value) pairs so days with identical values each get their own label
    for date, val in nsmallest(5, low_values.items(), key=lambda kv: kv[1]):
        ax.annotate(
            f"{val}%\n{date.strftime('%d %b')}",
            xy=(date, val),
            xytext=(0, 8),
            textcoords="offset points",
            ha="center",
            fontsize=9,
            color=FOREGROUND,
        )

    labelled_pc = max(low_values.values()) if low_values else None

    # Render to PNG in memory
    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, format="png", facecolor=BACKGROUND)
    buf.seek(0)
    file = discord.File(buf, filename="plot.png")
    return file, labelled_pc
