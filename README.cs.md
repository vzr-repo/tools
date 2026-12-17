# tools

Volně dostupné nástroje pro Power BI a práci s daty od [Jakuba Vozara](https://jakubvozar.cz). Licence MIT.

🇬🇧 [English version](README.md)

| Nástroj | Co dělá | Stažení |
|---|---|---|
| [pbip_audit](pbip_audit/README.md) | Audit libovolného Power BI projektu (PBIP) bez Power BI Desktopu: 79 kontrol modelu, reportu, kvality DAX, rychlosti, připravenosti pro AI/Copilot a zabezpečení na úrovni řádků (RLS), skóre AI 0–100, návrhy zjednodušení DAX, grafický HTML report, dokumentace modelu pro AI, porovnání před/po, glosář a výjimky klienta, baseline a exit kódy pro CI, hromadné opravy popisů, skrytých polí, složek a formátů v TMDL. Výstupy česky nebo anglicky (`--lang en`). Čistý Python 3.10+, bez dalších balíčků. | [pbip_audit.zip](https://github.com/vzr-repo/tools/releases/download/pbip-audit-latest/pbip_audit.zip) |
| [pbip_cleaner](pbip_cleaner/README.md) | Hromadné opravy PBIP reportů bez Power BI Desktopu, opravná polovina k pbip_audit: přejmenování a přesun polí po změně modelu (vizuály, filtry, bookmarky, DAX měr uložených v reportu), rozložení podle vzorové stránky, zarovnání do mřížky, návrat barev a písma k motivu, titulky a alternativní texty přes CSV, synchronizace slicerů, úklid skrytých a prázdných vizuálů, prázdných skupin a stránek, rozbitých odkazů v bookmarkách, nepoužitých custom visuals a měr reportu a výměna vizuálů podle šablony (slicer → list slicer, tabulka ↔ matice). Výchozí je náhled bez zápisu. Čistý Python 3.10+. | [pbip_cleaner.zip](https://github.com/vzr-repo/tools/releases/download/pbip-cleaner-latest/pbip_cleaner.zip) |

**Claude Code:** `/plugin marketplace add vzr-repo/tools` → `/plugin install pbip-audit@vzr-tools`.  
**Codex, Gemini CLI, GitHub Copilot, Cursor:** `npx skills add vzr-repo/tools`, nebo bez Node.js podle [návodu](pbip_audit/README.md).

Každý nástroj má vlastní složku a README. Zip ve sloupci Stažení se při každé změně sestaví automaticky a obsahuje
vždy poslední verzi.
