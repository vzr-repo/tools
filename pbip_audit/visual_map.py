"""Soupis všech vizuálů reportu -> CSV: stránka, typ, titulek, pole podle rolí, pozice, skrytí.

    python visual_map.py <report.pbip | složka *.Report | složka projektu> [--vystup slozka] [--lang en]
    python audit.py <projekt> --visual-map        # totéž jako součást auditu

Výstup: visual_map_<nazev>.csv (oddělovač ;, UTF-8 s BOM – otevře se v Excelu). Názvy sloupců jsou v obou jazycích stejné,
aby na ně šlo navázat v Power Query. AuditObject je umístění vizuálu zapsané jako v audit_<nazev>.csv, MapNumber je číslo
na plánku stránek v HTML. Titulek z míry nebo výrazu se nevyhodnocuje, vypíše se jako výraz. Projekt se nemění.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import jazyk
from jazyk import L, tvar

POPIS_EN = """Inventory of all visuals of a report -> CSV: page, type, title, fields by role, position, hidden.

    python visual_map.py <report.pbip | *.Report folder | project folder> [--output folder] --lang en
    python audit.py <project> --visual-map        # the same as part of the audit

Output: visual_map_<name>.csv (; delimiter, UTF-8 with BOM – opens in Excel). Column names are the same in both languages so
Power Query can rely on them. AuditObject is the location as written in audit_<name>.csv, MapNumber is the number on the page
map in the HTML report. A title from a measure or expression is not evaluated, it is exported as the expression. The project
is not changed.
"""

SLOUPCE = ("PageName", "PageID", "PageHidden", "MapNumber", "VisualID", "VisualType", "VisualDisplayName", "VisualTitle", "TitleSource",
           "TitleShown", "VisualHidden", "ParentGroup", "X", "Y", "Width", "Height", "ProjectedFields", "ReferencedFields", "SourceFile",
           "AuditObject")


def _js(x) -> str:
    return json.dumps(x, ensure_ascii=False)


def _literal(x: dict):
    """Hodnota PBIR literálu: 'text' -> text, true -> true; None = není to literál."""
    h = ((x or {}).get("expr") or {}).get("Literal", {}).get("Value")
    return h[1:-1].replace("''", "'") if isinstance(h, str) and len(h) > 1 and h[0] == h[-1] == "'" else h


def _titulek(v) -> tuple[str, str, str]:
    """(titulek, zdroj: literal / expression / prázdné, zobrazení: true / false / prázdné = podle theme)."""
    text, zdroj, videt = "", "", ""
    for t in (v.data.get("visual", {}).get("visualContainerObjects") or {}).get("title") or []:
        vl = t.get("properties") or {}
        if "show" in vl:
            videt = str(_literal(vl["show"]) or "")
        if "text" in vl and not zdroj:
            h = _literal(vl["text"])
            vyraz = vl["text"].get("expr") or {}
            if h is not None:
                text, zdroj = str(h), "literal"
            elif "Measure" in vyraz:
                m = vyraz["Measure"]
                text, zdroj = f"{m.get('Expression', {}).get('SourceRef', {}).get('Entity', '')}[{m.get('Property', '')}]", "expression"
            else:
                text, zdroj = _js(vyraz), "expression"
    return text, zdroj, videt


def _role(v) -> dict[str, list[str]]:
    """Pole podle rolí vizuálu (Category, Y, Values…) jako Tabulka.Pole.

    Bere se skutečné pole, protože queryRef si po přejmenování nebo přesunu nechává staré jméno. queryRef zůstává jen tam,
    kde jedno pole nestačí (úroveň hierarchie, výpočet ve vizuálu) nebo ve vizuálu chybí."""
    from pbip import _najdi_pole

    def jmeno(x, vyraz):
        pole = {f"{t}.{c}" for t, c in _najdi_pole(vyraz)} if vyraz and "HierarchyLevel" not in vyraz else set()
        return pole.pop() if len(pole) == 1 else x.get("queryRef") or x.get("nativeQueryRef") or ", ".join(sorted(pole))
    vis = v.data.get("visual") or {}
    dotaz = vis.get("query") or {}
    if vis.get("projections"):                                                  # PBIR-Legacy: pole jsou v Select podle jména
        select = {s.get("Name"): {k: h for k, h in s.items() if k != "Name"} for s in dotaz.get("Select") or []}
        return {role: [jmeno(x, select.get(x.get("queryRef"))) for x in pp] for role, pp in vis["projections"].items() if pp}
    return {role: [jmeno(x, x.get("field")) for x in s["projections"]]
            for role, s in (dotaz.get("queryState") or {}).items() if s.get("projections")}


def radky(p):
    """Jeden slovník na vizuál nebo skupinu, v pořadí stránek a čísel na plánku (skupiny na konci stránky)."""
    from planek import klice
    klic = klice(p)

    def poradi(v):
        k = klic.get((v.stranka, v.nazev))
        return (k is None, int(k.split("-")[1]) if k else 0, v.nazev)
    for st in p.stranky:
        for v in sorted((v for v in p.vizualy if v.stranka == st.nazev), key=poradi):
            titulek, zdroj, videt = _titulek(v)
            skupina = v.data.get("visualGroup") or {}
            nadrazene = p.skupiny(v)
            x, y, w, h = (round(q, 2) for q in p.pozice(v))
            soubor = Path(v.cesta or p.report_dir / "report.json")
            k = klic.get((v.stranka, v.nazev))
            yield dict(zip(SLOUPCE, (
                st.zobrazeny, st.nazev, st.skryta, k.split("-")[1] if k else "", v.data.get("name") or v.nazev, v.typ,
                skupina.get("displayName") or (titulek if zdroj == "literal" and titulek else v.typ), titulek, zdroj, videt,
                v.skryty or any(s.skryty for s in nadrazene),
                (nadrazene[0].data.get("visualGroup") or {}).get("displayName") or nadrazene[0].nazev if nadrazene else "",
                x, y, w, h, _js({"format": p.format_reportu, "roles": _role(v)}),
                _js([{"Table": t, "Field": c} for t, c in sorted(v.pole())]),
                soubor.relative_to(p.report_dir.parent).as_posix(),             # bez cesty na disku – CSV se posílá dál
                str(p.kde(v)))))


def export(p, slozka) -> Path:
    slozka = Path(slozka)
    slozka.mkdir(parents=True, exist_ok=True)
    soubor = slozka / f"visual_map_{p.nazev}.csv"
    with open(soubor, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, SLOUPCE, delimiter=";")
        w.writeheader()
        w.writerows(radky(p))
    return soubor


def main() -> int:
    from audit import _jazyk_z_argv
    from pbip import Projekt
    _jazyk_z_argv(sys.argv[1:])
    ap = argparse.ArgumentParser(description=L(__doc__, POPIS_EN), formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("projekt", nargs="?", metavar=L("projekt", "project"))
    ap.add_argument(*jazyk.volby("--vystup", "--output"), dest="vystup", default=".", metavar=L("SLOZKA", "FOLDER"), help=L("složka pro výstup", "output folder"))
    ap.add_argument(*jazyk.volby("--jazyk", "--lang"), dest="lang", choices=["cs", "en"], help=L("jazyk výstupů (výchozí cs)", "output language (default cs)"))
    a = ap.parse_args()
    try:
        cesta = (a.projekt or input(L("Cesta k projektu (.pbip / *.Report / složka): ", "Project path (.pbip / *.Report / folder): "))).strip().strip('"')
        if not cesta:
            ap.error(L("Chybí cesta k projektu.", "The project path is missing."))
        p = Projekt(cesta)
        soubor = export(p, a.vystup)
    except (EOFError, KeyboardInterrupt):
        return 3
    except Exception as e:  # noqa: BLE001 – hláška pro člověka místo tracebacku, kód 3 jako audit.py
        print(L(f"CHYBA {a.projekt or ''}: {e}", f"ERROR {a.projekt or ''}: {e}"))
        return 3
    print(f"{p.nazev}: {tvar(len(p.stranky), 'stránka', 'stránky', 'stránek', 'page', 'pages')}, "
          f"{tvar(len(p.vizualy), 'vizuál', 'vizuály', 'vizuálů', 'visual', 'visuals')}")
    print(f"-> {soubor}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
