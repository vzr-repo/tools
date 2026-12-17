"""Testy optimalizačních kontrol (P…, D14–D16, M25–M27, R15) na malých syntetických projektech PBIP."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit  # noqa: E402
import dax as daxlib  # noqa: E402
from audit import kontrola_nacteni, nacti_nastaveni  # noqa: E402
from kontroly import spust  # noqa: E402
from pbip import Projekt, nacti_bim, nacti_tmdl_dotazy  # noqa: E402

TABULKY = {"Fact": "m", "Dim_Org": "m", "Dim_Type": "m", "Dim_Person": "m", "Calc": "calculated"}
DRAHA = " + ".join(f"CALCULATE ( SUM ( Fact[V] ), Fact[K] = {i} )" for i in range(7))
ZTRACENY_FILTR = """VAR _D = MAX ( Fact[Date] )
RETURN
    SUMX ( VALUES ( Dim_Org[Org] ),
        VAR _N = CALCULATETABLE ( DISTINCT ( Fact[P] ), REMOVEFILTERS ( Dim_Org ), Fact[Date] = _D )
        RETURN SUMX ( _N, IF ( [Heavy] = 1, 1 ) ) )"""


def zapis(p: Path, obsah):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obsah if isinstance(obsah, str) else json.dumps(obsah, ensure_ascii=False), encoding="utf-8")


def mira_ref(nazev, tab="Fact"):
    return {"field": {"Measure": {"Expression": {"SourceRef": {"Entity": tab}}, "Property": nazev}}}


def sloupec(tab, nazev):
    return {"field": {"Column": {"Expression": {"SourceRef": {"Entity": tab}}, "Property": nazev}}}


def vizual(typ="barChart", pole=(), **visual):
    return {"position": {"x": 0, "y": 0, "width": 10, "height": 10},
            "visual": {"visualType": typ, "query": {"queryState": {"Values": {"projections": list(pole)}}}, **visual}}


def projekt(koren, miry, m=None, rezim="import", vizualy=(), vyrazy=""):
    rep, mod = koren / "X.Report", koren / "X.SemanticModel" / "definition"
    zapis(rep / "definition.pbir", {"datasetReference": {"byPath": {"path": "../X.SemanticModel"}, "byConnection": None}})
    zapis(rep / "definition/pages/pages.json", {"pageOrder": ["s"]})
    zapis(rep / "definition/pages/s/page.json", {"displayName": "Strana", "width": 1280, "height": 720})
    for i, v in enumerate(vizualy):
        zapis(rep / f"definition/pages/s/visuals/v{i}/visual.json", v)
    for n, druh in TABULKY.items():
        s = f"table {n}\n\n"
        if n == "Fact":
            for k, x in miry.items():
                s += f"\tmeasure '{k}' =\n" + "\n".join("\t\t\t" + r for r in x.strip().splitlines()) + "\n\t\tformatString: 0\n\n"
        s += f"\tcolumn Org\n\t\tdataType: string\n\n\tpartition {n} = {druh}\n\t\tmode: {rezim}\n\t\tsource =\n"
        s += "\n".join("\t\t\t\t" + r for r in (m or {}).get(n, "let Source = 1 in Source").splitlines()) + "\n"
        zapis(mod / "tables" / f"{n}.tmdl", s)
    zapis(mod / "relationships.tmdl", "relationship a\n\tfromColumn: Fact.Org\n\ttoColumn: Dim_Org.Org\n")
    if vyrazy:
        zapis(mod / "expressions.tmdl", vyrazy)
    return Projekt(rep)


NOVE = {"D14", "D15", "D16", "M25", "M26", "M27", "R15", *(f"P{i:02}" for i in range(1, 15))}


def kody(koren, miry, **k):
    return {n.kod for n in spust(projekt(koren, miry, **k))} & (NOVE | {"D01"})


@pytest.mark.parametrize("miry, ceka", [
    ({"Base": "COUNTROWS ( Fact )", "A": "VAR _B = [Base]\nRETURN\n SUMX ( VALUES ( Dim_Type[T] ), _B )"}, {"D14"}),
    ({"Heavy": DRAHA, "A": ZTRACENY_FILTR}, {"P01", "P02", "P03"}),
    ({"Heavy": DRAHA, "A": ZTRACENY_FILTR.replace("REMOVEFILTERS ( Dim_Org )", "REMOVEFILTERS ()")}, {"P01", "P02", "P03"}),
    ({"Heavy": DRAHA, "A": ZTRACENY_FILTR.replace("Fact[Date] = _D", "Dim_Org[Org] = EARLIER ( Dim_Org[Org] )")}, {"P02", "P03"}),
    ({"Heavy": DRAHA, "A": "VAR _E = [Heavy]\nRETURN IF ( ISINSCOPE ( Dim_Person[N] ), 1, _E )"}, {"P04"}),
    ({"Heavy": DRAHA, "A": "VAR _E = [Heavy]\nRETURN SWITCH ( TRUE (), 1 = 2, _E, 1 = 3, 5 )"}, {"P04"}),
    ({"Heavy": DRAHA, "A": "VAR _E = [Heavy]\nRETURN IF ( _E > 0, 1, _E )"}, set()),                      # podmínka ji potřebuje vždy
    ({"Heavy": DRAHA, "A": "VAR _E = [Heavy]\nVAR _S = IF ( ISINSCOPE ( Fact[Org] ), _E, _E * 2 )\nRETURN IF ( ISINSCOPE ( Dim_Person[N] ), 1, _S )"}, {"P04"}),   # přes další proměnnou
    ({"Heavy": DRAHA, "A": "VAR _E = [Heavy]\nVAR _S = _E * 2\nRETURN _S + 1"}, set()),
    ({"A": " + ".join(f"CALCULATE ( {a} ( Fact[V] ), Fact[K] = 1 )" for a in ("SUM", "MIN", "MAX"))}, {"P05"}),
    ({"A": " + ".join(f"CALCULATE ( {a} ( Fact[V] ), REMOVEFILTERS ( Dim_Org ) )" for a in ("SUM", "MIN", "MAX"))}, set()),
    ({k: f"VAR _x = SUM ( Fact[V] ) + MIN ( Fact[V] ) * MAX ( Fact[V] )\nRETURN _x * {i}" for i, k in enumerate("ABC", 2)}, {"P06"}),
    ({"A": "SUM ( Fact[V] ) + 0"}, {"P07"}),
    ({"A": "VAR x = SUM ( Fact[V] )\nRETURN COALESCE ( x, 0 )"}, {"P07"}),
    ({"A": "SUM ( Fact[V] ) + 0.5"}, set()),
    ({"M0": "SUM ( Fact[V] )"} | {f"M{i}": f"[M{i - 1}] * 2" for i in range(1, 8)}, {"P08"}),
    ({"B": "SUM ( Fact[V] )", "A": "VAR t = CALCULATETABLE ( VALUES ( Fact[P] ), REMOVEFILTERS ( Fact[P] ) ) RETURN RANKX ( t, [B] )"}, {"P09"}),
    ({"B": "SUM ( Fact[V] )", "A": "RANKX ( VALUES ( Fact[P] ), [B] )"}, set()),
    ({"A": 'COUNTROWS ( SUMMARIZE ( Fact, Fact[Org], "x", SUM ( Fact[V] ) ) )'}, {"D15"}),
    ({"A": "COUNTROWS ( SUMMARIZE ( Fact, Fact[Org] ) )"}, set()),
    ({"A": 'CALCULATE ( SUM ( Fact[V] ), Fact[S] IN { "a", "b" } )', "B": 'CALCULATE ( MIN ( Fact[V] ), Fact[S] IN { "b", "a" } )'}, {"D16"}),
    ({"B": "SUM ( Fact[V] )", "A": "CALCULATE ( SUM ( Fact[V] ), FILTER ( Fact, [B] > 1 ) )"}, {"D01"}),      # bez mechanického přepisu
    ({"A": "CALCULATE ( SUM ( Fact[V] ), FILTER ( Dim_Org, [A2] > 1 ) )", "A2": "SUM ( Fact[V] )"}, set()),   # malá dimenze
    # vzor z doporučení, obyčejný iterátor, proměnná uvnitř iterátoru, text v komentáři a řetězci
    ({"Base": "COUNTROWS ( Fact )", "B": "SUMX ( VALUES ( Dim_Type[T] ), [Base] )", "C": "SUMX ( Fact, VAR _x = Fact[Q] * Fact[R] RETURN _x )",
      "D": '// SUMX ( VALUES ( Dim_Type[T] ), _B )\n"FILTER ( Fact, 1 )"',
      "A": "VAR _O = VALUES ( Dim_Org[Org] )\nVAR _P = CALCULATETABLE ( ADDCOLUMNS ( DISTINCT ( Fact[P] ), \"@C\", "
           "CALCULATE ( SELECTEDVALUE ( Fact[Org] ), Fact[Date] = 1 ), \"@L\", CALCULATE ( SELECTEDVALUE ( Fact[Org] ), Fact[Date] = 2 ) ), "
           "REMOVEFILTERS ( Dim_Org ) )\nRETURN COUNTROWS ( FILTER ( _P, [@C] <> [@L] && [@C] IN _O ) )"}, set()),
])
def test_dax(tmp_path, miry, ceka):
    assert kody(tmp_path, miry) == ceka


def test_d14_uroven_podle_funkce(tmp_path):
    n = {x.objekt: x for x in spust(projekt(tmp_path, {
        "S": "VAR b = SUM ( Fact[V] ) RETURN SUMX ( VALUES ( Dim_Type[T] ), b )",
        "M": "VAR b = SUM ( Fact[V] ) RETURN MAXX ( VALUES ( Dim_Type[T] ), b )"})) if x.kod == "D14"}
    assert n["Fact[S]"].uroven == "chyba" and "× počet řádků" in n["Fact[S]"].popis
    assert n["Fact[M]"].uroven == "varovani" and "iterace nic nedělá" in n["Fact[M]"].popis


def test_d15_prepis():
    dax = 'SUMMARIZE ( Fact, Fact[Org], "x", SUM ( Fact[V] ), "y", [Base] )'
    n = next(x for x in daxlib.navrhy(dax, {"miry": {"Base"}}) if x.kod == "D15")
    assert not n.presny and n.dax == 'ADDCOLUMNS ( SUMMARIZE ( Fact, Fact[Org] ), "x", CALCULATE ( SUM ( Fact[V] ) ), "y", [Base] )'
    assert next(x for x in daxlib.navrhy('SUMMARIZE ( Fact, ROLLUP ( Fact[Org] ), "x", 1 )', {}) if x.kod == "D15").dax == ""


def test_directquery_zvysi_prioritu(tmp_path):
    miry = {"Heavy": DRAHA, "A": "SUMX ( VALUES ( Dim_Type[T] ), [Heavy] )"}

    def p02(rezim):
        p = projekt(tmp_path / rezim, miry, rezim=rezim)
        return next(x for x in spust(p) if x.kod == "P02"), p
    (a, pa), (b, pb) = p02("import"), p02("directQuery")
    assert a.priorita == 1 and b.priorita == 0 and "DirectQuery" in b.popis
    import vykon
    assert vykon.rezimy(pa) == "import 4" and vykon.rezimy(pb) == "directQuery 4"


# ------------------------------------------------------------------ Power Query
@pytest.mark.parametrize("m, ceka", [
    ({"Dim_Org": "let Source = Fact[Org], F = Source in F", "Fact": 'let Source = 1, #"Merged Queries" = Table.NestedJoin(Source, {"Org"}, Dim_Org, {"Org"}, "Dim_Org") in #"Merged Queries"'}, {"M25"}),
    ({"Fact": 'let Source = 1, #"Merged Queries" = Table.NestedJoin(Source, {"Org"}, Dim_Org, {"Org"}, "Dim_Org") in #"Merged Queries"',
      "Dim_Org": 'let #"A b" = Csv.Document("Dim_Org.csv"), x = "Fact" in x'}, set()),
    ({"Fact": 'let Source = #"RAW-Dim_Org" in Source', "Dim_Org": "let Source = Fact in Source"}, set()),       # název uvnitř #"RAW-…"
    ({"Fact": "let f = (Dim_Org as table) => Table.RowCount(Dim_Org) in f", "Dim_Org": "let s = Fact in s"}, set()),   # parametr funkce
    ({"Dim_Org": "let Source = Calc[Org] in Source"}, {"M26"}),
    ({"Dim_Org": "let Source = Table.SelectRows(x, each [Calc] = 1) in Source"}, set()),                          # sloupec, ne tabulka
    ({"Dim_Org": 'let a = Table.Combine({x, y}), b = Table.Distinct(a, {"k"}) in b'}, {"M27"}),
    ({"Dim_Org": 'let b = Table.Distinct(Table.Sort(x, {"d"}), "k") in b'}, {"M27"}),
    ({"Dim_Org": 'let a = Table.Buffer(Table.Sort(x, {"d"})), b = Table.Distinct(a, {"k"}) in b'}, set()),
    ({"Dim_Org": 'let a = Table.Distinct(x, {"k"}), b = Table.Sort(a, {"k"}) in b'}, set()),
    ({"Dim_Org": "let a = Table.Combine({x, y}), b = Table.Distinct(a) in b"}, set()),
])
def test_power_query(tmp_path, m, ceka):
    assert kody(tmp_path, {}, m=m) == ceka


def test_sdileny_dotaz(tmp_path):
    dlouhy = "\n".join(f"\t\t    k{i} = Table.PromoteHeaders(a)," for i in range(8))
    vyrazy = (f'expression stage =\n\t\tlet\n\t\t    a = Csv.Document("x"),\n{dlouhy}\n\t\t    b = a\n\t\tin\n\t\t    b\n\tlineageTag: 1\n\n'
              f'expression fn =\n\t\tlet Fn = (n as text) as table => let\n{dlouhy}\n\t\t a = Csv.Document(n) in a in Fn\n\tlineageTag: 2\n\n'
              'expression \'P 1\' = "DEV" meta [IsParameterQuery=true, Type="Text"]\n\tlineageTag: 3\n')
    p = projekt(tmp_path, {}, m={t: 'let a = fn(#"P 1"), b = stage in b' for t in ("Fact", "Dim_Org", "Dim_Type")}, vyrazy=vyrazy)
    assert list(p.dotazy) == ["stage", "fn", "P 1"] and "lineageTag" not in p.dotazy["stage"]
    assert [n.objekt for n in spust(p) if n.kod == "P10"] == ["stage"]


def test_dotazy_tmdl_v_backtickach(tmp_path):
    zapis(tmp_path / "e.tmdl", "expression A = ```\n\t\tlet a = 1 in a\n\t\t```\n\tlineageTag: x\n")
    assert nacti_tmdl_dotazy(tmp_path / "e.tmdl") == {"A": "let a = 1 in a"}


def test_model_bim(tmp_path):
    zapis(tmp_path / "m.bim", {"model": {"defaultMode": "directQuery", "expressions": [{"name": "Q", "kind": "m", "expression": ["let", "a = 1 in a"]}],
                                         "tables": [{"name": "T", "partitions": [{"source": {"type": "m", "expression": "Q"}}]}]}})
    tabulky, *_, dotazy = nacti_bim(tmp_path / "m.bim")
    assert (tabulky[0].druh, tabulky[0].rezim, dotazy) == ("m", "directQuery", {"Q": "let\na = 1 in a"})


# ------------------------------------------------------------------ vizuály
def test_vizual_pouziva_pomalou_miru_neprimo(tmp_path):
    p = projekt(tmp_path, {"B": "SUM ( Fact[V] )", "A": "RANKX ( ALL ( Fact[Org] ), [B] )", "Obal": "[A] + 1"}, vizualy=[vizual(pole=[mira_ref("Obal")])])
    n = next(x for x in spust(p) if x.kod == "P11")
    assert "[A] (P09)" in n.popis and n.priorita == 0


@pytest.mark.parametrize("typ, uroven", [("card", "info"), ("pivotTable", "varovani"), (None, "info")])
def test_uroven_podle_pouziti(tmp_path, typ, uroven):
    """Na kartě má + 0 malý dopad; míra, kterou report nepoužívá, je jen info a v MD se nevypisuje."""
    vv = [vizual(pole=[mira_ref("Jina")])] + ([vizual(typ, [mira_ref("A")])] if typ else [])
    n = next(x for x in spust(projekt(tmp_path, {"A": "SUM ( Fact[V] ) + 0", "Jina": "SUM ( Fact[V] )"}, vizualy=vv)) if x.kod == "P07")
    assert n.uroven == uroven and n.mimo_vizual is (typ is None)


def test_slicer_bez_vztahu(tmp_path):
    """Míra ve filtru sliceru není nález; odpojená tabulka, kterou čte míra, je jen info."""
    v = vizual("slicer", [sloupec("Dim_Org", "Org")])
    v["filterConfig"] = {"filters": [mira_ref("M", "Dim_Person") | {"filter": {}}]}
    vv = [v, vizual("slicer", [sloupec("Dim_Type", "Org")]), vizual("slicer", [sloupec("Dim_Person", "Org")])]
    p = projekt(tmp_path, {"A": "SELECTEDVALUE ( Dim_Type[Org] )"}, vizualy=vv)
    p.miry[0].tabulka = "Fact"
    from pbip import Mira
    p.miry.append(Mira("Dim_Person", "M", "1"))
    assert {(n.popis.split("[")[0].split()[-1], n.uroven) for n in spust(p) if n.kod == "R14"} == {("Dim_Type", "info"), ("Dim_Person", "varovani")}


def test_kontroly_vizualu(tmp_path):
    v = vizual("pivotTable", [sloupec("Fact", "Org"), sloupec("Dim_Org", "Org"), mira_ref("Heavy")])
    v["visual"]["query"]["queryState"]["Rows"] = {"showAll": True, "projections": []}
    v["filterConfig"] = {"filters": [mira_ref("Heavy") | {"filter": {"Where": []}}, mira_ref("Heavy")]}
    assert {"P12", "P13", "P14"} <= kody(tmp_path / "a", {"Heavy": DRAHA}, vizualy=[v])
    klid = vizual("pivotTable", [sloupec("Fact", "Org"), mira_ref("Heavy")])
    klid["filterConfig"] = {"filters": [mira_ref("Heavy")]}                           # karta filtru bez podmínky
    assert not {"P12", "P13", "P14"} & kody(tmp_path / "b", {"Heavy": DRAHA}, vizualy=[klid])


def test_pocty_na_strance(tmp_path):
    def stranka(cesta, n):
        return {x.kod: x.uroven for x in spust(projekt(tmp_path / cesta, {}, vizualy=[vizual("card")] * n)) if x.kod in ("R06", "R15")}
    assert stranka("a", 15) == {} and stranka("b", 16) == {"R06": "info"} and stranka("c", 41) == {"R06": "varovani", "R15": "info"}


# ------------------------------------------------------------------ audit: prahy, výstupy, dotazy nad daty
def test_prahy(tmp_path):
    zapis(tmp_path / "k.json", {"thresholds": {"_popis": "x", "calculate": 10, "visuals": 3}})
    p = projekt(tmp_path, {"Heavy": DRAHA, "A": "SUMX ( VALUES ( Dim_Type[T] ), [Heavy] )"}, vizualy=[vizual("card")] * 4)
    assert "P02" in {n.kod for n in spust(p)}
    p.nastaveni = nacti_nastaveni(tmp_path / "k.json")
    k = {n.kod for n in spust(p)}
    assert "P02" not in k and "R06" in k
    zapis(tmp_path / "spatne.json", {"prahy": {"calculat": 10}})
    with pytest.raises(ValueError, match="calculat"):
        nacti_nastaveni(tmp_path / "spatne.json")


def test_nenactena_mira_se_prizna(tmp_path):
    p = projekt(tmp_path, {"A": "1", "B": "2"})
    assert kontrola_nacteni(p) == []
    p.miry.pop()
    assert "1 měr, ale v souborech jich je 2" in kontrola_nacteni(p)[0]


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_vystupy(tmp_path, monkeypatch, lang):
    import jazyk
    miry = {"B": "SUM ( Fact[V] )", "A": "RANKX ( ALL ( Fact[Org] ), [B] )", "Nepouzita": "[B] + 0",
            "F": 'CALCULATE ( [B], FILTER ( Fact, Fact[Org] = "x" ) )', "S": "SELECTEDVALUE ( Fact[Stav] )"}
    projekt(tmp_path, miry, vizualy=[vizual("tableEx", [sloupec("Dim_Org", "Org"), mira_ref("A"), mira_ref("F")])])
    monkeypatch.setattr(sys, "argv", ["audit.py", str(tmp_path / "X.Report"), "--vystup", str(tmp_path / "out"), "--html", "--lang", lang])
    try:
        with pytest.raises(SystemExit) as e:
            audit.main()
    finally:
        jazyk.nastav("cs")
    assert e.value.code == 0
    md, html, dotazy = ((tmp_path / "out" / f).read_text(encoding="utf-8") for f in ("audit_X.md", "audit_X.html", "runtime_checks_X.dax"))
    assert ("## Rychlost" if lang == "cs" else "## Performance") in md and "Storage mode: import 4" in md
    assert "Fact[Nepouzita]" not in md.split("### P11")[1] and "P09" in html
    assert "Nepouzita" in (tmp_path / "out" / "audit_X.csv").read_text(encoding="utf-8")
    nova = "__nova" if lang == "cs" else "__new"
    assert "EXCEPT ( DISTINCT ( 'Fact'[Org] ), DISTINCT ( 'Dim_Org'[Org] ) )" in dotazy
    assert f"MEASURE 'Fact'[{nova}]" in dotazy and "'Dim_Org'[Org],\n" in dotazy and "[@Old] <> [@New]" in dotazy
    # vyvážené závorky v každém bloku
    for blok in dotazy.split("\n\n\n"):
        m = daxlib.maska(blok)
        assert m.count("(") == m.count(")") and m.count("{") == m.count("}")


def test_filtr_pres_miru_je_jeden_nalez(tmp_path):
    def slicer():
        v = vizual("slicer", [sloupec("Dim_Org", "Org")])
        v["filterConfig"] = {"filters": [mira_ref("A") | {"filter": {"Where": []}}]}
        return v
    n1, = [n for n in spust(projekt(tmp_path / "a", {"A": "1"}, vizualy=[slicer(), slicer()])) if n.kod == "P14"]
    n2, = [n for n in spust(projekt(tmp_path / "b", {"A": "1"}, vizualy=[slicer()])) if n.kod == "P14"]
    assert "[A]" in n1.objekt and len(n1.mista) == 2 and "2 vizuálů" in n1.popis and n1.id == n2.id
