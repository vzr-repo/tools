from copy import deepcopy
from pathlib import Path
import json
import os
import sys

# =============================== KONFIGURACE ===============================
PROJECT = Path(r"C:\PowerBI\MujProjekt")  # slozka s .pbip; Path.home() / ... = profilova slozka
REPORT = PROJECT / "MujReport.Report"

# Hotovy vizual, jak ma vysledek vypadat (typ + formatovani).
TEMPLATE = REPORT / r"definition\pages\<PAGE_ID>\visuals\<VISUAL_ID>\visual.json"

# Typy vizualu, ktere se v davce meni. Priklady: "slicer", "tableEx" (tabulka), "pivotTable" (matice),
# "clusteredColumnChart". Presny typ ukaze  python .\replace_visuals.py --list all
SOURCE_TYPES = ["slicer"]

# Odkud se berou pole:
#   "template" = pole ze sablony; zmeni se jen cile se stejnymi poli jako REFERENCE (napr. slicer -> listSlicer)
#   "target"   = kazdy cil si necha sva pole, ze sablony prevezme typ a formatovani
#                (tabulka -> matice, sjednoceni vzhledu grafu)
FIELDS = "template"

# Jen pro FIELDS = "template": vizual se spravnymi poli v puvodnim typu. None = porovnat primo se sablonou.
REFERENCE = None

# Jen pro FIELDS = "target" pri zmene typu: do ktere role sablony se presunou pole cile.
# Klic = role cile. Hodnota = nova role, nebo slovnik podle druhu pole
# ("Column", "Measure", "Aggregation", "HierarchyLevel", "*" = ostatni).
# Tabulka -> matice:  {"Values": {"Column": "Rows", "HierarchyLevel": "Rows", "*": "Values"}}
# Matice -> tabulka:  {"Rows": "Values", "Columns": "Values"}
ROLE_MAP = {}

# Jen pro FIELDS = "target": True = cil si necha formatovani vazane na sva pole (sirky sloupcu,
# podminene formatovani, barvy konkretnich rad). False = vse jen podle sablony.
KEEP_FIELD_FORMAT = True

# Obsah, ktery zustane z cile (neprepise se sablonou): (cast, objekt, vlastnost).
KEEP_FROM_TARGET = [
    ("visualContainerObjects", "title", "text"),
    ("visualContainerObjects", "subTitle", "text"),
    ("visualContainerObjects", "general", "altText"),
    ("objects", "general", "filter"),       # vyber ve sliceru
    ("objects", "general", "selfFilter"),
]

TARGET_IDS = []  # vypise  python replace_visuals.py --list
APPLY = False  # True az po kontrole vypisu; po davce vrat na False
# ===========================================================================

FIELD_SELECTORS = ("metadata", "data")  # selektory, ktere vazou formatovani na konkretni pole nebo hodnotu


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def query_state(visual):
    return visual.get("query", {}).get("queryState")


def field_kind(projection):
    return next(iter(projection.get("field", {})), "?")


def describe_fields(state):
    """'Role: Tabulka.Sloupec, ...' pro vypis."""
    parts = []
    for role, data in (state or {}).items():
        refs = [p.get("queryRef") or p.get("nativeQueryRef") or "?" for p in data.get("projections", [])]
        parts.append(f"{role}: {', '.join(refs)}")
    return " | ".join(parts)


def title(visual):
    try:
        return visual["visualContainerObjects"]["title"][0]["properties"]["text"]["expr"]["Literal"]["Value"].strip("'")
    except (KeyError, IndexError, TypeError, AttributeError):
        return ""


# ------------------------------- nacteni -----------------------------------
pages_dir = REPORT / "definition" / "pages"
for label, path in (("REPORT", pages_dir), ("TEMPLATE", TEMPLATE)):
    if not path.exists():
        raise SystemExit(f"{label} neexistuje: {path}")
if FIELDS not in ("template", "target"):
    raise SystemExit('FIELDS musi byt "template" nebo "target".')
if FIELDS == "template" and ROLE_MAP:
    raise SystemExit('ROLE_MAP se pouziva jen s FIELDS = "target".')

template = read_json(TEMPLATE)
tpl_visual = template.get("visual", {})
new_type = tpl_visual.get("visualType")
if not new_type:
    raise SystemExit("TEMPLATE neni vizual (chybi visualType).")
template_id = template.get("name")

ref_state = None
if FIELDS == "template":
    if REFERENCE is not None:
        if not REFERENCE.exists():
            raise SystemExit(f"REFERENCE neexistuje: {REFERENCE}")
        ref_visual = read_json(REFERENCE).get("visual", {})
        if ref_visual.get("visualType") not in SOURCE_TYPES:
            raise SystemExit(
                f"REFERENCE je typ {ref_visual.get('visualType')}, ne {SOURCE_TYPES}. Pokud uz byla prevedena, "
                "nastav REFERENCE na zalohu puvodniho visual.json mimo slozku definition."
            )
        ref_state = query_state(ref_visual)
    else:
        ref_state = query_state(tpl_visual)
    if ref_state is None:
        raise SystemExit("REFERENCE (nebo sablona) nema queryState, neni s cim porovnat pole cilu.")

allowed_roles = set(query_state(tpl_visual) or {})
for rule in ROLE_MAP.values():
    allowed_roles.update([rule] if isinstance(rule, str) else rule.values())

index = {}
for path in pages_dir.glob("*/visuals/*/visual.json"):
    index.setdefault(read_json(path).get("name", path.parent.name), []).append(path)  # slozka muze byt prejmenovana


# ------------------------------- transformace ------------------------------
def remap_roles(state, where):
    out = {}
    for role, data in state.items():
        rule = ROLE_MAP.get(role, role)
        extra = {k: v for k, v in data.items() if k != "projections"}
        if extra and not isinstance(rule, str):
            raise SystemExit(f"{where}: role {role} obsahuje {list(extra)}; rozdeleni podle druhu pole tu nejde.")
        for proj in data.get("projections", []):
            new_role = rule if isinstance(rule, str) else rule.get(field_kind(proj), rule.get("*", role))
            if new_role not in allowed_roles:
                raise SystemExit(
                    f"{where}: role '{new_role}' sablona nezna (zna {sorted(allowed_roles)}). Dopln ROLE_MAP."
                )
            out.setdefault(new_role, {"projections": []})["projections"].append(deepcopy(proj))
        if extra:
            out.setdefault(rule, {"projections": []}).update(deepcopy(extra))
    return out


def is_field_bound(entry):
    selector = entry.get("selector") or {}
    return any(key in selector for key in FIELD_SELECTORS)


def merge_objects(tpl_objects, tgt_objects):
    """Obecne formatovani ze sablony + formatovani cile vazane na jeho vlastni pole (sirky, podminene formatovani)."""
    merged = {}
    for name in dict.fromkeys(list(tpl_objects) + list(tgt_objects)):
        entries = [deepcopy(e) for e in tpl_objects.get(name, []) if not is_field_bound(e)]
        if KEEP_FIELD_FORMAT:
            entries += [deepcopy(e) for e in tgt_objects.get(name, []) if is_field_bound(e)]
        if entries:
            merged[name] = entries
    return merged


def get_prop(visual, part, obj, prop):
    for entry in visual.get(part, {}).get(obj, []):
        if not entry.get("selector") and prop in entry.get("properties", {}):
            return entry["properties"][prop]
    return None


def drop_prop(visual, part, obj, prop):
    for entry in visual.get(part, {}).get(obj, []):
        if not entry.get("selector"):
            entry.get("properties", {}).pop(prop, None)


def set_prop(visual, part, obj, prop, value):
    entries = visual.setdefault(part, {}).setdefault(obj, [])
    for entry in entries:
        if not entry.get("selector"):
            entry.setdefault("properties", {})[prop] = value
            return
    entries.append({"properties": {prop: value}})


def cleanup(visual):
    for part in ("objects", "visualContainerObjects"):
        objects = visual.get(part)
        if objects is None:
            continue
        for name in list(objects):
            objects[name] = [e for e in objects[name] if e.get("properties") or e.get("selector")]
            if not objects[name]:
                del objects[name]
        if not objects:
            del visual[part]


def build(old, where):
    new = deepcopy(tpl_visual)
    if FIELDS == "target":
        query = deepcopy(old.get("query", {}))
        if "queryState" in query:
            query["queryState"] = remap_roles(query["queryState"], where)
        if query:
            new["query"] = query
        else:
            new.pop("query", None)
        for part in ("objects", "visualContainerObjects"):
            new[part] = merge_objects(tpl_visual.get(part, {}), old.get(part, {}))
    new.pop("syncGroup", None)
    if "syncGroup" in old:
        new["syncGroup"] = deepcopy(old["syncGroup"])
    for part, obj, prop in KEEP_FROM_TARGET:
        value = get_prop(old, part, obj, prop)
        drop_prop(new, part, obj, prop)
        if value is not None:
            set_prop(new, part, obj, prop, deepcopy(value))
    cleanup(new)
    return new


# ------------------------------- --list -------------------------------------
def page_dirs():
    order_file = pages_dir / "pages.json"
    order = read_json(order_file).get("pageOrder", []) if order_file.exists() else []
    position = {page_id: i for i, page_id in enumerate(order)}

    def page_id(p):
        page_file = p / "page.json"
        return (read_json(page_file).get("name") if page_file.exists() else None) or p.name
    return sorted((p for p in pages_dir.iterdir() if p.is_dir()), key=lambda p: (position.get(page_id(p), len(order)), p.name))


def list_visuals(show_all):
    """Jen cte: vypise vizualy a navrhne TARGET_IDS."""
    rows, suggested = [], []
    for page_dir in page_dirs():
        page_file = page_dir / "page.json"
        page_name = read_json(page_file).get("displayName", "") if page_file.exists() else ""
        for path in sorted(page_dir.glob("visuals/*/visual.json")):
            data = read_json(path)
            visual = data.get("visual")
            if visual is None:  # skupina vizualu
                continue
            vtype = visual.get("visualType", "")
            if not show_all and vtype not in SOURCE_TYPES and vtype != new_type:
                continue
            vid = data.get("name", path.parent.name)
            same_fields = FIELDS == "target" or query_state(visual) == ref_state
            if vid == template_id:
                mark = "SABLONA"
            elif vtype in SOURCE_TYPES:
                mark = "CIL" if same_fields else "jina pole"
                if same_fields:
                    suggested.append(vid)
            elif vtype == new_type and same_fields:
                mark = "uz prevedeno"
            else:
                mark = ""
            rows.append((page_name, page_dir.name, vid, vtype, describe_fields(query_state(visual)), title(visual), mark))

    print(f"Rezim: {'/'.join(SOURCE_TYPES)} -> {new_type}, pole z {'sablony' if FIELDS == 'template' else 'cile'}\n")
    if not rows:
        print("Zadny odpovidajici vizual.")
        return
    header = ("Stranka", "Page ID", "Visual ID", "Typ", "Pole", "Titulek", "Stav")
    widths = [min(max(len(str(r[i])) for r in rows + [header]), 50) for i in range(len(header))]
    for r in [header] + rows:
        print("  ".join(str(v)[:50].ljust(w) for v, w in zip(r, widths)).rstrip())
    print(f"\nCile: {len(suggested)}")
    print("TARGET_IDS = " + json.dumps(suggested))


if "--list" in sys.argv:
    list_visuals(show_all="all" in sys.argv)
    raise SystemExit

# ------------------------------- davka --------------------------------------
if template_id in TARGET_IDS:
    raise SystemExit("ID sablony nesmi byt v TARGET_IDS.")

changes = []
skipped = 0
for visual_id in dict.fromkeys(TARGET_IDS):
    matches = index.get(visual_id, [])
    if len(matches) != 1:
        raise SystemExit(f"{visual_id}: ID chybi nebo neni jednoznacne.")

    path = matches[0]
    where = path.relative_to(REPORT)
    raw = path.read_bytes().decode("utf-8-sig")  # bez prevodu koncu radku
    target = json.loads(raw)
    old = target.get("visual", {})
    vtype = old.get("visualType")

    if vtype not in SOURCE_TYPES:
        if vtype == new_type:
            print(f"{where}: uz je {new_type}, preskakuji")
            skipped += 1
            continue
        raise SystemExit(f"{where}: typ {vtype} neni v SOURCE_TYPES {SOURCE_TYPES}.")
    if target.get("name") != visual_id or target.get("$schema") != template.get("$schema"):
        raise SystemExit(f"{where}: neodpovida ID nebo $schema sablony (uloz report v aktualnim Power BI Desktopu).")
    if FIELDS == "template" and query_state(old) != ref_state:
        raise SystemExit(f"{where}: ma jina pole nez REFERENCE ({describe_fields(query_state(old))}).")

    target["visual"] = build(old, where)
    newline = "\r\n" if "\r\n" in raw else "\n"  # zachova konce radku, at Git diff ukaze jen skutecne zmeny
    final = "\n" if raw.endswith("\n") else ""  # Power BI Desktop pise visual.json bez koncoveho radku
    content = (json.dumps(target, ensure_ascii=False, indent=2) + final).replace("\n", newline)
    changes.append((path, content))
    print(f"{where}: {vtype} -> {new_type}")
    if FIELDS == "target":
        print(f"    pole: {describe_fields(query_state(target['visual']))}")
        if vtype != new_type and not ROLE_MAP:
            print("    POZOR: meni se typ a ROLE_MAP je prazdny, pole zustala v puvodnich rolich. Zkontroluj je.")

if not APPLY:
    print(f"Dry run: zadny soubor nebyl zmenen. K uprave: {len(changes)}, preskoceno: {skipped}")
    raise SystemExit

# Nejdriv zapise vsechny docasne soubory, teprve potom je prohodi. Chyba pri zapisu tak nenecha pulku davky.
temps = []
try:
    for path, content in changes:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(content, encoding="utf-8", newline="")
        temps.append((tmp, path))
except Exception:
    for tmp, _ in temps:
        tmp.unlink(missing_ok=True)
    raise
for tmp, path in temps:
    os.replace(tmp, path)
print(f"Upraveno: {len(changes)}, preskoceno: {skipped}")
