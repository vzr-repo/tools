"""Soupis všech vizuálů reportu -> CSV: stránka, typ, titulek, pole podle rolí, pozice, skrytí.

    python visual_map.py <report.pbip | složka *.Report | složka projektu> [--vystup slozka] [--lang en]
    python audit.py <projekt> --visual-map        # totéž jako součást auditu

Výstup: visual_map_<nazev>.csv (oddělovač ;, UTF-8 s BOM – otevře se v Excelu). Názvy sloupců jsou v obou jazycích stejné,
aby na ně šlo navázat v Power Query. AuditObject je umístění vizuálu zapsané jako v audit_<nazev>.csv, MapNumber je číslo
na plánku stránek v HTML, FieldsByRole skutečná pole podle rolí. VisualLabel je čitelný popisek k ID: titulek, text
v poli nebo na tlačítku, jinak názvy polí. PageFolder a VisualFolder jsou složky na disku (smí se jmenovat jinak než ID). Titulek z míry nebo výrazu se nevyhodnocuje, vypíše se jako výraz. Projekt se nemění.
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
map in the HTML report, FieldsByRole the actual fields by role. VisualLabel is a readable label for the ID: the title, the text
of a text box or button, otherwise field names. PageFolder and VisualFolder are the folders on disk (may differ from the ID). A title from a measure or expression is not evaluated, it is exported as the expression. The project
is not changed.
"""

# Na názvy, pořadí a obsah prvních 22 sloupců můžou navazovat dotazy – neměnit, nové přidávat na konec.
SLOUPCE = ("ReportName", "PageOrder", "PageID", "PageName", "PageHidden", "VisualID", "VisualDisplayName", "VisualType", "VisualTitle",
           "TitleSource", "TitleExpression", "TitleShown", "VisualHidden", "ParentGroupID", "ProjectedFields", "ReferencedFields",
           "X", "Y", "Z", "Width", "Height", "SourceFile",
           "AuditObject", "MapNumber", "PageX", "PageY", "HiddenByGroup", "FieldsByRole", "VisualLabel", "PageFolder", "VisualFolder")


def _js(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":")) if x else ""


def _literal(x: dict):
    """Hodnota PBIR literálu: 'text' -> text, true -> true; None = není to literál."""
    h = ((x or {}).get("expr") or {}).get("Literal", {}).get("Value")
    return h[1:-1].replace("''", "'") if isinstance(h, str) and len(h) > 1 and h[0] == h[-1] == "'" else h


def _titulek(v) -> tuple[str, str, str, str]:
    """(titulek, zdroj: none / literal / expression / multiple, výraz jako JSON, zobrazení: true / false / prázdné = podle theme)."""
    videt, texty = "", []
    for t in (v.data.get("visual", {}).get("visualContainerObjects") or {}).get("title") or []:
        vl = t.get("properties") or {}
        videt = str(_literal(vl.get("show")) or videt)
        if (vl.get("text") or {}).get("expr"):
            texty.append(vl["text"])
    if not texty:
        return "", "none", "", videt
    if len(texty) > 1:
        return "[Multiple title expressions]", "multiple", _js([x["expr"] for x in texty]), videt
    h = _literal(texty[0])
    return (str(h), "literal", "", videt) if h is not None else ("[Dynamic expression]", "expression", _js(texty[0]["expr"]), videt)


def _projekce(v) -> str:
    """Projekce tak, jak jsou v souboru (včetně queryRef a výrazů). Čitelná jména polí jsou ve FieldsByRole."""
    vis = v.data.get("visual") or {}
    stavy = (vis.get("query") or {}).get("queryState")
    if isinstance(stavy, dict):
        druh, role = "PBIR", {r: s["projections"] for r, s in stavy.items() if "projections" in (s or {})}
    else:
        druh, role = "legacy-queryRef", vis.get("projections")
    return _js({"format": druh, "roles": role}) if role else ""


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
    """Jeden slovník na vizuál nebo skupinu. X a Y jsou jako v souboru (ve skupině relativní k ní), PageX a PageY na stránce."""
    from planek import klice
    klic = klice(p)
    for cislo, st in enumerate(p.stranky, 1):
        for v in sorted((v for v in p.vizualy if v.stranka == st.nazev), key=lambda v: v.nazev):
            pos = v.data.get("position") or {}
            px, py, *_ = p.pozice(v)
            soubor = Path(v.cesta or p.report_dir / "report.json")
            yield dict(zip(SLOUPCE, (
                p.nazev, cislo, st.nazev, st.zobrazeny, st.skryta, v.nazev, (v.data.get("visualGroup") or {}).get("displayName", ""), v.typ,
                *_titulek(v), v.skryty, v.data.get("parentGroupName", ""), _projekce(v),
                _js([{"Table": t, "Field": c} for t, c in sorted(v.pole())]),
                *(pos.get(k, "") for k in ("x", "y", "z", "width", "height")),
                soubor.relative_to(p.report_dir.parent).as_posix(),             # bez cesty na disku – CSV se posílá dál
                str(p.kde(v)), klic.get((v.stranka, v.nazev), "-").split("-")[1], round(px, 2), round(py, 2),
                any(s.skryty for s in p.skupiny(v)), _js(_role(v)),
                v.popisek, st.slozka.name if st.slozka else "", v.cesta.parent.name if v.cesta else ""), strict=True))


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
