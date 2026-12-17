"""Tests of pbip_cleaner on a small synthetic PBIR report created in tmp_path."""
import json
import locale
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cleaner import Remapper, main  # noqa: E402
from pbir import rewrite_dax  # noqa: E402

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
    assert "s" not in frm  # nothing uses the old alias any more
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


# ---------------------------------------------------------------- report-level measures, cleanup of pages / custom visuals
def definition(rep):
    return rep / "Sales.Report/definition"


def jload(path):
    return json.loads(path.read_text(encoding="utf-8"))


def add_measures(rep, *measures):
    write(definition(rep) / "reportExtensions.json", {"name": "extension", "entities": [{"name": "Sales", "measures": [
        {"name": n, "dataType": "Double", "expression": e, **x} for n, e, x in measures]}]})


def use_measure(rep, name):
    f = definition(rep) / "pages/p1/visuals/tb1/visual.json"
    d = jload(f)
    d["visual"]["query"]["queryState"]["Values"]["projections"].append(
        {"field": {"Measure": {"Expression": {"SourceRef": {"Schema": "extension", "Entity": "Sales"}}, "Property": name}},
         "queryRef": f"Sales.{name}", "nativeQueryRef": name})
    write(f, d)


def test_rewrite_dax():
    tables, fields = {"Sales": "Fact Sales", "Date": "Kalendář"}, {("Sales", "Region"): ("Geo", "Area"), ("Sales", "Rev"): ("Fact Sales", "Net")}
    def go(dax):
        return rewrite_dax(dax, tables, fields, {"Rev": "Net"})
    assert go("SUM ( Sales[Amount] )") == "SUM ( 'Fact Sales'[Amount] )"
    assert go("'Sales'[Region] & sales[region]") == "Geo[Area] & Geo[Area]"
    assert go("COUNTROWS ( Sales ) + [Rev]") == "COUNTROWS ( 'Fact Sales' ) + [Net]"
    assert go('"Sales[Region]" & [Other] // Sales[Region]') == '"Sales[Region]" & [Other] // Sales[Region]'
    assert go("DATE ( 2025, 1, 1 ) + MAX ( 'Date'[Date] )") == "DATE ( 2025, 1, 1 ) + MAX ( 'Kalendář'[Date] )"
    assert go("VAR Sales = 1\nRETURN\n[Rev] + Sales") == "VAR Sales = 1\nRETURN\n[Net] + Sales"
    assert go("MySales[Region] + Sales2[Rev]") == "MySales[Region] + Sales2[Rev]"
    assert rewrite_dax("[a]]b]", {}, {}, {"a]b": "c]"}) == "[c]]]"


def test_remap_report_measures(rep, capsys):
    add_measures(rep, ("Share", "DIVIDE ( [Revenue], SUM ( Sales[Region] ) )",
                       {"references": {"measures": [{"entity": "Sales", "name": "Revenue"}]}}),
                 ("Odd", "SUMX ( Sales, [Region] )", {}))
    use_measure(rep, "Share")
    before = (definition(rep) / "reportExtensions.json").read_bytes()
    args = ["remap", "--rename", "Sales[Region]=Geo[Area]", "--rename", "Sales[Revenue]=Prodej[Net]",
            "--rename", "Sales[Share]=Prodej[Podil]", "--rename", "Sales=Prodej"]
    run(rep, *args)
    assert (definition(rep) / "reportExtensions.json").read_bytes() == before
    capsys.readouterr()
    run(rep, *args, "--apply")
    out = capsys.readouterr().out
    assert "POZOR: mira reportu [Odd]: [Region]" in out and "se v reportu nepouziva" not in out
    entity, = jload(definition(rep) / "reportExtensions.json")["entities"]
    share, odd = entity["measures"]
    assert entity["name"] == "Prodej" and share["name"] == "Podil"
    assert share["expression"] == "DIVIDE ( [Net], SUM ( Geo[Area] ) )"
    assert share["references"]["measures"] == [{"entity": "Prodej", "name": "Net"}]
    assert odd["expression"] == "SUMX ( Prodej, [Region] )"
    ref = load(rep, "p1", "tb1")["visual"]["query"]["queryState"]["Values"]["projections"][-1]["field"]["Measure"]
    assert ref == {"Expression": {"SourceRef": {"Schema": "extension", "Entity": "Prodej"}}, "Property": "Podil"}


def test_cleanup_measures(rep):
    add_measures(rep, ("Shown", "[Helper] * 2", {}), ("Helper", "1", {}), ("Dead", "[Shown] + 1", {}))
    use_measure(rep, "Shown")
    run(rep, "cleanup", "--delete", "measures", "--apply")
    f = definition(rep) / "reportExtensions.json"
    assert [m["name"] for m in jload(f)["entities"][0]["measures"]] == ["Shown", "Helper"]
    add_measures(rep, ("Dead", "1", {}))
    run(rep, "cleanup", "--delete", "measures", "--apply")
    assert not f.exists()


def test_cleanup_pages(rep, capsys):
    d = definition(rep)
    for pid, extra in (("e1", {}), ("e2", {}), ("e3", {"objects": {"background": [{"properties": {"image": {"image": {}}}}]}}), ("e4", {})):
        write(d / "pages" / pid / "page.json", {"name": pid, "displayName": pid, **extra})
    (d / "pages" / "rogue").mkdir()
    write(d / "pages" / "pages.json", {"pageOrder": ["e1", "p1", "e2", "p2", "e3", "e4"], "activePageName": "e1"})
    write(d / "pages/p1/visuals/btn/visual.json", {"name": "btn", "visual": {"visualType": "actionButton", "visualContainerObjects": {
        "visualLink": [{"properties": {"navigationSection": lit("e2")}}]}}})
    write(d / "bookmarks" / "bm4.bookmark.json", {"name": "bm4", "explorationState": {"activeSection": "e4", "sections": {}}})
    run(rep, "cleanup")
    assert (d / "pages/e1").exists()
    run(rep, "cleanup", "--delete", "pages", "--apply")
    assert jload(d / "pages/pages.json") == {"pageOrder": ["p1", "e2", "p2", "e3", "e4"], "activePageName": "p1"}
    assert not (d / "pages/e1").exists() and not (d / "pages/rogue").exists()
    assert list((rep / "_pbip_cleaner_backup").rglob("e1/page.json"))


def test_cleanup_keeps_last_page(tmp_path):
    d = tmp_path / "X.Report/definition"
    for pid in ("a", "b"):
        write(d / "pages" / pid / "page.json", {"name": pid})
    write(d / "pages/pages.json", {"pageOrder": ["a", "b"]})
    main(["cleanup", str(tmp_path), "--delete", "all", "--apply"])
    assert jload(d / "pages/pages.json")["pageOrder"] == ["a"] and (d / "pages/a").exists()


def test_cleanup_bookmark_references(rep):
    f = definition(rep) / "bookmarks/bm1.bookmark.json"
    d = jload(f)
    d["explorationState"]["sections"]["p1"]["visualContainerGroups"] = {"gone": {"isHidden": True}}
    d["explorationState"]["sections"]["pOld"] = {"visualContainers": {}}
    d["options"] = {"targetVisualNames": ["hid2", "ghost"]}
    write(f, d)
    run(rep, "cleanup", "--delete", "bookmarks", "--apply")
    d = jload(f)
    assert d["explorationState"]["sections"] == {"p1": {"visualContainers": {"hid2": {"singleVisual": {}}}, "visualContainerGroups": {}}}
    assert d["options"]["targetVisualNames"] == ["hid2"]
    d["options"]["targetVisualNames"] = ["ghost"]  # nothing left: leave it, an empty list could mean "all visuals"
    write(f, d)
    run(rep, "cleanup", "--delete", "bookmarks", "--apply")
    assert jload(f)["options"]["targetVisualNames"] == ["ghost"]


def test_cleanup_custom_visuals(rep, capsys):
    f = definition(rep) / "report.json"
    write(f, {**jload(f), "publicCustomVisuals": ["used1", "dead1"], "organizationCustomVisuals": [{"name": "org1", "path": "x"}]})
    write(definition(rep) / "pages/p1/visuals/cv/visual.json", {"name": "cv", "visual": {"visualType": "used1",
          "query": {"queryState": {"V": {"projections": [col("Sales", "Region")]}}}}})
    run(rep, "cleanup", "--delete", "customvisuals", "--apply")
    d = jload(f)
    assert d["publicCustomVisuals"] == ["used1"] and len(d["organizationCustomVisuals"]) == 1 and "filterConfig" in d
    assert "org1" in capsys.readouterr().out


def test_remap_keeps_source_that_is_still_used():
    both = {"From": [{"Name": "s", "Entity": "Sales", "Type": 0}],
            "Where": [{"Column": {"Expression": {"SourceRef": {"Source": "s"}}, "Property": p}} for p in ("Region", "Product")]}
    data = {"filter": both}
    Remapper({"Sales": "Prodej"}, {("Sales", "Region"): ("Geo", "Area")}).apply(data)
    frm = {e["Name"]: e["Entity"] for e in both["From"]}
    used = [(frm[w["Column"]["Expression"]["SourceRef"]["Source"]], w["Column"]["Property"]) for w in both["Where"]]
    assert used == [("Geo", "Area"), ("Prodej", "Product")] and len(frm) == 2


def test_remap_visual_calculation(rep, capsys):
    calc = {"field": {"NativeVisualCalculation": {"Language": "dax", "Name": "Cumul",
                                                  "Expression": 'RUNNINGSUM([Revenue]) & "[Revenue]" & [Own label]'}},
            "queryRef": "select", "nativeQueryRef": "Cumul"}
    labelled = {**meas("Sales", "Cost"), "displayName": "Own label"}
    p = rep / "Sales.Report/definition/pages/p1/visuals/hid1/visual.json"
    data = json.loads(p.read_text())
    data["visual"]["query"]["queryState"]["Values"]["projections"] += [labelled, calc]
    write(p, data)
    run(rep, "remap", "--rename", "Sales[Revenue]=Sales[Obrat]", "--rename", "Sales[Cost]=Sales[Naklad]", "--apply")
    expr = load(rep, "p1", "hid1")["visual"]["query"]["queryState"]["Values"]["projections"][-1]["field"]
    assert expr["NativeVisualCalculation"]["Expression"] == 'RUNNINGSUM([Obrat]) & "[Revenue]" & [Own label]'
    assert "Vizualni vypocet [Cumul]" in capsys.readouterr().out


def test_renamed_page_folders(rep, capsys):
    """Page and visual folders may be renamed, the ID is "name" inside the file."""
    pages = rep / "Sales.Report/definition/pages"
    run(rep, "cleanup")
    before = capsys.readouterr().out
    (pages / "p1").rename(pages / "z overview")
    (pages / "p2").rename(pages / "a detail")
    run(rep, "cleanup")
    assert capsys.readouterr().out == before
    run(rep, "list")
    out = capsys.readouterr().out
    assert out.index("Overview") < out.index("Detail") and "a detail" not in out


def test_cleanup_keeps_visuals_without_field_wells(rep, capsys):
    d = rep / "Sales.Report/definition"
    report = json.loads((d / "report.json").read_text())
    report["publicCustomVisuals"] = ["clockABC"]
    report["resourcePackages"] = [{"name": "fileVis1", "type": "CustomVisual", "items": []}]
    write(d / "report.json", report)
    types = ["qnaVisual", "aiNarratives", "rdlVisual", "clockABC", "fileVis1"]
    for t in types:
        write(d / f"pages/p2/visuals/{t}/visual.json", {"name": t, "visual": {"visualType": t}})
    run(rep, "cleanup", "--delete", "empty", "--apply")
    assert all((d / f"pages/p2/visuals/{t}").exists() for t in types)
    assert not (d / "pages/p2/visuals/empty1").exists()
    out = capsys.readouterr().out
    assert out.count("custom visual je nemusi potrebovat") == 2


def test_cleanup_collapses_kept_hidden(rep, capsys):
    run(rep, "cleanup")
    out = capsys.readouterr().out
    assert "1x skryty, pouziva ho bookmark" in out and "hid2" not in out
    run(rep, "cleanup", "--show-kept")
    assert "hid2" in capsys.readouterr().out


def test_texts_multiline_and_ansi(rep, tmp_path, capsys):
    p = rep / "Sales.Report/definition/pages/p1/visuals/tb1/visual.json"
    data = json.loads(p.read_text())
    data["visual"]["visualContainerObjects"]["general"] = [{"properties": {"altText": lit("Line 1\nLine 2 ")}}]
    write(p, data)
    f = tmp_path / "t.csv"
    run(rep, "texts-export", str(f))
    run(rep, "texts-import", str(f))
    assert "Neni co menit" in capsys.readouterr().out
    f.write_bytes(f.read_text(encoding="utf-8-sig").replace("Line 2", "Žluť").encode("cp1250"))
    run(rep, "texts-import", str(f), "--apply")
    assert "neni v UTF-8" in capsys.readouterr().out
    if locale.getpreferredencoding(False).lower() in ("utf-8", "cp1250"):
        value = load(rep, "p1", "tb1")["visual"]["visualContainerObjects"]["general"][0]["properties"]["altText"]
        assert value == lit("Line 1\nŽluť")


def test_snap_warns_about_new_overlaps(rep, capsys):
    v = rep / "Sales.Report/definition/pages/p2/visuals"
    for name, x in (("a1", 0), ("a2", 102)):
        write(v / name / "visual.json", {"name": name, "position": {"x": x, "y": 600, "width": 101, "height": 48},
                                         "visual": {"visualType": "textbox"}})
    run(rep, "snap", "--ids", "a1", "a2")  # a1 ends at 104, a2 starts there
    assert "nove prekryva" not in capsys.readouterr().out
    run(rep, "snap", "--ids", "a1")  # a2 stays at 102
    assert "Detail: a1 x a2" in capsys.readouterr().out


def test_theme_reset_rejects_unknown_what(rep):
    with pytest.raises(SystemExit, match="color"):
        run(rep, "theme-reset", "--what", "color")
