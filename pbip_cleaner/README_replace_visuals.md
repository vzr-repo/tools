# Replace Visuals: hromadná výměna a sjednocení vizuálů v Power BI

`replace_visuals.py` v lokálním PBIP projektu převede vybrané vizuály podle jednoho hotového vzoru (šablony). Vzhled nastavíš jednou v Power BI Desktopu a skript ho přenese na zbytek reportu. Umí tři typické úlohy:

| Úloha | Příklad | `FIELDS` |
| --- | --- | --- |
| **Výměna za jiný typ se stejnými poli** | klasický slicer → List slicer | `"template"` |
| **Změna typu, pole zůstanou** | tabulka → matice, matice → tabulka | `"target"` + `ROLE_MAP` |
| **Sjednocení formátu** (jako kopírování formátu) | všechny sloupcové grafy podle jednoho | `"target"`, šablona stejného typu |

U každého reportu a každé nové šablony udělej nejdřív pilot na jednom až dvou vizuálech.

## 1. Připrav report a šablonu

- Potřebuješ Python 3 (bez dalších balíčků) a report v **PBIP s formátem PBIR**. Ve složce `.Report` musí existovat `definition\pages`. Samotný `.pbix` ani starší `report.json` skript nezpracuje.
- V Power BI Desktopu nastav jeden vizuál přesně tak, jak má výsledek vypadat. To je šablona. U sliceru vymaž testovací výběr. Ulož report a před zápisem skriptem zavři Desktop.
- Ulož si stav před změnou do Gitu nebo vytvoř kopii projektu. V Gitu zkontroluj `git status --short`, ať při kontrole či návratu nepřepíšeš jiné rozpracované úpravy.

## 2. Nastav konfiguraci nahoře v `replace_visuals.py`

| Nastavení | Co sem patří |
| --- | --- |
| `PROJECT`, `REPORT` | Složka projektu a v ní složka `.Report`. `Path.home()` je tvoje profilová složka (`C:\Users\<uživatel>`), takže cesty fungují na každém počítači se stejně synchronizovanou složkou. |
| `TEMPLATE` | `visual.json` šablony. Odtud se bere typ vizuálu a formátování. |
| `SOURCE_TYPES` | Typy vizuálů, které se v dávce mění, např. `["slicer"]`, `["tableEx"]`. Přesné názvy typů ukáže `--list all`. |
| `FIELDS` | `"template"` = pole ze šablony, mění se jen cíle se stejnými poli jako `REFERENCE`. `"target"` = každý cíl si nechá svá pole. |
| `REFERENCE` | Jen pro `"template"`: vizuál se správnými poli v původním typu (nebo jeho záloha). `None` = porovnat pole přímo se šablonou. |
| `ROLE_MAP` | Jen pro `"target"` při změně typu: do které role šablony se přesunou pole cíle (viz recepty). |
| `KEEP_FIELD_FORMAT` | Jen pro `"target"`: `True` = cíl si nechá formátování vázané na svá pole (šířky sloupců, podmíněné formátování, barvy konkrétních řad). `False` = vše podle šablony. |
| `KEEP_FROM_TARGET` | Obsah, který šablona nepřepíše. Výchozí: text titulku a podtitulku, alternativní text a výběr ve sliceru. |
| `TARGET_IDS` | ID vizuálů v této dávce. Nejjednodušeji z `--list` (krok 3). |
| `APPLY` | `False` (výchozí) = náhled bez zápisu. `True` = zápis. Po dávce vrať na `False`. |

### Recepty

**Slicer → List slicer** (stejná pole, vše ze šablony):
```python
SOURCE_TYPES = ["slicer"]
FIELDS = "template"
REFERENCE = Path(r"C:\PowerBI\Zalohy\classic_slicer_visual.json")
ROLE_MAP = {}
```

**Tabulka → matice** (každá tabulka si nechá svá pole; sloupce půjdou do řádků, míry do hodnot):
```python
SOURCE_TYPES = ["tableEx"]
FIELDS = "target"
ROLE_MAP = {"Values": {"Column": "Rows", "HierarchyLevel": "Rows", "*": "Values"}}
```
Šablona je hotová matice. Ve výsledku zkontroluj pořadí polí v `Rows`: odpovídá pořadí sloupců v původní tabulce.

**Matice → tabulka**:
```python
SOURCE_TYPES = ["pivotTable"]
FIELDS = "target"
ROLE_MAP = {"Rows": "Values", "Columns": "Values"}
```

**Sjednocení formátu grafů** (šablona je stejný typ jako cíle):
```python
SOURCE_TYPES = ["clusteredColumnChart"]
FIELDS = "target"
ROLE_MAP = {}
```

Názvy rolí (`Values`, `Rows`, `Category`, `Y`…) uvidíš ve sloupci `Pole` ve výpisu `--list`. Když se mění typ a role cíle šablona nezná, skript dávku zastaví a vypíše role, které šablona má.

## 3. Najdi cíle

```powershell
python .\replace_visuals.py --list
```

`--list` jen čte, na `APPLY` nezáleží. Vypíše vizuály typů ze `SOURCE_TYPES` a typu šablony v pořadí stránek jako v Power BI. `--list all` vypíše všechny vizuály v reportu, hodí se k zjištění typů a rolí.

```text
Rezim: tableEx -> pivotTable, pole z cile

Stranka   Page ID  Visual ID  Typ         Pole                                  Titulek          Stav
Overview  pg1      MX_TPL     pivotTable  Rows: X.x | Columns: X.y | Values: X.m Matrix template  SABLONA
Detail    pg2      TB_1       tableEx     Values: Sales.Region, Sales.Revenue    Sales by region  CIL
```

- `CIL` = patří do dávky.
- `jina pole` = správný typ, ale jiná pole než `REFERENCE` (jen u `FIELDS = "template"`).
- `uz prevedeno` = už je typu šablony.
- `SABLONA` = vizuál z `TEMPLATE`.

Na konci je řádek `TARGET_IDS = [...]` se všemi cíli. Zkopíruj ho do skriptu a pro pilot nech jen jedno až dvě ID. Soubor vizuálu je vždy `definition\pages\<Page ID>\visuals\<Visual ID>\visual.json`. Titulek k identifikaci nestačí, rozhoduje ID a sloupec `Pole`.

## 4. Náhled, pilot, zbytek

V PowerShellu ve složce se skriptem:

```powershell
python .\replace_visuals.py
```

Pokud `python` není rozpoznán, zkus `py .\replace_visuals.py`.

1. S `APPLY = False` ověř, že výpis obsahuje správné stránky a ID, např. `tableEx -> pivotTable`. U `FIELDS = "target"` je pod každým cílem řádek `pole:` s výsledným rozdělením do rolí. `POZOR` znamená, že se mění typ a `ROLE_MAP` je prázdný. Na konci je `Dry run: zadny soubor nebyl zmenen.`
2. Pro pilot vyber jeden až dva cíle. Zavři Power BI Desktop, nastav `APPLY = True` a spusť znovu. Čekej `Upraveno: 2, preskoceno: 0`.
3. V repozitáři reportu spusť `git diff --name-only` a `git diff`. Skript smí změnit jen očekávané `visual.json` a zachovat `name` a `position`.
4. Otevři `.pbip` a ověř vzhled, data, filtrování ostatních vizuálů, synchronizaci slicerů a bookmarky. Teprve potom zpracuj zbytek.

## 5. Co se přebírá a co zůstává

**Ze šablony:** typ vizuálu a jeho obecné formátování (`objects`, `visualContainerObjects`) a ostatní nastavení bloku `visual`. U `FIELDS = "template"` i pole a řazení.

**Z cíle zůstává:**
- soubor, ID (`name`), pozice, velikost a vše mimo blok `visual`, včetně `filterConfig`,
- `syncGroup` (synchronizace slicerů); skupinu ze šablony skript nepřebírá,
- obsah z `KEEP_FROM_TARGET`: text titulku a podtitulku, alternativní text, výběr ve sliceru,
- u `FIELDS = "target"` pole, řazení a (s `KEEP_FIELD_FORMAT = True`) formátování vázané na jeho pole.

**Proč běžné kopírování formátu v PBIP často nefunguje a jak to skript řeší:**
- Část formátování je vázaná na konkrétní pole: šířky sloupců, podmíněné formátování a barvy řad mají selektor `metadata` s `Tabulka.Sloupec`. Na jiném vizuálu nic nedělají. Skript ze šablony bere jen obecné formátování a cíli nechá formátování jeho vlastních polí.
- S formátem se přenese i obsah, typicky text titulku nebo výběr ve sliceru. Ten skript nepřepíše (`KEEP_FROM_TARGET`).
- Tabulka, matice a grafy mají pole v různých rolích. `ROLE_MAP` je přesune.

**Není zaručeno:** funkční interakce a uložený stav bookmarků po změně typu. Stejné ID ponechává odkazy na vizuál, ale nemigruje jeho stav. Skript neověřuje kompatibilitu zachovaného `filterConfig` ani výběru sliceru s novým typem. Neupravuje datový model a nic nepublikuje.

## Když se něco nepovede

| Příznak | Co zkontrolovat |
| --- | --- |
| ID chybí nebo není jednoznačné | Ověř `REPORT`, spusť znovu `--list` a zkontroluj dvojici `Page ID` + `Visual ID`. Skript hledá podle `Visual ID` a při duplicitě zastaví. |
| `typ … neni v SOURCE_TYPES` | ID patří vizuálu jiného typu. Oprav `TARGET_IDS` nebo `SOURCE_TYPES`. |
| `ma jina pole nez REFERENCE` | Cíl má jiná pole. Pro jiná pole udělej samostatnou dávku s vlastní šablonou a referencí. Porovnání je přesné, kontrolu neobcházej naslepo. |
| `role '…' sablona nezna` | Mění se typ a pole cíle jsou v roli, kterou šablona nemá. Doplň `ROLE_MAP`. |
| `neodpovida ID nebo $schema sablony` | Šablona a cíl jsou uložené jinou verzí formátu. Otevři a ulož report v aktuálním Power BI Desktopu. |
| `REFERENCE je typ …` | Referenční vizuál už byl převeden. Nastav `REFERENCE` na zálohu původního JSONu. Převedená ID v `TARGET_IDS` nevadí, skript je přeskočí. |
| Zápis skončil chybou nebo report nefunguje | Skript nejdřív zapíše všechny změny do dočasných `.tmp` souborů a teprve potom je prohodí s originály, takže chyba při zápisu nenechá dávku napůl. Konce řádků zůstávají jako v originálu, diff ukáže jen skutečné změny. Pokud report nefunguje, obnov z commitu nebo zálohy jen dotčené `visual.json`. |

Pokud potřebuješ vrátit konkrétní soubor, v kořeni repozitáře nejdřív zkontroluj jeho diff. Pak můžeš použít `git restore --source=<commit-pred-zmenou> -- "<cesta-k-visual.json-v-repozitari>"`. Příkaz přepíše lokální obsah vybraného souboru, včetně jiných neuložených změn v něm.
