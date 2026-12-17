"""Shared core for batch tools over a PBIR report (Power BI Project): loading, selection, listing, safe writes.

    from pbir import Report, Batch
    r = Report("path/MyReport.pbip")       # or the *.Report folder, or a folder with exactly one *.Report
    for v in r.visuals: v.page.name, v.id, v.type, v.visual, v.doc.data
    b = Batch(r); b.save(v.doc); b.commit(apply=False)   # dry run unless apply=True

Writes keep the file's line endings and go through *.tmp files swapped in at the end, so a failed batch does not
leave half the files changed. Deleted folders and files are moved to <project>/_pbip_cleaner_backup/<time>/.
"""
from __future__ import annotations

import csv
import io
import json
import locale
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

# Visual types that legitimately have no data fields.
DECORATIVE = {"textbox", "image", "shape", "basicShape", "actionButton", "pageNavigator", "bookmarkNavigator"}
# Visual types that take their content from elsewhere than field wells (Q&A, smart narrative, paginated report, scorecard).
FIELDLESS = {"qnaVisual", "aiNarratives", "rdlVisual", "scorecard"}
SLICERS = {"slicer", "listSlicer", "textSlicer", "advancedSlicerVisual"}
FIELD_SELECTORS = ("metadata", "data")  # selectors that tie formatting to one field or data point
DYNAMIC = "[dynamic]"  # shown instead of a text property bound to a measure / expression


# ---------------------------------------------------------------- files
class JsonDoc:
    """A JSON file that remembers its line endings and whether it was changed."""

    def __init__(self, path: Path):
        self.path = path
        raw = path.read_bytes().decode("utf-8-sig")
        self.newline = "\r\n" if "\r\n" in raw else "\n"
        self.final_newline = raw.endswith("\n")  # Power BI Desktop writes visual.json without one
        self.data = json.loads(raw)
        self._original = json.dumps(self.data, sort_keys=True)

    @property
    def changed(self) -> bool:
        return json.dumps(self.data, sort_keys=True) != self._original

    def render(self) -> str:
        text = json.dumps(self.data, ensure_ascii=False, indent=2) + ("\n" if self.final_newline else "")
        return text.replace("\n", self.newline)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


# ---------------------------------------------------------------- report
@dataclass
class Page:
    id: str
    dir: Path
    doc: JsonDoc | None
    name: str


@dataclass
class Visual:
    page: Page
    id: str
    dir: Path
    doc: JsonDoc

    @property
    def data(self) -> dict:
        return self.doc.data

    @property
    def visual(self) -> dict:
        return self.doc.data.get("visual") or {}

    @property
    def is_group(self) -> bool:
        return "visualGroup" in self.doc.data

    @property
    def type(self) -> str:
        return "group" if self.is_group else self.visual.get("visualType", "?")

    @property
    def hidden(self) -> bool:
        return bool(self.doc.data.get("isHidden"))

    @property
    def parent(self) -> str:
        return self.doc.data.get("parentGroupName", "")

    @property
    def query_state(self) -> dict:
        return self.visual.get("query", {}).get("queryState") or {}

    @property
    def fields(self) -> str:
        return describe_fields(self.query_state)

    @property
    def title(self) -> str:
        if self.is_group:
            return self.doc.data["visualGroup"].get("displayName", "")
        value = text_prop(self.visual, "title", "text")
        return "" if value is None else value


def find_report(path: Path) -> Path:
    path = Path(path).expanduser().resolve()
    if path.is_file() and path.suffix.lower() == ".pbip":
        for art in read_json(path).get("artifacts", []):
            if "report" in art:
                return (path.parent / art["report"]["path"]).resolve()
        raise SystemExit(f"{path}: .pbip neodkazuje na report.")
    if path.is_dir() and path.name.lower().endswith(".report"):
        return path
    if path.is_dir():
        found = sorted(p for p in path.iterdir() if p.is_dir() and p.name.lower().endswith(".report"))
        if len(found) == 1:
            return found[0]
        if found:
            raise SystemExit(f"{path}: vic reportu ({', '.join(p.name for p in found)}), zadej primo slozku .Report.")
    raise SystemExit(f"{path}: nenasel jsem report (.pbip, slozku *.Report nebo slozku s jednim *.Report).")


class Report:
    def __init__(self, path):
        self.root = find_report(path)
        self.definition = self.root / "definition"
        self.pages_dir = self.definition / "pages"
        if not self.pages_dir.is_dir():
            raise SystemExit(f"{self.root}: chybi definition/pages. Uloz report ve formatu PBIR "
                             "(Power BI Desktop: Soubor > Moznosti > Funkce ve verzi Preview > PBIR).")
        order_file = self.pages_dir / "pages.json"
        order = read_json(order_file).get("pageOrder", []) if order_file.exists() else []
        position = {page_id: i for i, page_id in enumerate(order)}
        self.pages: list[Page] = []
        self.visuals: list[Visual] = []
        for d in (p for p in self.pages_dir.iterdir() if p.is_dir()):
            page_file = d / "page.json"
            doc = JsonDoc(page_file) if page_file.exists() else None
            # the ID is "name" in page.json: the folder may be renamed to something readable
            page_id = (doc.data.get("name") if doc else None) or d.name
            self.pages.append(Page(page_id, d, doc, (doc.data.get("displayName", "") if doc else "") or page_id))
        self.pages.sort(key=lambda p: (position.get(p.id, len(order)), p.id))
        for page in self.pages:
            d = page.dir
            for vf in sorted(d.glob("visuals/*/visual.json")):
                vdoc = JsonDoc(vf)
                self.visuals.append(Visual(page, vdoc.data.get("name", vf.parent.name), vf.parent, vdoc))
        self._bookmarks: list[JsonDoc] | None = None
        ext_file = self.definition / "reportExtensions.json"
        self.extensions: JsonDoc | None = JsonDoc(ext_file) if ext_file.exists() else None

    @property
    def bookmarks(self) -> list[JsonDoc]:
        if self._bookmarks is None:
            folder = self.definition / "bookmarks"
            self._bookmarks = [JsonDoc(p) for p in sorted(folder.glob("*.bookmark.json"))] if folder.is_dir() else []
        return self._bookmarks

    def report_measures(self) -> list[tuple[str, dict]]:
        """Measures stored in the report, not in the model: [(table, measure dict)]."""
        entities = (self.extensions.data.get("entities") or []) if self.extensions else []
        return [(e.get("name", ""), m) for e in entities for m in e.get("measures") or []]

    def other_docs(self) -> list[JsonDoc]:
        """report.json and page.json files (they hold report and page filters)."""
        docs = [p.doc for p in self.pages if p.doc]
        report_file = self.definition / "report.json"
        if report_file.exists():
            docs.insert(0, JsonDoc(report_file))
        return docs

    def page(self, key: str) -> Page:
        hits = [p for p in self.pages if key in (p.id, p.name) or key.lower() == p.name.lower()]
        if len(hits) != 1:
            raise SystemExit(f"Stranka '{key}' {'neexistuje' if not hits else 'neni jednoznacna'}. "
                             f"Stranky: {', '.join(p.name for p in self.pages)}")
        return hits[0]

    def select(self, pages=None, types=None, ids=None, groups=False) -> list[Visual]:
        page_ids = {self.page(p).id for p in pages} if pages else None
        out = []
        for v in self.visuals:
            if v.is_group and not groups:
                continue
            if page_ids is not None and v.page.id not in page_ids:
                continue
            if types and v.type not in types:
                continue
            if ids and v.id not in ids:
                continue
            out.append(v)
        if ids:
            missing = set(ids) - {v.id for v in out}
            if missing:
                raise SystemExit(f"Vizualy nenalezeny (nebo mimo vyber): {', '.join(sorted(missing))}")
        return out


# ---------------------------------------------------------------- writes
class Batch:
    def __init__(self, report: Report):
        self.report = report
        self.writes: dict[Path, JsonDoc] = {}
        self.deletes: list[Path] = []

    def save(self, doc: JsonDoc):
        if doc.changed:
            self.writes[doc.path] = doc

    def delete(self, path: Path):
        if any(path == d or d in path.parents for d in self.deletes):
            return  # already goes away with its folder
        self.deletes = [d for d in self.deletes if path not in d.parents] + [path]

    def commit(self, apply: bool) -> None:
        if not self.writes and not self.deletes:
            print("\nNeni co menit.")
            return
        if not apply:
            print(f"\nDry run: zadny soubor nebyl zmenen. K uprave: {len(self.writes)} souboru, "
                  f"ke smazani: {len(self.deletes)}. Zapis: pridej --apply (zavri predtim Power BI Desktop).")
            return
        temps = []
        try:
            for path, doc in self.writes.items():
                tmp = path.with_name(path.name + ".tmp")
                tmp.write_text(doc.render(), encoding="utf-8", newline="")
                temps.append((tmp, path))
        except Exception:
            for tmp, _ in temps:
                tmp.unlink(missing_ok=True)
            raise
        for tmp, path in temps:
            os.replace(tmp, path)
        backup = None
        if self.deletes:
            backup = self.report.root.parent / "_pbip_cleaner_backup" / time.strftime("%Y%m%d-%H%M%S")
            for path in self.deletes:
                dest = backup / path.relative_to(self.report.root)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(dest))
        print(f"\nUpraveno: {len(self.writes)} souboru, smazano: {len(self.deletes)}."
              + (f" Smazane je zalohovane v {backup}" if backup else ""))


# ---------------------------------------------------------------- helpers
def describe_fields(state: dict) -> str:
    parts = []
    for role, data in (state or {}).items():
        refs = [p.get("queryRef") or p.get("nativeQueryRef") or "?" for p in data.get("projections", [])]
        parts.append(f"{role}: {', '.join(refs)}")
    return " | ".join(parts)


def literal(text: str) -> dict:
    return {"expr": {"Literal": {"Value": "'" + text.replace("'", "''") + "'"}}}


def read_literal(value):
    """Text of a string literal property; DYNAMIC for an expression; None if missing."""
    if value is None:
        return None
    try:
        raw = value["expr"]["Literal"]["Value"]
    except (KeyError, TypeError):
        return DYNAMIC
    if isinstance(raw, str) and len(raw) >= 2 and raw[0] == raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    return str(raw)


def general_entry(part: dict, obj: str, create=False) -> dict | None:
    """The selector-less entry of an object (title, general …), where visual-wide settings live."""
    entries = part.get(obj)
    for entry in entries or []:
        if not entry.get("selector"):
            return entry
    if not create:
        return None
    entry = {"properties": {}}
    part.setdefault(obj, []).append(entry)
    return entry


def text_prop(visual: dict, obj: str, prop: str, part="visualContainerObjects"):
    entry = general_entry(visual.get(part, {}), obj)
    return read_literal((entry or {}).get("properties", {}).get(prop))


def set_text_prop(visual: dict, obj: str, prop: str, text: str, part="visualContainerObjects"):
    """Set a text literal; empty text removes the property."""
    container = visual.setdefault(part, {})
    if text:
        general_entry(container, obj, create=True).setdefault("properties", {})[prop] = literal(text)
    else:
        entry = general_entry(container, obj)
        if entry:
            entry.get("properties", {}).pop(prop, None)
    prune(visual)


def prune(visual: dict):
    """Drop formatting entries without properties and empty objects."""
    for part in ("objects", "visualContainerObjects"):
        objects = visual.get(part)
        if objects is None:
            continue
        for name in list(objects):
            objects[name] = [e for e in objects[name] if e.get("properties")]
            if not objects[name]:
                del objects[name]
        if not objects:
            del visual[part]


def is_field_bound(entry: dict) -> bool:
    selector = entry.get("selector") or {}
    return any(key in selector for key in FIELD_SELECTORS)


def table(header, rows, width=50):
    if not rows:
        print("(nic)")
        return
    widths = [min(max(len(str(r[i])) for r in [header, *rows]), width) for i in range(len(header))]
    for r in [header, *rows]:
        print("  ".join(str(v)[:width].ljust(w) for v, w in zip(r, widths)).rstrip())


def write_csv(path: Path, header, rows):
    """Semicolon + UTF-8 BOM: opens correctly in Excel with Czech and other comma-decimal locales."""
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(header)
        w.writerows(rows)


def read_csv(path: Path) -> list[dict]:
    """Rows of a CSV; line breaks inside quoted cells stay. Excel's plain "CSV" is ANSI, so that is accepted too."""
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError:
        encoding = locale.getpreferredencoding(False)
        if encoding.lower().replace("-", "") in ("utf8", "ascii", "ansi_x3.41968"):
            encoding = "cp1250"
        text = raw.decode(encoding, errors="replace")
        print(f"POZOR: {path} neni v UTF-8, ctu ho jako {encoding}. Zkontroluj diakritiku ve vypisu, "
              "nebo v Excelu uloz jako CSV UTF-8.")
    first = text.splitlines()[0] if text else ""
    delimiter = ";" if first.count(";") >= first.count(",") else ","
    return list(csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter))


# ---------------------------------------------------------------- field references
REF_RE = re.compile(r"^'?(?P<table>.+?)'?\[(?P<field>.+)\]$")


def parse_ref(text: str):
    """'Sales[Region]' -> ('Sales', 'Region'); "'Dim Date'" or 'Sales' -> ('Dim Date', None)."""
    text = text.strip()
    m = REF_RE.match(text)
    if m:
        return m["table"], m["field"]
    return text.strip("'"), None


def iter_refs(node, aliases=None, key=None):
    """Yield (kind, ref_dict, source_ref, alias_map) for every structured field reference.

    kind is the key the reference sits under (Column, Measure …). alias_map maps a query alias
    ('s' in filters with From: [{Name: s, Entity: Sales}]) to (from_entry, from_list)."""
    if isinstance(node, dict):
        if isinstance(node.get("From"), list):
            aliases = dict(aliases or {})
            for entry in node["From"]:
                if isinstance(entry, dict) and "Name" in entry and "Entity" in entry:
                    aliases[entry["Name"]] = (entry, node["From"])
        expr = node.get("Expression")
        if "Property" in node and isinstance(expr, dict) and isinstance(expr.get("SourceRef"), dict):
            yield key, node, expr["SourceRef"], aliases or {}
        for k, v in node.items():
            yield from iter_refs(v, aliases, k)
    elif isinstance(node, list):
        for v in node:
            yield from iter_refs(v, aliases, key)


def entity_of(source_ref: dict, aliases: dict) -> str | None:
    if "Entity" in source_ref:
        return source_ref["Entity"]
    hit = aliases.get(source_ref.get("Source"))
    return hit[0]["Entity"] if hit else None


# ---------------------------------------------------------------- DAX of report-level measures
DAX_TOKEN = re.compile(
    r"""(?P<skip>"(?:[^"]|"")*"|//[^\n]*|--[^\n]*|/\*.*?\*/)"""
    r"""|(?:(?P<quoted>'(?:[^']|'')+')|(?<![\w.])(?P<word>[^\W\d][\w.]*))?(?P<gap>\s*)\[(?P<field>(?:[^\]]|\]\])+)\]"""
    r"""|(?P<quoted_table>'(?:[^']|'')+')|(?<![\w.])(?P<bare>[^\W\d][\w.]*)(?P<call>\s*\()?""", re.S)
DAX_KEYWORDS = {"VAR", "RETURN", "IN", "NOT", "AND", "OR", "ASC", "DESC", "TRUE", "FALSE", "ORDER", "BY", "EVALUATE", "DEFINE", "MEASURE"}


def dax_table(name: str) -> str:
    """Table name as written in DAX: quotes unless it is a plain ASCII identifier."""
    plain = re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) and name.upper() not in DAX_KEYWORDS
    return name if plain else "'" + name.replace("'", "''") + "'"


def dax_refs(dax: str):
    """Yield (table or None, field) for every Table[Field] / [Field] outside strings and comments."""
    for m in DAX_TOKEN.finditer(dax):
        if m["field"]:
            word = m["word"] if m["word"] and m["word"].upper() not in DAX_KEYWORDS else None
            name = m["quoted"][1:-1].replace("''", "'") if m["quoted"] else word
            yield name, m["field"].replace("]]", "]")


def rewrite_dax(dax: str, tables: dict, fields: dict, measures: dict) -> str:
    """Rename references in a DAX expression; strings, comments, variables and functions stay. Like DAX, ignores letter case.

    tables {old: new}, fields {(table, field): (table, field)}, measures {name: new name} for references without a table."""
    tables = {k.casefold(): v for k, v in tables.items()}
    fields = {(t.casefold(), f.casefold()): v for (t, f), v in fields.items()}
    measures = {k.casefold(): v for k, v in measures.items()}
    variables = {v.casefold() for v in re.findall(r"\bVAR\s+([^\W\d]\w*)", dax, re.I)}

    def sub(m):
        if m["skip"]:
            return m[0]
        if m["field"]:
            field = m["field"].replace("]]", "]")
            keyword = m["word"] if m["word"] and m["word"].upper() in DAX_KEYWORDS else ""
            if (m["word"] and not keyword) or m["quoted"]:
                name = m["quoted"][1:-1].replace("''", "'") if m["quoted"] else m["word"]
                if (name.casefold(), field.casefold()) in fields:
                    nt, nf = fields[(name.casefold(), field.casefold())]
                elif name.casefold() in tables:
                    nt, nf = tables[name.casefold()], field
                else:
                    return m[0]
                return f"{dax_table(nt)}{m['gap']}[{nf.replace(']', ']]')}]"
            new = measures.get(field.casefold())
            return f"{keyword}{m['gap']}[{new.replace(']', ']]')}]" if new else m[0]
        if m["quoted_table"]:
            name = m["quoted_table"][1:-1].replace("''", "'")
            return dax_table(tables[name.casefold()]) if name.casefold() in tables else m[0]
        if m["call"] or m["bare"].casefold() in variables or m["bare"].casefold() not in tables:
            return m[0]
        return dax_table(tables[m["bare"].casefold()])

    return DAX_TOKEN.sub(sub, dax)
