"""pbip_cleaner: batch fixes of Power BI reports saved as PBIP (PBIR format), without Power BI Desktop.

    python cleaner.py list          REPORT [--csv FILE]
    python cleaner.py fields        REPORT
    python cleaner.py remap         REPORT (--map FILE | --rename "Old[Field]=New[Field]" ...)
    python cleaner.py layout        REPORT --from PAGE [--to PAGE ...] [--by type|title|fields]
    python cleaner.py snap          REPORT --grid 8
    python cleaner.py theme-reset   REPORT [--what colors,fonts] [--field-bound] [--page-format]
    python cleaner.py texts-export  REPORT FILE.csv
    python cleaner.py texts-import  REPORT FILE.csv
    python cleaner.py sync-slicers  REPORT [--min 2]
    python cleaner.py cleanup       REPORT [--delete hidden,empty,groups,bookmarks,pages,customvisuals,measures]

Every command that changes files is a dry run until you add --apply. REPORT is the .pbip file, the *.Report folder
or a folder with one *.Report. Most commands accept --pages, --types and --ids to limit the scope.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pbir import (DECORATIVE, DYNAMIC, FIELDLESS, SLICERS, Batch, JsonDoc, Report, dax_refs, entity_of, general_entry,  # noqa: E402
                  is_field_bound, iter_refs, parse_ref, prune, read_csv, rewrite_dax, set_text_prop, table, text_prop,
                  write_csv)


def flags(v) -> str:
    out = []
    if v.hidden:
        out.append("skryty")
    if v.parent:
        out.append(f"ve skupine {v.parent}")
    sync = v.visual.get("syncGroup", {}).get("groupName")
    if sync:
        out.append(f"sync {sync}")
    return ", ".join(out)


# ---------------------------------------------------------------- list
def cmd_list(r: Report, a):
    sel = r.select(a.pages, a.types, a.ids, groups=True)
    header = ("Stranka", "Page ID", "Visual ID", "Typ", "Pole", "Titulek", "Poznamka")
    rows = [(v.page.name, v.page.id, v.id, v.type, v.fields, v.title, flags(v)) for v in sel]
    if a.csv:
        write_csv(Path(a.csv), header, rows)
        print(f"Zapsano {len(rows)} radku do {a.csv}")
        return
    table(header, rows)
    counts = Counter(v.type for v in sel)
    print(f"\nVizualu: {len(sel)} na {len({v.page.id for v in sel})} strankach. "
          + ", ".join(f"{t} {n}" for t, n in counts.most_common()))


# ---------------------------------------------------------------- fields
def all_docs(r: Report):
    """(label, doc) for every file that can reference model fields."""
    for doc in r.other_docs():
        yield doc.path.relative_to(r.definition).as_posix(), doc
    for v in r.visuals:
        yield f"{v.page.name} / {v.id}", v.doc
    for doc in r.bookmarks:
        yield f"bookmark {doc.data.get('displayName', doc.path.name)}", doc


def cmd_fields(r: Report, a):
    uses = defaultdict(set)
    kinds = defaultdict(set)
    for label, doc in all_docs(r):
        for kind, ref, sref, aliases in iter_refs(doc.data):
            key = f"{entity_of(sref, aliases)}[{ref['Property']}]"
            uses[key].add(label)
            kinds[key].add(kind or "?")
    for _, m in r.report_measures():
        for t, f in dax_refs(m.get("expression", "")):
            if t:
                uses[f"{t}[{f}]"].add(f"mira reportu [{m['name']}]")
                kinds[f"{t}[{f}]"].add("DAX")
    rows = [(k, "/".join(sorted(kinds[k])), len(uses[k]), ", ".join(sorted(uses[k]))[:120]) for k in sorted(uses)]
    table(("Pole", "Druh", "Pocet", "Kde"), rows, width=70)
    print(f"\nPouzitych poli: {len(rows)}. Pro kontrolu proti modelu (rozbite odkazy) spust pbip_audit.")


# ---------------------------------------------------------------- remap
def load_map(a):
    pairs = []
    if a.map:
        for row in read_csv(Path(a.map)):
            vals = [v for v in row.values() if v is not None]
            if len(vals) >= 2 and vals[0].strip():
                pairs.append((vals[0], vals[1]))
    for item in a.rename or []:
        if "=" not in item:
            raise SystemExit(f"--rename '{item}': ocekavam Stare=Nove, napr. Sales[Region]=Geo[Region]")
        pairs.append(tuple(item.split("=", 1)))
    tables, fields = {}, {}
    for old, new in pairs:
        (ot, of), (nt, nf) = parse_ref(old), parse_ref(new)
        if (of is None) != (nf is None):
            raise SystemExit(f"'{old}' -> '{new}': tabulku mapuj na tabulku, pole na pole.")
        if of is None:
            tables[ot] = nt
        else:
            fields[(ot, of)] = (nt, nf)
    if not tables and not fields:
        raise SystemExit("Prazdne mapovani. Zadej --map soubor.csv (sloupce: from;to) nebo --rename.")
    return tables, fields


class Remapper:
    def __init__(self, tables, fields):
        self.tables, self.fields = tables, fields
        self.hits = Counter()
        self.calcs: list[tuple[str, str, str]] = []  # visual calculations: (name, old DAX, new DAX)

    def target(self, entity, prop):
        if (entity, prop) in self.fields:
            self.hits[f"{entity}[{prop}]"] += 1
            return self.fields[(entity, prop)]
        if entity in self.tables:
            self.hits[entity] += 1
            return self.tables[entity], prop
        return None

    def string(self, text):
        """'Sales.Region', 'Sum(Sales.Amount)' -> renamed; returns (new_text, old_prop, new_prop)."""
        m = re.match(r"^(?P<pre>(?:\w+\()*)(?P<ref>.+?)(?P<post>\)*)$", text)
        if not m:
            return text, None, None
        ref = m["ref"]
        for (t, p), (nt, np) in self.fields.items():
            if ref == f"{t}.{p}":
                return f"{m['pre']}{nt}.{np}{m['post']}", p, np
        for t, nt in self.tables.items():
            if ref.startswith(t + "."):
                return f"{m['pre']}{nt}{ref[len(t):]}{m['post']}", None, None
        return text, None, None

    def apply(self, data):
        done, moved = set(), {}
        for _kind, ref, sref, aliases in list(iter_refs(data)):
            entity = entity_of(sref, aliases)
            new = self.target(entity, ref["Property"])
            if not new:
                continue
            nt, np = new
            ref["Property"] = np
            done.add(id(sref))
            if "Entity" in sref:
                sref["Entity"] = nt
            elif nt != entity:
                entry, from_list = aliases[sref["Source"]]
                if entity in self.tables and self.tables[entity] == nt:
                    continue  # the alias itself gets renamed below
                same = next((e for e in from_list if e.get("Entity") == nt), None)
                if same is None:
                    names = {e.get("Name") for e in from_list}
                    base = (nt[:1] or "t").lower()
                    name = next(f"{base}{i}" if i else base for i in range(100) if (f"{base}{i}" if i else base) not in names)
                    same = {"Name": name, "Entity": nt, "Type": 0}
                    from_list.append(same)
                sref["Source"] = same["Name"]
                moved.setdefault(id(from_list), []).append(entry)
        if moved:
            self._drop_unused_sources(data, moved)
        self._tables_and_strings(data, done)

    def _drop_unused_sources(self, node, moved):
        """Remove a From entry whose last field moved elsewhere: its table may no longer exist in the model."""
        if isinstance(node, dict):
            entries = moved.get(id(node.get("From")))
            if entries:
                used = set(re.findall(r'"Source": "((?:[^"\\]|\\.)*)"', json.dumps(node, ensure_ascii=False)))
                node["From"][:] = [e for e in node["From"] if not any(e is x for x in entries) or e.get("Name") in used]
            for v in node.values():
                self._drop_unused_sources(v, moved)
        elif isinstance(node, list):
            for v in node:
                self._drop_unused_sources(v, moved)

    def _visual_calcs(self, query_state, names):
        """Visual calculations refer to other fields by the name shown in the visual, so they follow its change."""
        if isinstance(query_state, dict):
            calc = query_state.get("NativeVisualCalculation")
            if isinstance(calc, dict) and isinstance(calc.get("Expression"), str):
                new = rewrite_dax(calc["Expression"], {}, {}, names)
                if new != calc["Expression"]:
                    self.calcs.append((calc.get("Name", "?"), calc["Expression"], new))
                    calc["Expression"] = new
            for v in query_state.values():
                self._visual_calcs(v, names)
        elif isinstance(query_state, list):
            for v in query_state:
                self._visual_calcs(v, names)

    def _tables_and_strings(self, node, done, names=None):
        if isinstance(node, dict):
            if isinstance(node.get("queryState"), dict):
                names = {}
            if isinstance(node.get("From"), list):
                for e in node["From"]:
                    if isinstance(e, dict) and e.get("Entity") in self.tables:
                        e["Entity"] = self.tables[e["Entity"]]
            sref = node.get("SourceRef")
            if isinstance(sref, dict) and id(sref) not in done and sref.get("Entity") in self.tables:
                self.hits[sref["Entity"]] += 1
                sref["Entity"] = self.tables[sref["Entity"]]
            for key in ("queryRef", "metadata", "queryName"):
                if isinstance(node.get(key), str):
                    new, old_p, new_p = self.string(node[key])
                    if new != node[key]:
                        node[key] = new
                        if key == "queryRef" and old_p and node.get("nativeQueryRef") == old_p:
                            node["nativeQueryRef"] = new_p
                            if names is not None and "field" in node and not node.get("displayName") and old_p != new_p:
                                names[old_p] = new_p
            for v in node.values():
                self._tables_and_strings(v, done, names)
            if names and isinstance(node.get("queryState"), dict):
                self._visual_calcs(node["queryState"], names)
        elif isinstance(node, list):
            for v in node:
                self._tables_and_strings(v, done, names)


def remap_extensions(r: Report, rm: Remapper, columns: set):
    """Report-level measures (reportExtensions.json): table, name, DAX and stored references.
    Returns [(name, old DAX, new DAX)] and warnings.

    [Name] without a table is renamed only when the old name is not a column in the report: a measure name is unique
    in the model, a column name is not, so such a reference could mean something else."""
    doc = r.extensions
    seen = Counter(f for _, f in rm.fields)
    renamed = {f: nf for (_, f), (_, nf) in rm.fields.items() if f != nf}
    measures = {f: nf for (t, f), (_, nf) in rm.fields.items() if f != nf and seen[f] == 1 and (t, f) not in columns}
    real = {k.casefold(): k for k in rm.tables} | {(t.casefold(), f.casefold()): (t, f) for t, f in rm.fields}
    by_measure = {f.casefold(): next(k for k in rm.fields if k[1] == f) for f in measures}
    warnings = []
    entities, changed = doc.data.get("entities") or [], []
    by_name: dict[str, dict] = {}
    out = []
    for e in entities:
        table_name = e.get("name", "")
        home = rm.tables.get(table_name, table_name)
        for m in [None, *(e.get("measures") or [])]:  # None keeps an entity without measures
            nt, nf = home, None
            if m is not None:
                old = m.get("expression", "")
                for t, f in dax_refs(old):  # only counts the hits, rewrite_dax does the change
                    if t:
                        rm.target(*real.get((t.casefold(), f.casefold()), (real.get(t.casefold(), t), f)))
                    elif f.casefold() in by_measure:
                        rm.target(*by_measure[f.casefold()])
                        if f'"{f}"' in old:
                            warnings.append(f"[{m['name']}]: [{f}] je mozna i sloupec vytvoreny primo v DAX, zkontroluj prepis")
                    elif f in renamed:
                        warnings.append(f"[{m['name']}]: [{f}] je bez tabulky a muze jit o sloupec, neprepsano")
                m["expression"] = rewrite_dax(old, rm.tables, rm.fields, measures)
                if m["expression"] != old:
                    changed.append((m["name"], old, m["expression"]))
                for ref in (m.get("references") or {}).get("measures") or []:
                    hit = rm.target(ref.get("entity"), ref.get("name"))
                    if hit:
                        ref["entity"], ref["name"] = hit
                hit = rm.target(table_name, m["name"])
                if hit:
                    nt, nf = hit
                    m["name"] = nf
            elif e.get("measures"):
                continue
            if nt not in by_name:
                by_name[nt] = {**e, "name": nt}
                by_name[nt].pop("measures", None)
                out.append(by_name[nt])
            if m is not None:
                by_name[nt].setdefault("measures", []).append(m)
    if entities:
        doc.data["entities"] = out
    return changed, warnings


def cmd_remap(r: Report, a):
    tables, fields = load_map(a)
    rm = Remapper(tables, fields)
    batch = Batch(r)
    rows = []
    columns = {(entity_of(sref, al), ref["Property"]) for _, doc in all_docs(r)
               for kind, ref, sref, al in iter_refs(doc.data) if kind == "Column"}
    for label, doc in all_docs(r):
        before = Counter(rm.hits)
        rm.apply(doc.data)
        if doc.changed:
            batch.save(doc)
            rows.append((label, sum((rm.hits - before).values())))
    dax_changes, warnings = [], []
    if r.extensions:
        before = Counter(rm.hits)
        dax_changes, warnings = remap_extensions(r, rm, columns)
        if r.extensions.changed:
            batch.save(r.extensions)
            rows.append(("miry reportu (reportExtensions.json)", sum((rm.hits - before).values())))
    table(("Soubor", "Odkazu"), rows, width=80)
    for name, old, new in dax_changes:
        print(f"\nDAX miry reportu [{name}]:\n  - {old.strip()}\n  + {new.strip()}")
    for name, old, new in rm.calcs:
        print(f"\nVizualni vypocet [{name}]:\n  - {old.strip()}\n  + {new.strip()}")
    for w in dict.fromkeys(warnings):
        print(f"POZOR: mira reportu {w}")
    for key in [f"{t}[{p}]" for t, p in fields] + list(tables):
        if not rm.hits[key]:
            print(f"POZOR: {key} se v reportu nepouziva (preklep, nebo uz prejmenovano?)")
    batch.commit(a.apply)


# ---------------------------------------------------------------- layout
POS_KEYS = ("x", "y", "width", "height")


def match_key(v, by):
    if by == "id":  # duplicated pages keep visual IDs
        return (v.id,)
    if by == "type":
        return (v.type,)
    if by == "title":
        return v.type, v.title
    return v.type, v.fields


def unique(visuals, by):
    groups = defaultdict(list)
    for v in visuals:
        groups[match_key(v, by)].append(v)
    return groups


def cmd_layout(r: Report, a):
    src = r.page(a.source)
    to = [r.page(p) for p in a.to] if a.to else [p for p in r.pages if p.id != src.id]
    keys = list(POS_KEYS) + (["z"] if a.z else [])
    tpl = unique([v for v in r.visuals if v.page.id == src.id], a.by)
    batch = Batch(r)
    rows = []
    for page in to:
        if page.id == src.id:
            continue
        for key, targets in unique([v for v in r.visuals if v.page.id == page.id], a.by).items():
            sources = tpl.get(key, [])
            label = " / ".join(str(k) for k in key if k)[:60]
            if len(sources) != 1 or len(targets) != 1:
                if sources:
                    rows.append((page.name, label, "", f"preskoceno: vzor {len(sources)}x, cil {len(targets)}x"))
                continue
            pos_src, v = sources[0].data.get("position", {}), targets[0]
            pos = v.data.setdefault("position", {})
            change = {k: pos_src[k] for k in keys if k in pos_src and pos.get(k) != pos_src[k]}
            if change:
                pos.update(change)
                batch.save(v.doc)
                rows.append((page.name, label, v.id, ", ".join(f"{k}={change[k]}" for k in change)))
    print(f"Vzor: {src.name}, parovani podle: {a.by}\n")
    table(("Stranka", "Vizual", "Visual ID", "Zmena"), rows, width=70)
    batch.commit(a.apply)


def rects(r: Report):
    """Visible visuals by (page, parent group), because positions in a group are relative to it."""
    out = defaultdict(dict)
    for v in r.visuals:
        pos = v.data.get("position", {})
        if not v.hidden and all(isinstance(pos.get(k), (int, float)) for k in POS_KEYS):
            out[v.page.id, v.parent][v.id] = (pos["x"], pos["y"], pos["x"] + pos["width"], pos["y"] + pos["height"])
    return out


def overlaps(boxes: dict) -> set:
    ids = list(boxes)
    return {(i, j) for n, i in enumerate(ids) for j in ids[n + 1:]
            if boxes[i][0] < boxes[j][2] and boxes[j][0] < boxes[i][2]
            and boxes[i][1] < boxes[j][3] and boxes[j][1] < boxes[i][3]}


def cmd_snap(r: Report, a):
    g = a.grid
    if g < 1:
        raise SystemExit("--grid musi byt aspon 1.")
    before = {key: overlaps(boxes) for key, boxes in rects(r).items()}
    batch = Batch(r)
    rows = []
    for v in r.select(a.pages, a.types, a.ids, groups=True):
        pos = v.data.get("position", {})
        change = {}
        for k in POS_KEYS:
            if isinstance(pos.get(k), (int, float)):
                new = max(round(pos[k] / g) * g, g if k in ("width", "height") else 0)
                if new != pos[k]:
                    change[k] = new
        if change:
            pos.update(change)
            batch.save(v.doc)
            rows.append((v.page.name, v.id, v.type, ", ".join(f"{k}={change[k]}" for k in change)))
    table(("Stranka", "Visual ID", "Typ", "Zmena"), rows, width=70)
    names = {p.id: p.name for p in r.pages}
    new = [(names[page], *pair) for (page, parent), boxes in rects(r).items()
           for pair in sorted(overlaps(boxes) - before[page, parent])]
    if new:
        print(f"\nPOZOR: po zarovnani se nove prekryva {len(new)} dvojic vizualu (zkus mensi --grid, nebo omez vyber pres --pages, --types, --ids):")
        for page, i, j in new:
            print(f"  {page}: {i} x {j}")
    batch.commit(a.apply)


# ---------------------------------------------------------------- theme-reset
FONT_RE = re.compile(r"(?i)(font(family|size)$|^textSize$)")


def is_color(value) -> bool:
    try:
        return "Literal" in value["solid"]["color"]["expr"]
    except (KeyError, TypeError):
        return False


def strip_hardcoded(objects: dict, what, field_bound) -> list[str]:
    removed = []
    for name, entries in objects.items():
        for entry in entries:
            if is_field_bound(entry) and not field_bound:
                continue
            props = entry.get("properties", {})
            for prop in list(props):
                if ("colors" in what and is_color(props[prop])) or ("fonts" in what and FONT_RE.search(prop)):
                    del props[prop]
                    removed.append(f"{name}.{prop}")
    return removed


def cmd_theme_reset(r: Report, a):
    what = {w.strip() for w in a.what.split(",") if w.strip()}
    if not what or what - {"colors", "fonts"}:
        raise SystemExit(f"--what '{a.what}': mozne hodnoty jsou colors, fonts nebo colors,fonts.")
    batch = Batch(r)
    rows = []
    skipped = 0
    for v in r.select(a.pages, a.types, a.ids):
        if v.type in DECORATIVE and not (a.types or a.ids):
            skipped += 1  # buttons, shapes and text boxes are usually styled on purpose (menus, headers)
            continue
        removed = []
        for part in ("objects", "visualContainerObjects"):
            removed += strip_hardcoded(v.visual.get(part, {}), what, a.field_bound)
        if removed:
            prune(v.visual)
            batch.save(v.doc)
            rows.append((v.page.name, v.id, v.type, ", ".join(sorted(set(removed)))))
    if a.page_format:
        for page in r.pages:
            if page.doc and (not a.pages or page.id in {r.page(p).id for p in a.pages}):
                removed = strip_hardcoded(page.doc.data.get("objects", {}), what, True)
                if removed:
                    prune(page.doc.data)
                    batch.save(page.doc)
                    rows.append((page.name, "(stranka)", "", ", ".join(sorted(set(removed)))))
    table(("Stranka", "Visual ID", "Typ", "Odstraneno"), rows, width=80)
    if skipped:
        print(f"\nPreskoceno {skipped} tlacitek, tvaru, textu a obrazku (bezne zamerny vzhled). "
              "Zahrnes je pres --types, napr. --types actionButton.")
    batch.commit(a.apply)


# ---------------------------------------------------------------- texts
TEXTS = (("title", "title", "text"), ("subtitle", "subTitle", "text"), ("alt_text", "general", "altText"))
TEXT_HEADER = ("page_id", "page", "visual_id", "type", "fields") + tuple(t[0] for t in TEXTS)


def cmd_texts_export(r: Report, a):
    rows = []
    for v in r.select(a.pages, a.types, a.ids):
        if v.type in DECORATIVE and v.type != "image":
            continue
        vals = [text_prop(v.visual, obj, prop) or "" for _, obj, prop in TEXTS]
        rows.append((v.page.id, v.page.name, v.id, v.type, v.fields, *vals))
    write_csv(Path(a.file), TEXT_HEADER, rows)
    missing = sum(1 for row in rows if not row[-1])
    print(f"Zapsano {len(rows)} vizualu do {a.file} (bez alternativniho textu: {missing}).\n"
          f"Uprav sloupce title / subtitle / alt_text (prazdna bunka = smazat, {DYNAMIC} = ponechat vyraz) "
          f"a spust texts-import.")


def cmd_texts_import(r: Report, a):
    by_id = {(v.page.id, v.id): v for v in r.visuals}
    batch = Batch(r)
    rows = []
    for line in read_csv(Path(a.file)):
        v = by_id.get((line.get("page_id", ""), line.get("visual_id", "")))
        if v is None:
            print(f"POZOR: {line.get('page_id')} / {line.get('visual_id')} v reportu neni, preskakuji")
            continue
        for col, obj, prop in TEXTS:
            if col not in line or line[col] is None:
                continue
            new = line[col].replace("\r\n", "\n").strip()
            old = text_prop(v.visual, obj, prop) or ""
            if new == old.replace("\r\n", "\n").strip() or new == DYNAMIC:
                continue
            set_text_prop(v.visual, obj, prop, new)
            rows.append((v.page.name, v.id, col, old, new or "(smazano)"))
        batch.save(v.doc)
    table(("Stranka", "Visual ID", "Sloupec", "Puvodne", "Nove"), rows)
    batch.commit(a.apply)


# ---------------------------------------------------------------- sync-slicers
def cmd_sync_slicers(r: Report, a):
    groups = defaultdict(list)
    for v in r.select(a.pages, a.types or SLICERS, a.ids):
        if v.fields:
            groups[v.fields.split(": ", 1)[-1]].append(v)
    batch = Batch(r)
    rows = []
    for field, members in sorted(groups.items()):
        if len(members) < a.min:
            continue
        names = Counter(m.visual["syncGroup"]["groupName"] for m in members if m.visual.get("syncGroup", {}).get("groupName"))
        if len(names) > 1:
            rows.append((field, len(members), "", f"preskoceno: ruzne skupiny {', '.join(names)}"))
            continue
        name = next(iter(names), None) or re.sub(r"[^\w.]+", "_", field)[:60]
        added = []
        for m in members:
            if not m.visual.get("syncGroup"):
                m.doc.data["visual"]["syncGroup"] = {"groupName": name, "fieldChanges": True, "filterChanges": True}
                batch.save(m.doc)
                added.append(m.page.name)
        rows.append((field, len(members), name, ("pridano: " + ", ".join(added)) if added else "uz synchronizovano"))
    table(("Pole", "Sliceru", "Skupina", "Stav"), rows, width=70)
    batch.commit(a.apply)


# ---------------------------------------------------------------- cleanup
CLEANUP = ("hidden", "empty", "groups", "bookmarks", "pages", "customvisuals", "measures")


def clean_bookmark(doc: JsonDoc, live: dict[str, set]) -> list[str]:
    """Drop references to missing pages and visuals from a bookmark; returns what was missing.

    live maps page ID -> IDs of its visuals and groups."""
    missing = []

    def groups(node):
        for gid in list(node):
            if gid not in ids:
                missing.append(gid)
                del node[gid]
            else:
                groups(node[gid].get("children") or {})

    sections = doc.data.get("explorationState", {}).get("sections") or {}
    for page_id in list(sections):
        if page_id not in live:
            missing.append(f"stranka {page_id}")
            del sections[page_id]
            continue
        ids, states = live[page_id], sections[page_id].get("visualContainers") or {}
        for vid in [v for v in states if v not in ids]:
            missing.append(vid)
            del states[vid]
        groups(sections[page_id].get("visualContainerGroups") or {})
    options = doc.data.get("options") or {}
    known = set().union(*live.values()) if live else set()
    targets = options.get("targetVisualNames") or []
    alive = [v for v in targets if v in known]
    if alive != targets:
        missing += [v for v in targets if v not in known and v not in missing]
        if alive:  # an empty target list could make the bookmark act on every visual, so that one stays as it is
            options["targetVisualNames"] = alive
    return missing


def unused_measures(r: Report) -> list[tuple[str, dict]]:
    """Report-level measures that no visual, filter or bookmark shows, not even through another report-level measure."""
    own = r.report_measures()
    names = {m["name"].casefold(): m for _, m in own}
    used = {ref["Property"].casefold() for _, doc in all_docs(r) for _, ref, _, _ in iter_refs(doc.data)} & set(names)
    queue = list(used)
    while queue:
        for _, f in dax_refs(names[queue.pop()].get("expression", "")):
            if f.casefold() in names and f.casefold() not in used:
                used.add(f.casefold())
                queue.append(f.casefold())
    return [(t, m) for t, m in own if m["name"].casefold() not in used]


def cmd_cleanup(r: Report, a):
    delete = set(filter(None, (a.delete or "").split(",")))
    if "all" in delete:
        delete = set(CLEANUP)
    unknown = delete - set(CLEANUP)
    if unknown:
        raise SystemExit(f"--delete: nezname kategorie {', '.join(sorted(unknown))}. Mozne: {', '.join(CLEANUP)}, all")
    marks_text = "\n".join(d.path.read_text(encoding="utf-8-sig") for d in r.bookmarks)
    children = Counter(v.parent for v in r.visuals if v.parent)
    batch = Batch(r)
    rows = []
    kept = Counter()
    report_file = r.definition / "report.json"
    report_doc = JsonDoc(report_file) if report_file.exists() else None
    custom = set()  # AppSource, organizational and imported from a file
    if report_doc:
        custom |= set(report_doc.data.get("publicCustomVisuals") or [])
        custom |= {x.get("name") for x in report_doc.data.get("organizationCustomVisuals") or []}
        custom |= {x.get("name") for x in report_doc.data.get("resourcePackages") or [] if x.get("type") == "CustomVisual"}
    live = {p.id: set() for p in r.pages if p.doc}
    for v in r.visuals:
        live.setdefault(v.page.id, set()).add(v.id)

    def found(cat, page, vid, typ, why, path=None, fix=None):
        """fix = label of a change inside a file; path = file or folder to delete. Neither = listed only."""
        if cat == "hidden" and path is None and not a.show_kept:
            kept[why] += 1
            return False
        doomed = cat in delete and (path is not None or fix is not None)
        rows.append((cat, page, vid, typ, why, (fix or "SMAZAT") if doomed else ""))
        if doomed and path is not None:
            batch.delete(path)
        return doomed

    for v in r.visuals:
        gone = False
        if v.is_group:
            if not children[v.id]:
                gone = found("groups", v.page.name, v.id, "group", "prazdna skupina", v.dir)
        elif v.hidden:
            if v.type in SLICERS:
                found("hidden", v.page.name, v.id, v.type, "skryty slicer, filtruje stranku (nechavam)")
            elif v.id in marks_text:
                found("hidden", v.page.name, v.id, v.type, "skryty, pouziva ho bookmark (nechavam)")
            else:
                gone = found("hidden", v.page.name, v.id, v.type, "skryty, zadny bookmark ho neukazuje", v.dir)
        elif v.type in DECORATIVE | FIELDLESS or any(d.get("projections") for d in v.query_state.values()):
            pass
        elif v.type in custom or v.type == "?":
            found("empty", v.page.name, v.id, v.type, "bez poli, ale custom visual je nemusi potrebovat (nechavam)")
        else:
            gone = found("empty", v.page.name, v.id, v.type, "bez poli", v.dir)
        if gone:
            live[v.page.id].discard(v.id)

    # pages: no visual at all (a page emptied by this very run shows up next time)
    visuals_text = "\n".join(v.doc.path.read_text(encoding="utf-8-sig") for v in r.visuals)
    active_pages = {d.data.get("explorationState", {}).get("activeSection") for d in r.bookmarks}
    full = {v.page.id for v in r.visuals}
    last = None if full else next((p for p in r.pages if p.doc), None)  # a report needs at least one page
    dead_pages = []
    for p in r.pages:
        if p.doc is None:
            if p.id not in full:
                found("pages", p.name, p.id, "slozka", "slozka bez page.json a bez vizualu", p.dir)
            continue
        if p.id in full:
            continue
        if (p.doc.data.get("objects") or {}).get("background") and '"image"' in json.dumps(p.doc.data["objects"]):
            found("pages", p.name, p.id, "page", "bez vizualu, ale ma obrazek na pozadi (nechavam)")
        elif p.id in visuals_text or p.id in active_pages:
            found("pages", p.name, p.id, "page", "bez vizualu, ale vede na ni tlacitko, tooltip nebo bookmark (nechavam)")
        elif p is last:
            found("pages", p.name, p.id, "page", "bez vizualu, ale report musi mit aspon jednu stranku (nechavam)")
        elif found("pages", p.name, p.id, "page", "bez vizualu", p.dir):
            dead_pages.append(p.id)
    if dead_pages:
        for pid in dead_pages:
            live.pop(pid, None)
        index_file = r.pages_dir / "pages.json"
        if index_file.exists():
            index = JsonDoc(index_file)
            if "pageOrder" in index.data:
                index.data["pageOrder"] = [x for x in index.data["pageOrder"] if x not in dead_pages]
            if index.data.get("activePageName") in dead_pages:
                rest = [p for p in r.pages if p.doc and p.id not in dead_pages]
                shown = [p for p in rest if p.doc.data.get("visibility") != "HiddenInViewMode"]
                index.data["activePageName"] = (shown or rest)[0].id
            batch.save(index)

    # bookmarks: the whole bookmark when its page is gone, otherwise only the dead references inside
    dead = set()
    for doc in r.bookmarks:
        name = doc.data.get("displayName", doc.path.name)
        active = doc.data.get("explorationState", {}).get("activeSection")
        if active and active not in live:
            if found("bookmarks", "", name, "bookmark", f"stranka {active} neexistuje", doc.path):
                dead.add(doc.data.get("name"))
            continue
        missing = clean_bookmark(doc, live)
        if missing:
            found("bookmarks", "", name, "bookmark", f"odkazuje na neexistujici: {', '.join(missing)}",
                  fix="VYCISTIT" if doc.changed else None)
            if "bookmarks" in delete:
                batch.save(doc)
    if dead:
        index_file = r.definition / "bookmarks" / "bookmarks.json"
        if index_file.exists():
            index = JsonDoc(index_file)

            def keep(items):
                out = []
                for it in items:
                    if it.get("name") in dead:
                        continue
                    if "children" in it:
                        it["children"] = [c for c in it["children"] if c not in dead]
                    out.append(it)
                return out
            index.data["items"] = keep(index.data.get("items", []))
            batch.save(index)

    # custom visuals registered in the report that no visual uses
    if report_doc:
        doc = report_doc
        types = {v.type for v in r.visuals}
        registered = doc.data.get("publicCustomVisuals") or []
        unused = [x for x in registered if x not in types]
        for x in unused:
            found("customvisuals", "", x, "AppSource", "zadny vizual ho nepouziva", fix="ODEBRAT")
        if unused and "customvisuals" in delete:
            doc.data["publicCustomVisuals"] = [x for x in registered if x in types]
            if not doc.data["publicCustomVisuals"]:
                del doc.data["publicCustomVisuals"]
            batch.save(doc)
        for x in doc.data.get("organizationCustomVisuals") or []:
            if x.get("name") not in types:
                found("customvisuals", "", x.get("name", "?"), "organizacni", "mozna nepouzity, over v Desktopu (nechavam)")

    # report-level measures
    unused = unused_measures(r)
    for t, m in unused:
        found("measures", "", f"{t}[{m['name']}]", "mira reportu", "nepouziva ji zadny vizual, filtr ani bookmark", fix="SMAZAT")
    if unused and "measures" in delete:
        ids = {id(m) for _, m in unused}
        if len(unused) == len(r.report_measures()):
            batch.delete(r.extensions.path)
        else:
            entities = r.extensions.data["entities"]
            for e in entities:
                e["measures"] = [m for m in e.get("measures") or [] if id(m) not in ids]
            r.extensions.data["entities"] = [e for e in entities if e["measures"]]
            batch.save(r.extensions)

    table(("Kategorie", "Stranka", "ID / nazev", "Typ", "Nalez", "Akce"), rows, width=70)
    for why, n in kept.most_common():
        print(f"\n{n}x {why}. Seznam: --show-kept")
    if not delete:
        print(f"\nJen vypis. Ke smazani pridej napr. --delete hidden,empty --apply (kategorie: {', '.join(CLEANUP)}, all)")
    batch.commit(a.apply)


# ---------------------------------------------------------------- CLI
def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:
            pass
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("report", help=".pbip, slozka *.Report nebo slozka s jednim reportem")
    scope = argparse.ArgumentParser(add_help=False)
    scope.add_argument("--pages", nargs="+", help="ID nebo nazvy stranek")
    scope.add_argument("--types", nargs="+", help="typy vizualu, napr. tableEx slicer")
    scope.add_argument("--ids", nargs="+", help="ID vizualu")
    write = argparse.ArgumentParser(add_help=False)
    write.add_argument("--apply", action="store_true", help="zapsat zmeny (bez nej jen nahled)")

    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list", parents=[common, scope], help="vypis vizualu")
    s.add_argument("--csv", help="ulozit do CSV misto vypisu")
    s.set_defaults(fn=cmd_list)
    sub.add_parser("fields", parents=[common], help="pole modelu pouzita v reportu").set_defaults(fn=cmd_fields)
    s = sub.add_parser("remap", parents=[common, write], help="prejmenovani / presun poli a tabulek")
    s.add_argument("--map", help="CSV se sloupci from;to (Tabulka[Pole] nebo Tabulka)")
    s.add_argument("--rename", action="append", help="Stare=Nove, napr. Sales[Region]=Geo[Region]")
    s.set_defaults(fn=cmd_remap)
    s = sub.add_parser("layout", parents=[common, write], help="pozice a velikosti podle vzorove stranky")
    s.add_argument("--from", dest="source", required=True, help="vzorova stranka")
    s.add_argument("--to", nargs="+", help="cilove stranky (vychozi: vsechny ostatni)")
    s.add_argument("--by", choices=("id", "title", "fields", "type"), default="id",
                   help="parovani vizualu: id (vychozi, duplikovane stranky), title, fields, type")
    s.add_argument("--z", action="store_true", help="kopirovat i poradi vrstev (z)")
    s.set_defaults(fn=cmd_layout)
    s = sub.add_parser("snap", parents=[common, scope, write], help="zarovnani do mrizky")
    s.add_argument("--grid", type=int, default=8)
    s.set_defaults(fn=cmd_snap)
    s = sub.add_parser("theme-reset", parents=[common, scope, write], help="odstraneni napevno zadanych barev a pisma")
    s.add_argument("--what", default="colors,fonts")
    s.add_argument("--field-bound", action="store_true", help="i barvy konkretnich rad / poli (jinak zustanou)")
    s.add_argument("--page-format", action="store_true", help="i pozadi a format stranek")
    s.set_defaults(fn=cmd_theme_reset)
    s = sub.add_parser("texts-export", parents=[common, scope], help="titulky a alt texty do CSV")
    s.add_argument("file")
    s.set_defaults(fn=cmd_texts_export)
    s = sub.add_parser("texts-import", parents=[common, write], help="titulky a alt texty z CSV")
    s.add_argument("file")
    s.set_defaults(fn=cmd_texts_import)
    s = sub.add_parser("sync-slicers", parents=[common, scope, write], help="synchronizace slicerů se stejnym polem")
    s.add_argument("--min", type=int, default=2, help="minimalni pocet sliceru na stejnem poli")
    s.set_defaults(fn=cmd_sync_slicers)
    s = sub.add_parser("cleanup", parents=[common, write], help="skryte a prazdne vizualy, skupiny, stranky, bookmarky, custom visuals, miry reportu")
    s.add_argument("--delete", help=f"kategorie ke smazani oddelene carkou: {','.join(CLEANUP)} nebo all")
    s.add_argument("--show-kept", action="store_true", help="vypsat i skryte vizualy, ktere zustavaji")
    s.set_defaults(fn=cmd_cleanup)

    a = p.parse_args(argv)
    for name in ("pages", "types", "ids", "apply"):
        if not hasattr(a, name):
            setattr(a, name, None)
    a.fn(Report(a.report), a)


if __name__ == "__main__":
    main()
