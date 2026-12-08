"""Tests of pbip_cleaner on a small synthetic PBIR report created in tmp_path."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cleaner import main  # noqa: E402

SCH = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.0.0/schema.json"


def col(t, p):
    return {"field": {"Column": {"Expression": {"SourceRef": {"Entity": t}}, "Property": p}},
            "queryRef": f"{t}.{p}", "nativeQueryRef": p}


def meas(t, p):
    return {"field": {"Measure": {"Expression": {"SourceRef": {"Entity": t}}, "Property": p}},
            "queryRef": f"{t}.{p}", "nativeQueryRef": p}


def lit(text):
    return {"expr": {"Literal": {"Value": f"'{text}'"}}}


def color(hex_):
    return {"solid": {"color": {"expr": {"Literal": {"Value": f"'{hex_}'"}}}}}


def title(text):
    return {"title": [{"properties": {"show": {"expr": {"Literal": {"Value": "true"}}}, "text": lit(text)}}]}


def write(p: Path, data, crlf=False):
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2) + "\n"
    p.write_bytes(text.replace("\n", "\r\n" if crlf else "\n").encode())


@pytest.fixture
def rep(tmp_path):
    rep = tmp_path / "Sales.Report"
    d = rep / "definition"
    write(tmp_path / "Sales.pbip", {"artifacts": [{"report": {"path": "Sales.Report"}}]})
    write(d / "report.json", {"filterConfig": {"filters": [{"name": "f1", "field": col("Sales", "Region")["field"],
          "filter": {"Version": 2, "From": [{"Name": "s", "Entity": "Sales", "Type": 0}],
                     "Where": [{"Condition": {"In": {"Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "s"}},
                                                                                 "Property": "Region"}}]}}}]}}]}})
    write(d / "pages" / "pages.json", {"pageOrder": ["p1", "p2"]})
    for pid, name in (("p1", "Overview"), ("p2", "Detail")):
        write(d / "pages" / pid / "page.json", {"name": pid, "displayName": name,
                                                "objects": {"background": [{"properties": {"color": color("#EEEEEE")}}]}})

    def vis(page, vid, visual=None, crlf=False, **extra):
        data = {"$schema": SCH, "name": vid, "position": extra.pop("position", {"x": 10, "y": 10, "width": 100, "height": 50})}
        if visual is not None:
            data["visual"] = visual
        data.update(extra)
        write(d / "pages" / page / "visuals" / vid / "visual.json", data, crlf)

    vis("p1", "sl1", {"visualType": "slicer", "query": {"queryState": {"Values": {"projections": [col("Sales", "Region")]}}},
                      "visualContainerObjects": title("Region")}, crlf=True,
        position={"x": 13, "y": 7, "width": 203, "height": 61})
    vis("p2", "sl2", {"visualType": "listSlicer", "query": {"queryState": {"Values": {"projections": [col("Sales", "Region")]}}},
                      "syncGroup": {"groupName": "Reg", "fieldChanges": True, "filterChanges": True},
                      "visualContainerObjects": title("Region")}, position={"x": 500, "y": 300, "width": 50, "height": 50})
    vis("p2", "sl3", {"visualType": "slicer", "query": {"queryState": {"Values": {"projections": [col("Sales", "Product")]}}}})
    vis("p1", "tb1", {"visualType": "tableEx", "query": {"queryState": {"Values": {"projections": [col("Sales", "Region"), meas("Sales", "Revenue")]}},
                      "sortDefinition": {"sort": [{"field": meas("Sales", "Revenue")["field"], "direction": "Descending"}]}},
                      "objects": {"values": [{"properties": {"fontColor": color("#FF0000"), "fontSize": lit("12D")}},
                                             {"properties": {"backColor": color("#00FF00")}, "selector": {"metadata": "Sales.Revenue"}}],
                                  "columnWidth": [{"properties": {"value": lit("120D")}, "selector": {"metadata": "Sales.Region"}}]},
                      "visualContainerObjects": {**title("Sales"), "background": [{"properties": {"color": color("#FFFFFF")}}]}})
    vis("p1", "hid1", {"visualType": "card", "query": {"queryState": {"Values": {"projections": [meas("Sales", "Revenue")]}}}}, isHidden=True)
    vis("p1", "hid2", {"visualType": "card", "query": {"queryState": {"Values": {"projections": [meas("Sales", "Revenue")]}}}}, isHidden=True)
    vis("p2", "empty1", {"visualType": "clusteredColumnChart"})
    vis("p2", "txt1", {"visualType": "textbox"})
    vis("p2", "grp1", None, visualGroup={"displayName": "Empty group"})
    write(d / "bookmarks" / "bookmarks.json", {"items": [{"name": "bm1"}, {"name": "bmGroup", "children": ["bm2"]}]})
    write(d / "bookmarks" / "bm1.bookmark.json", {"name": "bm1", "displayName": "Show card", "explorationState": {
        "activeSection": "p1", "sections": {"p1": {"visualContainers": {"hid2": {"singleVisual": {}}, "ghost": {}}}}}})
    write(d / "bookmarks" / "bm2.bookmark.json", {"name": "bm2", "displayName": "Old page", "explorationState": {
        "activeSection": "pX", "sections": {}}})
    return tmp_path


def load(rep, page, vid):
    return json.loads((rep / "Sales.Report/definition/pages" / page / "visuals" / vid / "visual.json").read_text())


def run(rep, *args):
    main([args[0], str(rep / "Sales.pbip"), *args[1:]])


def test_list_and_fields(rep, capsys):
    run(rep, "list")
    out = capsys.readouterr().out
    assert "Overview" in out and "tb1" in out and "Values: Sales.Region, Sales.Revenue" in out and "sync Reg" in out
    run(rep, "fields")
    out = capsys.readouterr().out
    assert "Sales[Region]" in out and "Sales[Revenue]" in out and "Measure" in out


def test_dry_run_changes_nothing(rep, capsys):
    before = {p: p.read_bytes() for p in rep.rglob("*.json")}
    run(rep, "remap", "--rename", "Sales[Region]=Geo[Area]")
    run(rep, "theme-reset")
    run(rep, "cleanup", "--delete", "hidden,empty,groups,bookmarks")
    assert {p: p.read_bytes() for p in rep.rglob("*.json")} == before
    assert "Dry run" in capsys.readouterr().out


def test_remap_field_move_and_table_rename(rep, capsys):
    run(rep, "remap", "--rename", "Sales[Region]=Geo[Area]", "--rename", "Sales=Prodej", "--apply")
    tb = load(rep, "p1", "tb1")["visual"]
    region, revenue = tb["query"]["queryState"]["Values"]["projections"]
    assert region["field"]["Column"] == {"Expression": {"SourceRef": {"Entity": "Geo"}}, "Property": "Area"}
    assert region["queryRef"] == "Geo.Area" and region["nativeQueryRef"] == "Area"
    assert revenue["field"]["Measure"]["Expression"]["SourceRef"]["Entity"] == "Prodej" and revenue["queryRef"] == "Prodej.Revenue"
    assert tb["query"]["sortDefinition"]["sort"][0]["field"]["Measure"]["Expression"]["SourceRef"]["Entity"] == "Prodej"
    assert tb["objects"]["columnWidth"][0]["selector"]["metadata"] == "Geo.Area"
    assert tb["objects"]["values"][1]["selector"]["metadata"] == "Prodej.Revenue"
    # report filter with alias: field moved to a new alias, alias table renamed
    f = json.loads((rep / "Sales.Report/definition/report.json").read_text())["filterConfig"]["filters"][0]
    assert f["field"]["Column"]["Expression"]["SourceRef"]["Entity"] == "Geo"
    frm = {e["Name"]: e["Entity"] for e in f["filter"]["From"]}
    cond = f["filter"]["Where"][0]["Condition"]["In"]["Expressions"][0]["Column"]
    assert frm[cond["Expression"]["SourceRef"]["Source"]] == "Geo" and cond["Property"] == "Area"
    assert frm["s"] == "Prodej"
    assert b"\r\n" in (rep / "Sales.Report/definition/pages/p1/visuals/sl1/visual.json").read_bytes()


def test_remap_csv_and_unused_warning(rep, capsys):
    (rep / "map.csv").write_text("from;to\nSales[Revenue];Sales[Net Revenue]\nSales[Nope];Sales[X]\n", encoding="utf-8-sig")
    run(rep, "remap", "--map", str(rep / "map.csv"), "--apply")
    out = capsys.readouterr().out
    assert "POZOR: Sales[Nope]" in out
    rev = load(rep, "p1", "tb1")["visual"]["query"]["queryState"]["Values"]["projections"][1]
    assert rev["field"]["Measure"]["Property"] == "Net Revenue" and rev["nativeQueryRef"] == "Net Revenue"
    assert load(rep, "p1", "hid1")["visual"]["query"]["queryState"]["Values"]["projections"][0]["queryRef"] == "Sales.Net Revenue"


def test_layout_and_snap(rep, capsys):
    before = load(rep, "p2", "sl2")["position"]
    run(rep, "layout", "--from", "Overview", "--by", "title", "--apply")
    assert load(rep, "p2", "sl2")["position"] == before  # slicer vs listSlicer: different type, no match
    run(rep, "layout", "--from", "Overview", "--by", "type", "--apply")
    assert load(rep, "p2", "sl3")["position"] == {"x": 13, "y": 7, "width": 203, "height": 61}
    run(rep, "snap", "--grid", "8", "--pages", "Overview", "--apply")
    assert load(rep, "p1", "sl1")["position"] == {"x": 16, "y": 8, "width": 200, "height": 64}


def test_layout_by_id_and_final_newline(rep):
    page2 = rep / "Sales.Report/definition/pages/p2/visuals/sl1/visual.json"
    write(page2, {"$schema": SCH, "name": "sl1", "position": {"x": 1, "y": 1, "width": 1, "height": 1},
                  "visual": {"visualType": "slicer"}})
    page2.write_bytes(page2.read_bytes().rstrip(b"\n"))  # Power BI Desktop writes no final newline
    run(rep, "layout", "--from", "p1", "--apply")
    assert json.loads(page2.read_text())["position"] == {"x": 13, "y": 7, "width": 203, "height": 61}
    assert not page2.read_bytes().endswith(b"\n")


def test_hidden_slicer_kept_and_buttons_skipped(rep, capsys):
    p = rep / "Sales.Report/definition/pages/p2/visuals"
    write(p / "hs/visual.json", {"$schema": SCH, "name": "hs", "isHidden": True, "visual": {"visualType": "slicer"}})
    write(p / "btn/visual.json", {"$schema": SCH, "name": "btn", "visual": {"visualType": "actionButton",
          "objects": {"fill": [{"properties": {"fillColor": color("#123456")}}]}}})
    run(rep, "cleanup", "--delete", "hidden", "--apply")
    assert (p / "hs").exists()
    run(rep, "theme-reset", "--apply")
    assert "objects" in load(rep, "p2", "btn")["visual"]
    run(rep, "theme-reset", "--types", "actionButton", "--apply")
    assert "objects" not in load(rep, "p2", "btn")["visual"]


def test_theme_reset(rep):
    run(rep, "theme-reset", "--apply")
    tb = load(rep, "p1", "tb1")["visual"]
    assert "values" in tb["objects"] and len(tb["objects"]["values"]) == 1  # field-bound color kept
    assert tb["objects"]["values"][0]["selector"]["metadata"] == "Sales.Revenue"
    assert "background" not in tb["visualContainerObjects"] and "title" in tb["visualContainerObjects"]
    page = json.loads((rep / "Sales.Report/definition/pages/p1/page.json").read_text())
    assert "objects" in page  # pages untouched without --page-format
    run(rep, "theme-reset", "--field-bound", "--page-format", "--apply")
    assert "values" not in load(rep, "p1", "tb1")["visual"]["objects"]
    assert "objects" not in json.loads((rep / "Sales.Report/definition/pages/p1/page.json").read_text())


def test_texts_roundtrip(rep, capsys):
    f = rep / "texts.csv"
    run(rep, "texts-export", str(f))
    text = f.read_text(encoding="utf-8-sig")
    assert text.startswith("page_id;page;visual_id") and "tb1" in text
    lines = [line.split(";") for line in text.splitlines()]
    for row in lines[1:]:
        if row[2] == "tb1":
            row[5], row[7] = "Sales by 'region'", "Table of sales"
        if row[2] == "sl1":
            row[5] = ""
    f.write_text("\n".join(";".join(r) for r in lines), encoding="utf-8-sig")
    run(rep, "texts-import", str(f), "--apply")
    tb = load(rep, "p1", "tb1")["visual"]["visualContainerObjects"]
    assert tb["title"][0]["properties"]["text"] == lit("Sales by ''region''")
    assert tb["general"][0]["properties"]["altText"] == lit("Table of sales")
    assert "text" not in load(rep, "p1", "sl1")["visual"]["visualContainerObjects"]["title"][0]["properties"]
    assert load(rep, "p2", "sl2")["visual"]["visualContainerObjects"] == title("Region")  # unchanged row untouched


def test_sync_slicers(rep, capsys):
    run(rep, "sync-slicers", "--apply")
    assert load(rep, "p1", "sl1")["visual"]["syncGroup"] == {"groupName": "Reg", "fieldChanges": True, "filterChanges": True}
    assert "syncGroup" not in load(rep, "p2", "sl3")["visual"]  # only one slicer on Product


def test_cleanup(rep, capsys):
    run(rep, "cleanup")
    out = capsys.readouterr().out
    assert "hid1" in out and "pouziva ho bookmark" in out and "empty1" in out and "grp1" in out
    assert "ghost" in out and "Old page" in out and "txt1" not in out
    run(rep, "cleanup", "--delete", "hidden,empty,groups,bookmarks", "--apply")
    vis = rep / "Sales.Report/definition/pages"
    assert not (vis / "p1/visuals/hid1").exists() and (vis / "p1/visuals/hid2").exists()
    assert not (vis / "p2/visuals/empty1").exists() and not (vis / "p2/visuals/grp1").exists()
    assert (vis / "p2/visuals/txt1").exists()
    bm = rep / "Sales.Report/definition/bookmarks"
    assert not (bm / "bm2.bookmark.json").exists()
    assert json.loads((bm / "bookmarks.json").read_text())["items"] == [{"name": "bm1"}, {"name": "bmGroup", "children": []}]
    backups = list((rep / "_pbip_cleaner_backup").rglob("visual.json"))
    assert len(backups) == 3


def test_replace_visuals_table_to_matrix(rep):
    tpl = rep / "Sales.Report/definition/pages/p2/visuals/mx/visual.json"
    write(tpl, {"$schema": SCH, "name": "mx", "position": {}, "visual": {"visualType": "pivotTable",
          "query": {"queryState": {"Rows": {"projections": [col("X", "x")]}, "Values": {"projections": [meas("X", "m")]}}},
          "objects": {"grid": [{"properties": {"gridHorizontal": lit("true")}}]}}})
    src = (ROOT / "replace_visuals.py").read_text(encoding="utf-8")
    config = (f'PROJECT = Path(r"{rep}")\nREPORT = PROJECT / "Sales.Report"\nTEMPLATE = Path(r"{tpl}")\n'
              'SOURCE_TYPES = ["tableEx"]\nFIELDS = "target"\nREFERENCE = None\n'
              'ROLE_MAP = {"Values": {"Column": "Rows", "*": "Values"}}\nKEEP_FIELD_FORMAT = True\n'
              'KEEP_FROM_TARGET = [("visualContainerObjects", "title", "text")]\nTARGET_IDS = ["tb1"]\nAPPLY = True\n')
    src = re.sub(r"# =+ KONFIGURACE =+\n.*?\n# =+\n", lambda m: config, src, flags=re.S)
    script = rep / "rv.py"
    script.write_text(src, encoding="utf-8")
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    v = load(rep, "p1", "tb1")["visual"]
    assert v["visualType"] == "pivotTable"
    assert [p["queryRef"] for p in v["query"]["queryState"]["Rows"]["projections"]] == ["Sales.Region"]
    assert [p["queryRef"] for p in v["query"]["queryState"]["Values"]["projections"]] == ["Sales.Revenue"]
    assert v["objects"]["columnWidth"][0]["selector"]["metadata"] == "Sales.Region"
    assert v["visualContainerObjects"]["title"][0]["properties"]["text"] == lit("Sales")
