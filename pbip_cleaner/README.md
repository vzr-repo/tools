# pbip_cleaner

Hromadné opravy Power BI reportů uložených jako PBIP (formát PBIR) bez Power BI Desktopu. Doplňuje
[pbip_audit](../pbip_audit/README.md): audit najde problémy, cleaner je opraví v dávce. Čistý Python 3.10+, bez dalších balíčků.

🇬🇧 [English version](README.en.md)

| Příkaz | Co dělá |
|---|---|
| `list` | Vypíše vizuály: stránka, ID, typ, pole v rolích, titulek, skryté / skupina / synchronizace. `--csv` uloží do CSV. |
| `fields` | Všechna pole modelu použitá v reportu (vizuály, filtry, bookmarky) a kde. |
| `remap` | Po přejmenování nebo přesunu sloupce, míry či tabulky v modelu opraví odkazy ve vizuálech, řazení, podmíněném formátování, filtrech reportu, stránek a vizuálů, v bookmarkách i v DAX měr uložených v reportu (report-level). |
| `layout` | Zkopíruje pozice a velikosti vizuálů ze vzorové stránky na ostatní (panel slicerů, hlavička, logo). |
| `snap` | Zarovná pozice a velikosti do mřížky (výchozí 8 px). |
| `theme-reset` | Odstraní napevno zadané barvy a písmo, aby vzhled řídil motiv. Formát vázaný na pole (barvy řad, podmíněné formátování) nechá. |
| `texts-export` / `texts-import` | Titulky, podtitulky a alternativní texty do CSV k úpravě v Excelu a zpět. |
| `sync-slicers` | Slicerům na stejném poli napříč stránkami nastaví společnou skupinu synchronizace. |
| `cleanup` | Najde skryté vizuály, které žádný bookmark neukazuje, vizuály bez polí, prázdné skupiny a stránky, bookmarky s odkazy na neexistující stránky nebo vizuály, nepoužité custom visuals a nepoužité míry reportu. Na požádání je smaže. |
| [`replace_visuals.py`](README_replace_visuals.md) | Výměna vizuálů podle šablony: slicer → list slicer, tabulka ↔ matice, sjednocení formátu (samostatný skript s konfigurací v souboru). |

## Použití

```powershell
python cleaner.py list "C:\PowerBI\Prodej\Prodej.pbip"
python cleaner.py cleanup "C:\PowerBI\Prodej\Prodej.pbip"
python cleaner.py cleanup "C:\PowerBI\Prodej\Prodej.pbip" --delete hidden,empty --apply
```

- **Bez `--apply` se nic nezapíše.** Každý příkaz nejdřív vypíše, co by změnil.
- Report zadáš jako `.pbip`, složku `*.Report` nebo složku s jedním reportem. Musí být uložený ve formátu PBIR (složka `definition\pages`).
- Před zápisem zavři Power BI Desktop a ulož stav do Gitu nebo zálohy. Po zápisu zkontroluj `git diff` a report otevři.
- Rozsah omezíš přes `--pages` (ID nebo název stránky), `--types` (např. `tableEx slicer`) a `--ids`.
- Zápis jde přes dočasné soubory, chyba nenechá dávku napůl. Konce řádků zůstanou jako v originálu, takže diff ukáže jen skutečné změny. Mazané soubory se přesunou do `_pbip_cleaner_backup\<čas>` vedle reportu.

## Příkazy podrobně

### remap – oprava polí po změně modelu

```powershell
python cleaner.py remap Prodej.pbip --rename "Sales[Region]=Geo[Area]" --rename "Sales=Prodej"
python cleaner.py remap Prodej.pbip --map mapovani.csv --apply
```

Mapování je v syntaxi DAX: `Tabulka[Pole]` pro sloupec nebo míru, `Tabulka` pro celou tabulku. Názvy s mezerami
můžeš psát i v uvozovkách (`'Dim Date'[Year]`). CSV má dva sloupce `from;to`. Cíl pole piš s konečným názvem
tabulky. Položky, které se v reportu nepoužívají, skript vypíše jako `POZOR` (překlep, nebo už přejmenováno).
`fields` ukáže, jaká pole report používá. Odkazy, které v modelu neexistují, najde pbip_audit.

**Míry uložené v reportu** (report-level, `reportExtensions.json`) se přepíší taky: tabulka, název, DAX i uložené odkazy.
Skript vypíše každý změněný výraz před a po. Texty v uvozovkách, komentáře a proměnné nechá být. Odkaz bez tabulky
(`[Pole]`) přepíše jen u měr; když může jít o sloupec, nechá ho a vypíše `POZOR`.

**Vizuální výpočty** se na pole odkazují názvem, který je vidět ve vizuálu. Když se přejmenováním změní, skript upraví i jejich
vzorec a vypíše ho před a po. Z filtrů zmizí odkaz na tabulku, ze které už filtr nic nebere.

Hierarchie a úrovně hierarchií se přejmenují jen se změnou tabulky. Vlastní popisky polí ve vizuálu (`displayName`) zůstávají.

### layout a snap – rozložení

```powershell
python cleaner.py layout Prodej.pbip --from "Přehled"
python cleaner.py snap Prodej.pbip --grid 8 --pages "Přehled" "Detail"
```

`layout` páruje vizuál na cílové stránce se vzorem podle `--by`:
- `id` (výchozí): stejné ID vizuálu, typicky na duplikovaných stránkách,
- `title`: typ + titulek,
- `type`: jen typ, hodí se pro jeden slicer nebo logo na stránku,
- `fields`: typ + pole.

Kopíruje `x`, `y`, `width`, `height`, s `--z` i pořadí vrstev. Když dvojice není jednoznačná, vizuál přeskočí a vypíše proč.

`snap` vypíše `POZOR` se seznamem vizuálů, které se po zarovnání nově překrývají. Pak zkus menší `--grid`.

### theme-reset – vzhled podle motivu

```powershell
python cleaner.py theme-reset Prodej.pbip --types tableEx pivotTable
```

Odstraní barvy zadané napevno (literál `#RRGGBB`) a písmo (`fontFamily`, `fontSize`, `textSize`). Barvy z motivu,
podmíněné formátování řízené mírou a formát vázaný na konkrétní pole nechá. `--field-bound` odstraní i ten,
`--page-format` i pozadí stránek, `--what colors` nebo `--what fonts` vybere jen jedno. Tlačítka, tvary, texty a
obrázky přeskočí, protože jejich vzhled bývá záměrný (menu, hlavičky). Zahrneš je přes `--types`, např. `--types actionButton`.

### texts-export / texts-import – titulky a alternativní texty

```powershell
python cleaner.py texts-export Prodej.pbip texty.csv
# uprav texty.csv v Excelu (oddělovač ;, UTF-8)
python cleaner.py texts-import Prodej.pbip texty.csv --apply
```

Mění se jen buňky, které se liší od reportu. Prázdná buňka text smaže. `[dynamic]` označuje text řízený mírou,
ten zůstane, dokud ho nepřepíšeš. Viditelnost titulku import nemění. Zalomení řádků v textu zůstanou.
CSV, které Excel uložil bez UTF-8, skript přečte taky a upozorní na to, protože některé znaky se při takovém uložení ztratí. Export vypíše, kolik vizuálů nemá alternativní
text (kontrola přístupnosti v pbip_audit).

### sync-slicers – synchronizace slicerů

Slicery se stejným polem (výchozí aspoň 2, `--min`) dostanou společnou skupinu synchronizace. Pokud už některý ve
skupině je, ostatní se k ní přidají. Slicery v různých skupinách skript přeskočí, protože to může být záměr.
Existující skupiny nemění. Po zápisu v Desktopu ověř výběr ve sliceru: po synchronizaci platí na všech stránkách stejný.

### cleanup – úklid

| Kategorie | Co najde | Smaže s `--delete` |
|---|---|---|
| `hidden` | skryté vizuály, které žádný bookmark neukazuje | ano |
| `empty` | vizuály bez polí (kromě textů, obrázků, tvarů, tlačítek, Q&A, Smart narrative, stránkovaného reportu a scorecardu) | ano |
| `empty` | custom visuals bez polí, některé je nepotřebují | jen vypíše |
| `groups` | skupiny bez vizuálů | ano |
| `bookmarks` | bookmarky na neexistující stránku | ano, včetně záznamu v `bookmarks.json` |
| `bookmarks` | odkazy na neexistující stránky, vizuály a skupiny uvnitř bookmarků | ano, bookmark zůstane a odkaz se odebere |
| `pages` | stránky bez jediného vizuálu a osiřelé složky stránek | ano, včetně záznamu v `pages.json` |
| `customvisuals` | custom visuals z AppSource, které žádný vizuál nepoužívá | ano, registrace v `report.json` |
| `customvisuals` | organizační custom visuals, které vypadají nepoužitě | jen vypíše |
| `measures` | míry uložené v reportu, které nepoužívá žádný vizuál, filtr, bookmark ani jiná použitá míra reportu | ano |

Skrytý vizuál, na který odkazuje bookmark, a skrytý slicer (filtruje stránku) zůstanou vždy. Vypíše se jen jejich počet, seznam ukáže `--show-kept`. Stejně tak prázdná stránka, na kterou vede tlačítko, tooltip nebo bookmark, stránka
s obrázkem na pozadí a poslední stránka reportu. `--delete all` zapne všechny kategorie. Bookmarky, na které nevede žádné
tlačítko, skript nemaže: uživatel je může otevírat z podokna Záložky. Stránka, kterou vyprázdní až tento běh, se nabídne při dalším.

## Testy

```powershell
python -m pytest -q pbip_cleaner/tests
```
