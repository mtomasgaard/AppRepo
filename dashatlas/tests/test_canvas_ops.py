"""The validated canvas operations the AI layer uses (dashatlas.ai.canvas)."""

import pytest

from dashatlas.ai.canvas import COLS, Canvas, OpError, load_catalog

from .conftest import call


@pytest.fixture()
def cv(api):
    return Canvas(None, catalog=load_catalog(), datasets=call(api, "datasets"))


def test_add_resize_and_layout(cv):
    a = cv.add_widget(kind="plot", plot="decline", dataset="production", options={"well": "A-03"})
    k = cv.add_widget(kind="kpi", dataset="production", bind={"value": "oil_rate", "x": "date"}, options={"agg": "sum"})
    assert a["bind"]["rate"] == "oil_rate"  # sample binding filled in on the sample dataset
    cv.resize_widget(a["id"], 30, 12)
    ws = cv.doc["pages"][0]["widgets"]
    wa = next(w for w in ws if w["id"] == a["id"])
    assert wa["w"] == COLS and wa["h"] == 12
    wk = next(w for w in ws if w["id"] == k["id"])
    assert wk["y"] >= wa["y"] + wa["h"]  # pushed out of the way


def test_errors_name_the_valid_choices(cv):
    with pytest.raises(OpError, match="numdate columns: .*PHIE"):
        cv.add_widget(kind="plot", plot="scatter", dataset="logs", bind={"x": "PHIX", "y": "SW"})
    with pytest.raises(OpError, match="one of"):
        cv.set_theme("neon")
    with pytest.raises(OpError, match="missing required"):
        cv.add_widget(kind="plot", plot="tornado", dataset="logs")


def test_filters_calc_and_colours(cv):
    cv.set_filter("platform", values=["A"])
    cv.add_calculated_column("logs", "hcpv", "PHIE * (1 - SW)")
    with pytest.raises(OpError, match="unknown column"):
        cv.add_calculated_column("logs", "bad", "PHIX * 2")
    cv.set_category_color("platform", "A", "orange")
    d = cv.doc
    assert d["filters"] == [{"col": "platform", "kind": "set", "values": ["A"]}]
    assert d["colors"] == {"platform": {"A": "orange"}}
    assert [c["name"] for c in d["calc"]] == ["hcpv"]
