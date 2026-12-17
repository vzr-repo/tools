# pbip_cleaner

Batch fixes of Power BI reports saved as PBIP (PBIR format), without Power BI Desktop. Works alongside
[pbip_audit](../pbip_audit/README.en.md): the audit finds problems, the cleaner fixes them in batch. Pure Python 3.10+, no dependencies.

🇨🇿 [Česká verze](README.md)

| Command | What it does |
|---|---|
| `list` | Lists visuals: page, ID, type, fields per role, title, hidden / group / sync. `--csv` saves to CSV. |
| `fields` | Every model field the report uses (visuals, filters, bookmarks) and where. |
| `remap` | After renaming or moving a column, measure or table in the model, fixes references in visuals, sorting, conditional formatting, report, page and visual filters, bookmarks, and the DAX of report-level measures. |
| `layout` | Copies positions and sizes from a template page to other pages (slicer panel, header, logo). |
| `snap` | Snaps positions and sizes to a grid (default 8 px). |
| `theme-reset` | Removes hardcoded colors and fonts so the theme applies. Keeps field-bound formatting (series colors, conditional formatting). |
| `texts-export` / `texts-import` | Titles, subtitles and alt texts to CSV for editing in Excel, and back. |
| `sync-slicers` | Puts slicers on the same field across pages into one sync group. |
| `cleanup` | Finds hidden visuals no bookmark shows, visuals without fields, empty groups and pages, bookmarks with references to missing pages or visuals, unused custom visuals and unused report-level measures. Deletes them on request. |
| [`replace_visuals.py`](README_replace_visuals.md) | Replaces visuals from a template: slicer → list slicer, table ↔ matrix, format sync (standalone script configured in the file; Czech README). |

## Usage

```powershell
python cleaner.py list "C:\PowerBI\Sales\Sales.pbip"
python cleaner.py cleanup "C:\PowerBI\Sales\Sales.pbip"
python cleaner.py cleanup "C:\PowerBI\Sales\Sales.pbip" --delete hidden,empty --apply
```

- **Nothing is written without `--apply`.** Each command first prints what it would change.
- The report can be a `.pbip` file, a `*.Report` folder or a folder with one report. It must be saved in PBIR format (`definition\pages` folder).
- Close Power BI Desktop and commit or back up before writing. Afterwards check `git diff` and open the report.
- Limit the scope with `--pages` (page ID or name), `--types` (e.g. `tableEx slicer`) and `--ids`.
- Writes go through temporary files, so an error does not leave a half-done batch. Line endings are kept, so the diff shows only real changes. Deleted files move to `_pbip_cleaner_backup\<time>` next to the report.

## Commands in detail

**remap.** Use `--rename "Sales[Region]=Geo[Area]"`, repeatable, or `--map file.csv` with two columns `from;to`.
- Mappings use DAX syntax: `Table[Field]` for a column or measure, `Table` for a whole table. Write a field's target with the final table name.
- Entries the report does not use are reported as `POZOR` (warning).
- Report-level measures (`reportExtensions.json`) are updated too: table, name, DAX and stored references. Every changed expression is printed before / after. Strings, comments and variables stay. A reference without a table (`[Field]`) is renamed only for measures; if it could be a column, it stays and you get a `POZOR` line.
- Visual calculations refer to a field by the name shown in the visual. When a rename changes it, their expression is updated and printed before / after.
- A filter loses its reference to a table it no longer takes anything from.
- Hierarchies and hierarchy levels are renamed only through a table rename.
- `fields` shows which fields the report uses. pbip_audit finds references that no longer exist in the model.

**layout.** `--from PAGE`, plus `--to PAGE ...` (default: all other pages), pairs visuals by `--by`:
- `id` (default): same visual ID, typical for duplicated pages.
- `title`: type + title.
- `type`: type only; use it for one slicer or logo per page.
- `fields`: type + fields.

It copies `x`, `y`, `width`, `height` (and `z` with `--z`). If a pair is not unique, it skips the visual and says why.

**snap.** Aligns positions and sizes to `--grid` (default 8 px) and lists visuals that newly overlap (`POZOR`). Try a smaller grid then.

**theme-reset.** Removes literal colors (`#RRGGBB`) and font properties (`fontFamily`, `fontSize`, `textSize`).
- Theme colors, measure-driven conditional formatting and field-bound formatting stay.
- `--field-bound` removes field-bound formatting too, and `--page-format` also clears page backgrounds.
- `--what colors` or `--what fonts` limits the reset to one of the two.
- Buttons, shapes, text boxes and images are skipped, since their look is usually deliberate (menus, headers). Include them with `--types`, e.g. `--types actionButton`.

**texts-export / texts-import.** The CSV uses `;` and UTF-8 with BOM, so it opens correctly in Excel.
- Only cells that differ from the report are written. An empty cell deletes the text.
- `[dynamic]` marks a measure-driven text, which stays until you overwrite it.
- Title visibility is not changed. Line breaks inside a text stay.
- A CSV that Excel saved without UTF-8 is read too, with a warning, because such a save can lose some characters.

**sync-slicers.** Slicers on the same field (at least 2, `--min`) get one sync group.
- If one is already in a group, the others join it. Fields whose slicers are in different groups are skipped.
- Existing groups are never changed.
- After syncing, the selection is shared across pages, so check it in Desktop.

**cleanup.** Categories `hidden`, `empty`, `groups`, `bookmarks`, `pages`, `customvisuals`, `measures`; `--delete all` turns on all of them.
- Without `--delete` the command only lists findings.
- A hidden visual that a bookmark references, and a hidden slicer (it filters the page), are always kept. Only their count is printed, `--show-kept` lists them.
- `empty` skips text boxes, images, shapes, buttons, Q&A, smart narrative, paginated reports and scorecards. Custom visuals without fields are only listed, because some do not need any.
- `bookmarks`: a bookmark on a missing page is deleted together with its entry in `bookmarks.json`. In other bookmarks only the references to missing pages, visuals and groups are removed.
- `pages`: pages without a single visual and orphaned page folders. Kept: a page that a button, tooltip or bookmark leads to, a page with a background image, and the last page of the report. A page emptied by this very run is offered next time.
- `customvisuals`: AppSource visuals registered in `report.json` that no visual uses. Organizational ones are only listed.
- `measures`: report-level measures that no visual, filter, bookmark or other used report-level measure needs.
- Bookmarks that no button opens are not deleted: users may open them from the Bookmarks pane.

## Tests

```powershell
python -m pytest -q pbip_cleaner/tests
```
