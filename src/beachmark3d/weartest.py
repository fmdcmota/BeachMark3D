"""The bench test of a bush: what was measured, beside what was predicted."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np

from .api import InputError, analyse

READING = 0.03  # mm, how well a small bore can be measured by hand, as in `experiments`
COLUMNS = ("hours", "vertical_mm", "horizontal_mm")


def read_results(path: str | Path) -> list[tuple[float, float, float]]:
    """The filled-in form: hours run and the bore both ways. Lines starting with # are notes."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise InputError(f"cannot read {path}: {getattr(error, 'strerror', 'not UTF-8')}") from None
    lines = [x for x in text.splitlines() if x.strip() and not x.lstrip().startswith("#")]
    rows = list(csv.reader(lines))
    if not rows or tuple(x.strip() for x in rows[0]) != COLUMNS:
        raise InputError(f"{path}: the first line has to be {','.join(COLUMNS)}")
    out = []
    for row in rows[1:]:
        cells = [x.strip() for x in row]
        if len(cells) == 3 and cells[0] and not cells[1] and not cells[2]:
            continue  # a time of the form that has not come yet
        try:
            values = tuple(float(x) for x in cells)
        except ValueError:
            values = ()
        if len(values) != 3 or not all(math.isfinite(v) and v >= 0 for v in values):
            raise InputError(f"{path}: give three numbers, not {','.join(cells)!r}")
        out.append(values)
    out.sort()
    if not out or out[0][0] != 0:
        raise InputError(f"{path}: fill in the line for 0 hours, measured before the first run")
    if len(out) < 2:
        raise InputError(f"{path}: there is nothing measured after running yet")
    return out


def compare(
    results: str | Path,
    design: str | Path | None = None,
    loadcase: str | Path | None = None,
    *,
    joint: str = "bush",
    samples: int = 2000,
) -> tuple[str, bool]:
    """What to print, and whether the last measurement is inside the predicted range or too
    small to say. The design and the load case are those beside the results unless given."""
    folder = Path(results).parent
    design = Path(design or folder / "main.asm.txt")
    loadcase = Path(loadcase or folder / "loadcase.toml")
    rows = read_results(results)
    ctx, ranking = analyse(design, loadcase, samples=samples)
    wanted = f"{joint}.bush_wear"
    mode = next((s.mode for s in ranking.standings if s.mode.id == wanted), None)
    if mode is None:
        raise InputError(f"the wear of {joint} could not be worked out for this design")
    # depth is in proportion to running time; sample 0 is the typical value
    per_hour = mode.figures["wear limit"][0] * 1000 / mode.cycles * 3600 / ctx.motion.period
    low, middle, high = np.percentile(per_hour[1:], [5, 50, 95])
    table = [["Hours", "Measured (mm)", "Predicted, middle (mm)", "5 to 95 % (mm)", ""]]
    said, good = "", True
    for hours, up, across in rows[1:]:
        worn = up - rows[0][1]
        if max(abs(worn), high * hours) < 2 * READING:
            word, said = "too small to read", "Run longer: the wear is still within reading error."
        elif worn > high * hours + READING:
            word, said = "above", "It wore faster than the predicted range."
        elif worn < low * hours - READING:
            word, said = "below", "It wore more slowly than the predicted range."
        else:
            word, said = "inside", "The measurement is inside the predicted range."
        good = word in ("inside", "too small to read")
        table.append(
            [f"{hours:g}", f"{worn:.3f}", f"{middle * hours:.3f}",
             f"{low * hours:.3f} to {high * hours:.3f}", word]
        )  # fmt: skip
        if abs(across - rows[0][2]) > max(2 * READING, abs(worn) / 2):
            said += (
                f" The bore also changed across by {across - rows[0][2]:+.3f} mm, where almost "
                "no wear is expected: check how it was measured, and whether it has softened."
            )
    widths = [max(len(r[i]) for r in table) for i in range(5)]
    out = ["  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip() for r in table]
    hours, up, _ = rows[-1]
    out += ["", f"At {hours:g} h: {said}"]
    worn = up - rows[0][1]
    rate = next((ctx.sampler.records[k] for k in mode.inputs if k.endswith(".wear_rate")), None)
    typical = float(per_hour[0]) * hours
    if rate and worn >= 2 * READING and typical > 0:
        k = rate.value.nominal * worn / typical * 1e9  # mm3/N/m
        out.append(
            f"Your bush wore as one with a wear rate of {k:.2g} mm3/N/m would. To use it, put "
            f'wear_rate = "{k:.2g} mm3/N/m" under [joint.{joint}] in the load case.'
        )
    out.append(
        "The range is wide because the wear rate of a printed plastic is not well known. One "
        "bush is one sample: it can show the prediction wrong, not prove it right."
    )
    return "\n".join(out), good
