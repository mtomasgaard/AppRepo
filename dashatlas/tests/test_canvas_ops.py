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


def test_round2_options_are_checked(cv):
    t = cv.add_widget(kind="plot", plot="scatter", dataset="logs", bind={"x": "PHIE", "y": "SW"}, options={"trellis": "zone"},
                      subtitle="v/v · per zone")
    assert t["opts"]["trellis"] == "zone" and t["subtitle"] == "v/v · per zone"
    with pytest.raises(OpError, match="trellis takes a category column of logs"):
        cv.add_widget(kind="plot", plot="scatter", dataset="logs", bind={"x": "PHIE", "y": "SW"}, options={"trellis": "PHIE"})
    cv.update_widget(t["id"], subtitle="")
    assert "subtitle" not in next(w for w in cv.doc["pages"][0]["widgets"] if w["id"] == t["id"])
    tb = cv.add_widget(kind="table", dataset="wells", bind={"columns": ["well", "cum_oil"]},
                       options={"bars": ["cum_oil"], "spark": {"dataset": "production", "key": "well", "x": "date", "y": "oil_rate"}})
    assert tb["opts"]["bars"] == ["cum_oil"]
    with pytest.raises(OpError, match="numeric columns"):
        cv.add_widget(kind="table", dataset="wells", options={"bars": ["platform"]})
    with pytest.raises(OpError, match="not among the table's columns"):
        cv.add_widget(kind="table", dataset="wells", bind={"columns": ["well"]}, options={"bars": ["cum_oil"]})
    with pytest.raises(OpError, match="category column of both"):
        cv.add_widget(kind="table", dataset="wells", options={"spark": {"dataset": "logs", "key": "zone", "x": "md", "y": "GR"}})


def test_round3_highlight_refs_and_symbols(cv):
    # highlight: labels of a bound category column (case-insensitive), a list is joined; unknown labels are named
    t = cv.add_widget(kind="plot", plot="line", dataset="production", bind={"x": "date", "y": "oil_rate", "series": "well"},
                      options={"highlight": ["a-03", "A-07"], "endvalues": True, "refs": {"y": "p50", "label": "Field P50"}})
    assert t["opts"]["highlight"] == "a-03, A-07" and t["opts"]["refs"] == [{"y": "p50", "label": "Field P50"}]
    with pytest.raises(OpError, match=r"highlight: \['Z-99'\] not found"):
        cv.add_widget(kind="plot", plot="line", dataset="production", bind={"x": "date", "y": "oil_rate", "series": "well"},
                      options={"highlight": "A-03, Z-99"})
    # on a line without a series column the y columns are the names
    cv.add_widget(kind="plot", plot="line", dataset="production", bind={"x": "date", "y": ["oil_rate", "water_rate"]},
                  options={"highlight": "water_rate"})
    with pytest.raises(OpError, match="bind a category column"):
        cv.add_widget(kind="plot", plot="histogram", dataset="logs", bind={"value": "PHIE"}, options={"highlight": "Shale"})
    # refs: values, dates, stats and bands; bad shapes say what they take
    ok = [{"x": 0.1, "label": "Cut-off"}, {"x": "p90"}, {"y": ["10", 20]}, {"x": "2030-01-01"}]
    assert cv.add_widget(kind="plot", plot="histogram", dataset="logs", bind={"value": "PHIE"}, options={"refs": ok})["opts"]["refs"] == ok
    for bad, msg in (([{"x": 1, "y": 2}], "one of x or y"), ([{"y": "average-ish"}], "a number, a date"), ([{"y": [1, 2, 3]}], r"\[from, to\]"),
                     ([{"y": 1, "width": 2}], "takes x or y, label, color"), ("[{bad json", "takes JSON")):
        with pytest.raises(OpError, match=msg):
            cv.add_widget(kind="plot", plot="histogram", dataset="logs", bind={"value": "PHIE"}, options={"refs": bad})
    # plots without axes take no refs; the help explains both options
    with pytest.raises(OpError, match="option 'refs' is not one of"):
        cv.add_widget(kind="plot", plot="treemap", dataset="wells", bind={"group": "platform", "size": "cum_oil"}, options={"refs": [{"y": 1}]})
    assert "highlight" in cv.describe_plot("bar")["help"]
    # a partial binding on the sample dataset gets no optional sample roles (no colour nobody asked for)
    b = cv.add_widget(kind="plot", plot="bar", dataset="wells", bind={"category": "well", "value": "cum_oil"})
    assert set(b["bind"]) == {"category", "value"}
    # well symbols: the map, section and 3D scene take a well-type column
    for pid in ("map", "section", "scene3d"):
        assert any(r["key"] == "symbol" for r in cv.describe_plot(pid)["roles"]), pid
    m = cv.add_widget(kind="plot", plot="map", dataset="wells")
    assert m["bind"].get("symbol") == "type"


def test_round2_plots_take_their_samples(cv):
    for pid in ("pareto", "bullet", "dumbbell", "ridgeline", "cashflow", "typewell", "daysdepth", "vpc", "shf", "section"):
        p = cv.describe_plot(pid)
        w = cv.add_widget(kind="plot", plot=pid, dataset=p["sample"]["dataset"])
        assert w["bind"], pid
    r = cv.find("drilling days vs depth against the offsets")
    assert r["2_template"][0]["plot"] == "daysdepth"


def test_live_text_formats(cv):
    t = cv.add_widget(kind="text", dataset="logs", text="Mean porosity {{mean(PHIE) | pct}}, {{count()|int}} samples")
    assert "pct" in t["text"]
    with pytest.raises(OpError, match="live value format 'percent' is not one of"):
        cv.add_widget(kind="text", dataset="logs", text="{{mean(PHIE) | percent}}")


def test_where_takes_the_common_spellings(cv):
    for where in ({"col": "well", "in": ["A-03"]}, [{"col": "well", "values": "A-03"}], {"well": {"in": ["A-03"]}}, {"well": "A-03"}):
        w = cv.add_widget(kind="plot", plot="bar", dataset="production", bind={"category": "well", "value": "oil_rate"},
                          where=where if isinstance(where, (list, dict)) and "col" not in where else [where])
        assert w["where"] == [{"col": "well", "kind": "set", "values": ["A-03"]}]
    with pytest.raises(OpError, match="unknown key"):
        cv.add_widget(kind="plot", plot="bar", dataset="production", bind={"category": "well", "value": "oil_rate"},
                      where=[{"col": "well", "only": ["A-03"]}])
