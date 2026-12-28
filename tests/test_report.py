import datetime
import html
import json
import re

import numpy as np
import pytest
from fakes import context, spread, steady

from beachmark3d import report
from beachmark3d.checks.run import _tables
from beachmark3d.model import Gap, Interface, Joint, Origin, Value
from beachmark3d.results import (
    Determinacy,
    Influence,
    Mode,
    NotAssessed,
    Ranking,
    Standing,
    Suggestion,
)

HOSTILE = "<script>alert(1)</script>"


def _standing(where, part, kind, title, reserve, life_h, first, fail, fixes=()):
    mode = Mode(
        f"{where}.{kind}",
        where,
        part,
        kind,
        title,
        np.array([reserve[1]]),
        np.array([1.0]),
        "p = F / (d L), Shigley",
        figures={"pressure": (2.5e6, "MPa"), "temperature": (333.15, "degC")},
        limits=["Holds for a well aligned pin."],
        fixes=list(fixes),
    )
    life = tuple(h * 3600 for h in life_h)
    return Standing(mode, first, fail, reserve, life)


def _case(first_after=None):
    iface = Interface("elbow", "plain_pin", {"d": Value(0.006, "mm", Origin.DESIGN)})
    motion = steady("elbow", [30, 40, 5, 0.3, 0.4, 0], spin=2 * np.pi)
    motion.determinate["elbow"] = Determinacy(radial=False, spread=0.4)
    ctx = context(motion, life=100 * 3600, interfaces=(iface,))
    ctx.mech.name = "folding arm"
    ctx.mech.gaps.append(Gap("lid", "no mass", "its weight is left out"))
    wear = spread(2e-14, 5e-15, 8e-14, "mm3/N/m")
    ambient = Value(295.15, "degC", Origin.DEFAULT, "a warm room")
    ctx.mech.duty.ambient = ambient
    ctx.sampler.draw("elbow.wear_rate", wear)
    ctx.sampler.draw("elbow.friction", spread(0.3, 0.2, 0.5))
    did = "With typical values the reserve goes from 0.7 to 1.4."
    fix = Suggestion("elbow.length", "increase", 6.0, 12.0, "mm", "halves the pressure", did)
    standings = [
        _standing(
            "elbow", "bush", "wear", "bush wears past its limit", (0.4, 0.7, 1.3),
            (40, 70, np.inf), 0.62, 0.8, [fix],
        ),
        _standing(
            "arm", HOSTILE, "overload", "link yields", (3.0, 5.0, np.inf),
            (np.inf, np.inf, np.inf), 0.0, 0.0,
        ),
    ]  # fmt: skip
    ranking = Ranking(
        "The bush at elbow wears out first.",
        "leaning",
        0.2,
        standings,
        [Influence("elbow.wear_rate", wear, 0.4, "arm.overload", "elbow.wear", 0.1, 0.9)],
        [NotAssessed("hinge", "pin shear", "the pin size is not given", ("hinge.d",))],
        first_after,
    )
    return report.to_dict(ctx, ranking)


def _read(page: str) -> str:
    """What a reader sees of the page, without its tags."""
    return html.unescape(re.sub(r"<[^>]+>", "", page))


def test_json_is_strict_with_unbounded_values_flagged():
    d = _case()
    again = json.loads(json.dumps(d, allow_nan=False))
    assert again["schema"] == 1
    life = again["ranking"][1]["life"]
    assert life["median"] is None and life["never"]["median"] and life["beyond_wanted"]
    assert again["ranking"][1]["reserve"]["unlimited"]["high"]
    # 333.15 K is 60 degC, 2.5e6 Pa is 2.5 MPa, 70 h is 70 h.
    figures = again["modes"][0]["figures"]
    assert figures["temperature"] == {"value": 60.0, "unit": "degC"}
    assert figures["pressure"] == {"value": 2.5, "unit": "MPa"}
    assert again["ranking"][0]["life"]["median"] == 70
    # hypot(30, 40) = 50 N, hypot(0.3, 0.4) = 0.5 N*m, 60 rpm, pi*6 mm/s at the surface.
    joint = again["loads"]["joints"][0]
    assert (joint["radial"], joint["tilting"], joint["turning"]) == (50, 0.5, 60)
    assert abs(joint["surface_speed"] - 6 * np.pi) < 1e-4
    assert "not unique" in joint["note"]
    assert set(again["changes"][0]) == {
        "parameter", "also", "change", "from", "to", "unit", "why", "result", "reserve", "mode",
    }  # fmt: skip


def test_every_assumed_input_is_listed():
    d = _case()
    keys = {i["key"] for i in d["inputs"] if i["assumed"]}
    # ranked, sampled but not ranked, and assumed but never sampled
    assert keys == {"elbow.wear_rate", "elbow.friction", "duty.ambient"}
    html = _read(report.to_html(d))
    names = (
        "Elbow, wear rate (assumed)",
        "Elbow, friction coefficient (assumed)",
        "Room temperature (assumed)",
    )
    assert all(name in html for name in names)
    ambient = next(i for i in d["inputs"] if i["key"] == "duty.ambient")
    assert (ambient["value"], ambient["unit"]) == (22.0, "degC")


def test_every_check_is_listed_in_plain_words():
    for check in (c for checks in _tables().values() for c in checks):
        name = check.__name__
        assert check.__doc__ or "_" not in report._plain(name), name
    both = report._plain("thread_pressure; screw_backdrive")
    assert both == "nut thread crushing; load driving the screw back"


def test_the_time_of_the_first_failure_is_given_in_hours():
    assert _case()["first_after"] is None
    after = _case(first_after=(1800.0, 3600.0, 7200.0))["first_after"]
    assert (after["low"], after["median"], after["high"], after["unit"]) == (0.5, 1, 2, "h")
    assert after["never"] == {"low": False, "median": False, "high": False}


def test_order_and_same_figures_everywhere():
    d = _case()
    text, page = report.to_text(d), report.to_html(d)
    order = [
        "bush at elbow wears out first",
        "not a certification",
        "bush wears past its limit",
        "could not be assessed",
        "what to change",
        "what this rests on",
        "loads found",
        "method",
    ]
    # On the page the answer names what is missing too, so look for the section's heading.
    headed = [f">{s}" if s == "could not be assessed" else s for s in order]
    # The list of contents names the sections ahead of them.
    sections = re.sub(r'<ol class="contents">.*?</ol>', "", page)
    for out, wanted in ((text.lower(), order), (sections.lower(), headed)):
        at = [out.index(s) for s in wanted]
        assert at == sorted(at)
    html = _read(page)
    for figure in ("62%", "80%", "0.7 (0.4 to 1.3)", "70 h (40 h to never)", "from 6 to 12 mm"):
        assert figure in text and figure in html.replace("\N{NO-BREAK SPACE}", " ")
    assert d["ranking"][0]["lead_share"] == 0.62
    assert max(len(line) for line in text.splitlines()) <= 100
    assert "\x1b" not in text


def test_a_change_comes_with_what_it_did():
    d = _case()
    for out in (report.to_text(d), report.to_html(d)):
        assert "goes from 0.7 to 1.4." in " ".join(out.split())


def test_a_failure_that_seldom_comes_in_time_shows_its_worst_time():
    row = _case()["ranking"][0]["life"]
    row |= {"beyond_wanted": True, "early": True, "low": 0.05}
    assert report._life(row) == "beyond the wanted life (3 min at worst)"


def test_html_escapes_names_and_loads_nothing():
    html = report.to_html(_case())
    assert "<script" not in html and "&lt;script&gt;" in html
    assert not re.search(r"src=|href=|url\(|@import|<link", html)


def test_the_page_shows_names_and_units_as_written():
    d = _case()
    page = report.to_html(d)
    body = page[page.index("<body") :]
    ranking = _read(body[body.index("<h2>Ranking") : body.index("<h2>Could not")])
    assert "elbow.wear" not in ranking and "Elbow bush wears past its limit" in ranking
    assert "Check id" in body and "elbow.wear" in body
    text = _read(body)
    assert "mm³/(N·m)" in text and "N·m" in text and "°C" in text
    assert "mm3/N/m" not in text and "N*m" not in text and "degC" not in text
    for out in (report.to_text(d), report.to_html(d)):
        assert "N*m" not in out and "degC" not in out
    assert "Samples</th><td>none, typical values only</td>" in page
    assert "Samples</th><td>1,500</td>" in report.to_html({**d, "samples": 1500})


def test_a_median_off_the_axis_is_an_arrow():
    far = {"low": 200.0, "median": 500.0, "high": 900.0, "unlimited": {}}
    far["unlimited"] = dict.fromkeys(("low", "median", "high"), False)
    assert report._off_axis(far, 2) == 1
    assert report._off_axis(far | {"median": 0.001}, 2) == -1
    assert report._off_axis(far | {"median": 5.0}, 2) == 0
    assert "<path" in report._range_mark(far, 2)


def test_nothing_ranked_is_not_a_pass():
    ctx = context(steady("elbow", [0, 0, 0, 0, 0, 0]))
    ranking = Ranking("Nothing could be assessed.", "too close to call", 0.0, [], [], [])
    d = report.to_dict(ctx, ranking)
    assert "Nothing could be ranked." in report.to_text(d)
    assert "Nothing could be ranked." in report.to_html(d)


@pytest.mark.parametrize("kind", ["fixed", "prismatic"])
def test_a_joint_that_holds_only_a_torque_is_not_without_load(kind):
    ctx = context(steady("grip", [0, 0, 0, 0, 0, -10.0]))
    ctx.mech.joints["grip"] = Joint("grip", kind, "base", "arm")
    ranking = Ranking("Nothing.", "clear", 1.0, [], [], [])
    d = report.to_dict(ctx, ranking)
    assert d["loads"]["joints"][0]["torque"] == 10
    assert "grip: torque 10 N·m." in report.to_text(d)
    assert "Torque, N·m" in report.to_html(d)


def test_the_report_says_that_nobody_looked_for_clashes_until_the_app_has():
    d = _case()
    page = report.to_html(d)
    # The app writes what it found at each change, before the improvement.
    assert "<!--clash 0-->With typical values" in page
    said = "Nobody looked whether a change would make parts run into each other."
    assert said in " ".join(report.to_text(d).split())
    alone = report.dated(page, datetime.date(2026, 12, 28))
    assert said in alone and "<!--clash" not in alone


def test_the_report_lists_alike_changes_once_as_the_app_does():
    def change(mode, to, parameter="rod.thick"):
        return {"parameter": parameter, "change": "thicker", "from": 4.0, "to": to, "mode": mode}

    changes = [change("a", 5.0), change("b", 5.6), change("c", 9.0), change("d", 5.0, "pin.d")]
    found = report._merged(changes)
    assert [n for n, _ in found] == [1, 2, 3]  # the larger of the two alike steps leads
    assert [c["mode"] for c in found[0][1]] == ["a", "b"]
