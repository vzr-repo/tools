# tools

Free tools for Power BI and data work by [Jakub Vozar](https://jakubvozar.cz). MIT licence.

🇨🇿 [Česká verze](README.cs.md)

| Tool | What it does | Download |
|---|---|---|
| [pbip_audit](pbip_audit/README.en.md) | Audit any Power BI project (PBIP) without Power BI Desktop: 79 checks of the model, report, DAX quality, performance, AI/Copilot readiness and row-level security, AI readiness score 0–100, DAX simplification proposals, graphical HTML report, model documentation for LLMs, before/after comparison, client glossary and exceptions, baseline and exit codes for CI, bulk fixes of descriptions, hidden fields, display folders and formats in TMDL. Output in English (`--lang en`) or Czech. Pure Python 3.10+, no dependencies. | [pbip_audit.zip](https://github.com/vzr-repo/tools/releases/download/pbip-audit-latest/pbip_audit.zip) |
| [pbip_cleaner](pbip_cleaner/README.en.md) | Batch fixes of PBIP reports without Power BI Desktop, the fixing half to pbip_audit: rename or move fields after model changes (visuals, filters, bookmarks, DAX of report-level measures), copy layout from a template page, snap to grid, reset hardcoded colors and fonts to the theme, titles and alt texts via CSV, slicer sync groups, cleanup of hidden and empty visuals, empty groups and pages, broken bookmark references, unused custom visuals and report-level measures, and replacing visuals from a template (slicer → list slicer, table ↔ matrix). Dry run by default. Pure Python 3.10+. | [pbip_cleaner.zip](https://github.com/vzr-repo/tools/releases/download/pbip-cleaner-latest/pbip_cleaner.zip) |

**Claude Code:** `/plugin marketplace add vzr-repo/tools` → `/plugin install pbip-audit@vzr-tools`.  
**Codex, Gemini CLI, GitHub Copilot, Cursor:** `npx skills add vzr-repo/tools`, or without Node.js see the [guide](pbip_audit/README.en.md).

Each tool lives in its own folder with its own README. The zip in the Download column is rebuilt automatically on
every change and always holds the latest version.
