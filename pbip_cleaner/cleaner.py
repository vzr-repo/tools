"""pbip_cleaner: batch fixes of Power BI reports saved as PBIP (PBIR format), without Power BI Desktop.

    python cleaner.py list          REPORT [--all] [--csv FILE]
    python cleaner.py fields        REPORT
    python cleaner.py remap         REPORT (--map FILE | --rename "Old[Field]=New[Field]" ...)
    python cleaner.py layout        REPORT --from PAGE [--to PAGE ...] [--by type|title|fields]
    python cleaner.py snap          REPORT --grid 8
    python cleaner.py theme-reset   REPORT [--what colors,fonts] [--field-bound] [--page-format]
    python cleaner.py texts-export  REPORT FILE.csv
    python cleaner.py texts-import  REPORT FILE.csv
    python cleaner.py sync-slicers  REPORT [--min 2]
    python cleaner.py cleanup       REPORT [--delete hidden,empty,groups,bookmarks]

Every command that changes files is a dry run until you add --apply. REPORT is the .pbip file, the *.Report folder
or a folder with one *.Report. Most commands accept --pages, --types and --ids to limit the scope.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pbir import (DECORATIVE, DYNAMIC, SLICERS, Batch, JsonDoc, Report, entity_of, general_entry,  # noqa: E402
                  is_field_bound, iter_refs, parse_ref, prune, read_csv, set_text_prop, table, text_prop, write_csv)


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
        done = set()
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
        self._tables_and_strings(data, done)

    def _tables_and_strings(self, node, done):
        if isinstance(node, dict):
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
            for v in node.values():
                self._tables_and_strings(v, done)
        elif isinstance(node, list):
            for v in node:
                self._tables_and_strings(v, done)


def cmd_remap(r: Report, a):
    tables, fields = load_map(a)
    rm = Remapper(tables, fields)
    batch = Batch(r)
    rows = []
    for label, doc in all_docs(r):
        before = Counter(rm.hits)
        rm.apply(doc.data)
        if doc.changed:
            batch.save(doc)
            rows.append((label, sum((rm.hits - before).values())))
    table(("Soubor", "Odkazu"), rows, width=80)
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


def cmd_snap(r: Report, a):
    g = a.grid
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
    what = set(a.what.split(","))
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
            new = line[col].strip()
            old = text_prop(v.visual, obj, prop) or ""
            if new == old or new == DYNAMIC:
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
def cmd_cleanup(r: Report, a):
    delete = set(filter(None, (a.delete or "").split(",")))
    unknown = delete - {"hidden", "empty", "groups", "bookmarks"}
    if unknown:
        raise SystemExit(f"--delete: nezname kategorie {', '.join(unknown)}")
    marks_text = "\n".join(d.path.read_text(encoding="utf-8-sig") for d in r.bookmarks)
    children = Counter(v.parent for v in r.visuals if v.parent)
    batch = Batch(r)
    rows = []

    def found(cat, page, vid, typ, why, path=None):
        doomed = cat in delete and path is not None
        rows.append((cat, page, vid, typ, why, "SMAZAT" if doomed else ""))
        if doomed:
            batch.delete(path)

    for v in r.visuals:
        if v.is_group:
            if not children[v.id]:
                found("groups", v.page.name, v.id, "group", "prazdna skupina", v.dir)
            continue
        if v.hidden:
            if v.type in SLICERS:
                rows.append(("hidden", v.page.name, v.id, v.type, "skryty slicer, filtruje stranku (nechavam)", ""))
            elif v.id in marks_text:
                rows.append(("hidden", v.page.name, v.id, v.type, "skryty, pouziva ho bookmark (nechavam)", ""))
            else:
                found("hidden", v.page.name, v.id, v.type, "skryty, zadny bookmark ho neukazuje", v.dir)
        elif v.type not in DECORATIVE and not any(d.get("projections") for d in v.query_state.values()):
            found("empty", v.page.name, v.id, v.type, "bez poli", v.dir)

    pages = {p.id for p in r.pages}
    by_page = defaultdict(set)
    for v in r.visuals:
        by_page[v.page.id].add(v.id)
    dead = set()
    for doc in r.bookmarks:
        state = doc.data.get("explorationState", {})
        name = doc.data.get("displayName", doc.path.name)
        active = state.get("activeSection")
        if active and active not in pages:
            found("bookmarks", "", name, "bookmark", f"stranka {active} neexistuje", doc.path)
            if "bookmarks" in delete:
                dead.add(doc.data.get("name"))
            continue
        gone = sorted(vid for sec_id, sec in state.get("sections", {}).items() if sec_id in pages
                      for vid in sec.get("visualContainers", {}) if vid not in by_page[sec_id])
        if gone:
            rows.append(("bookmarks", "", name, "bookmark", f"odkazuje na neexistujici vizualy: {', '.join(gone)}", ""))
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

    table(("Kategorie", "Stranka", "ID / nazev", "Typ", "Nalez", "Akce"), rows, width=70)
    if not delete:
        print("\nJen vypis. Ke smazani pridej napr. --delete hidden,empty,groups,bookmarks --apply")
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
    s = sub.add_parser("cleanup", parents=[common, write], help="skryte, prazdne vizualy, skupiny, bookmarky")
    s.add_argument("--delete", help="kategorie ke smazani: hidden,empty,groups,bookmarks")
    s.set_defaults(fn=cmd_cleanup)

    a = p.parse_args(argv)
    for name in ("pages", "types", "ids", "apply"):
        if not hasattr(a, name):
            setattr(a, name, None)
    a.fn(Report(a.report), a)


if __name__ == "__main__":
    main()
