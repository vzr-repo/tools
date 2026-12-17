"""Optimalizační kontroly (P…): místa, kde se násobí práce dotazu, plus příbuzné kontroly správnosti.

O rychlosti často nerozhoduje velikost faktu, ale kolikrát se výraz vyhodnotí:
    počet buněk vizuálu × počet iterovaných řádků × cena vnitřního výrazu
Kontroly hledají místa, kde se tyhle tři věci násobí. Jsou statické – neznají data ani skutečné časy, takže nález je
kandidát k měření (DAX Studio, Server Timings), ne důkaz, že je report pomalý.

Správnost je oddělená od rychlosti: D14 (iterátor nad hotovou proměnnou), M25–M27 (Power Query) a D15/D16 jsou v oblastech
dax a model, oblast „vykon“ obsahuje jen rychlost. Prahy jdou změnit v --nastaveni klíčem „prahy“ (viz PRAHY).

dotazy_dax(p) vygeneruje soubor runtime_checks_<nazev>.dax – dotazy nad daty, které si spustíš sám v DAX Studiu.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

import dax as daxlib
from jazyk import L, LDict
from kontroly import SYSTEMOVE, Nalez, _faktove, kontrola, nastaveni
from pbip import Projekt, _jmeno, _najdi_pole, _rozdel_odkaz

ITERATORY_X = {"SUMX", "AVERAGEX", "MINX", "MAXX", "COUNTX", "COUNTAX", "RANKX", "CONCATENATEX", "PRODUCTX", "MEDIANX"}
RUSI_FILTR = {"REMOVEFILTERS", "ALL", "ALLNOBLANKROW"}
KARTY = {"card", "cardVisual", "multiRowCard", "kpi", "gauge"}
POMALE = ("D14", "P01", "P02", "P03", "P09")            # míry s těmito nálezy hledá P11 ve vizuálech
PRAHY = {"calculate": 4,      # od kolika CALCULATE (i se závislostmi) je míra „drahá“
         "opakovani": 3,      # kolikrát se musí opakovat filtr / proměnná / dotaz
         "hloubka": 7,        # delší řetěz závislostí měr se hlásí
         "vizualy": 15,       # datových vizuálů na stránce (R06)
         "objekty": 40}       # všech objektů na stránce (R15)
PRAHY_EN = {"repeat": "opakovani", "depth": "hloubka", "visuals": "vizualy", "objects": "objekty"}

DOPORUCENI = LDict({
    "D14": ("Výraz počítej uvnitř iterátoru (VAR se vyhodnotí jednou, kde je napsaná, ne pro každý řádek). Je-li násobení počtem řádků "
            "záměr, napiš ho jako proměnná * COUNTROWS ( … ). Častý projev: proměnná závisí na SELECTEDVALUE iterovaného sloupce, "
            "v součtu je prázdná a celkový součet pak chybí.",
            "Calculate the expression inside the iterator (a VAR is evaluated once, where it is written, not per row). If multiplying by the "
            "row count is intended, write it as variable * COUNTROWS ( … ). A common symptom: the variable depends on SELECTEDVALUE of the "
            "iterated column, is blank in the total and the grand total is then missing."),
    "D16": ("Seznam patří do dat: příznak nebo skupina v dimenzi (mapovací tabulka). Jinak se při změně zapomene upravit některá z měr.",
            "The list belongs in the data: a flag or group in the dimension (mapping table). Otherwise one of the measures gets forgotten when it changes."),
    "M25": ("Rozděl dotazy na staging (načtení) a finální (spojení), aby žádný neodkazoval zpět na sebe.",
            "Split the queries into staging (load) and final (merge) ones so that none refers back to itself."),
    "M26": ("Počítaná tabulka vzniká až po načtení dat, Power Query ji nevidí. Odkaž na její zdroj, nebo výpočet udělej celý v DAX.",
            "A calculated table is created after the data load, Power Query can't see it. Refer to its source, or do the whole calculation in DAX."),
    "M27": ("Pořadí řádků není po Combine / Sort zaručené, takže se může zachovat jiný řádek, než čekáš. Obal seřazenou tabulku do "
            "Table.Buffer (pozor na paměť), nebo vyber řádek přes Table.Group.",
            "Row order isn't guaranteed after Combine / Sort, so a different row than expected may be kept. Wrap the sorted table in "
            "Table.Buffer (mind the memory), or pick the row with Table.Group."),
    "P01": ("Vyber jen existující entity, každé zjisti stav jednou (ADDCOLUMNS), klasifikuj z hotových sloupců a nakonec filtruj podle toho, "
            "co je vidět ve vizuálu.",
            "Take only existing entities, get each one's state once (ADDCOLUMNS), classify from the ready columns and filter by what is "
            "visible in the visual at the end."),
    "P02": ("Zjisti, kolik řádků se iteruje (malá stabilní množina jako měsíce nevadí, zákazníci nebo doklady ano). Pak míru spočítej "
            "jednou do proměnné nebo sloupce ADDCOLUMNS. Ověř v DAX Studiu (Server Timings).",
            "Find out how many rows are iterated (a small stable set such as months is fine, customers or documents are not). Then evaluate "
            "the measure once into a variable or an ADDCOLUMNS column. Verify in DAX Studio (Server Timings)."),
    "P03": ("Počet vyhodnocení je součin obou množin. Nahraď vnoření jedním průchodem přes existující kombinace (SUMMARIZE nad faktem).",
            "The number of evaluations is the product of both sets. Replace the nesting with one pass over existing combinations (SUMMARIZE over the fact)."),
    "P04": ("Přesuň VAR do větve, která ji potřebuje – v ostatních větvích se pak nemusí počítat. Na kartách je dopad malý.",
            "Move the VAR into the branch that needs it – the other branches then don't have to evaluate it. On cards the impact is small."),
    "P05": ("Společné filtry dej do jednoho vnějšího CALCULATE nebo do samostatné míry. Jde hlavně o čitelnost, engine podobné dotazy často spojí.",
            "Put the shared filters into one outer CALCULATE or a separate measure. This is mostly about readability, the engine often merges such queries."),
    "P06": ("Udělej z výrazu samostatnou míru – opraví se na jednom místě.", "Turn the expression into a separate measure – fix it in one place."),
    "P07": ("Míra, která nikdy není prázdná, donutí vizuál spočítat a ukázat i kombinace bez dat. Nech prázdno a nulu řeš formátem, pokud ji "
            "uživatel potřebuje. Na kartě jde často o záměr.",
            "A measure that is never blank forces the visual to calculate and show combinations without data. Leave it blank and show zero via "
            "the format if users need it. On a card it is often intentional."),
    "P08": ("Jen informace: dlouhý řetěz měr se hůř ladí a skrývá, kolik práce se opravdu dělá.",
            "Information only: a long chain of measures is hard to debug and hides how much work is really done."),
    "P09": ("Práce roste zhruba s druhou mocninou počtu položek. Pro Top N použij filtr Top N přímo na vizuálu, nebo pořadí předpočítej, když nezávisí na slicerech.",
            "The work grows roughly with the square of the number of items. For a Top N use the visual's Top N filter, or precompute the rank if it doesn't depend on slicers."),
    "P10": ("Zvaž staging (dataflow, pohled ve zdroji) – dotaz se může při refreshi číst víckrát. Často je to v pořádku.",
            "Consider staging (dataflow, a view in the source) – the query may be read several times during refresh. Often it's fine."),
    "P11": ("Tady začni: uživatel na tenhle vizuál opravdu čeká. Změř ho (Performance analyzer → DAX Studio, Clear cache then run) a oprav uvedené míry.",
            "Start here: users actually wait for this visual. Measure it (Performance analyzer → DAX Studio, Clear cache then run) and fix the listed measures."),
    "P12": ("Míra se počítá pro každou kombinaci řádků a sloupců. Ověř jejich počet a využití dimenzí (soubor runtime_checks, dotaz Q01).",
            "The measure is evaluated for every combination of rows and columns. Check their number and the dimension usage (runtime_checks file, query Q01)."),
    "P13": ("Vypni „Zobrazit položky bez dat“, pokud nemá důvod – vizuál pak počítá jen existující kombinace.",
            "Turn off \"Show items with no data\" unless there is a reason – the visual then calculates only existing combinations."),
    "P14": ("Filtr přes míru se vyhodnotí pro každou položku vizuálu navíc. Když výsledek nezávisí na slicerech, nahraď ho sloupcem s příznakem.",
            "A filter on a measure is evaluated for every item of the visual on top of it. If the result doesn't depend on slicers, replace it with a flag column."),
    "R15": ("Sluč navigaci do jednoho prvku, zbytečné texty a tvary dej do pozadí stránky.",
            "Merge the navigation into one element and move needless texts and shapes to the page background."),
})


def prahy(p: Projekt) -> dict:
    """PRAHY přepsané z --nastaveni: {"prahy": {"calculate": 6}} / {"thresholds": {"visuals": 20}}."""
    vlastni = nastaveni(p).get("prahy", {})
    return PRAHY | {PRAHY_EN.get(k, k): int(h) for k, h in vlastni.items() if not k.startswith("_")}


# ------------------------------------------------------------------ rozbor modelu (společný pro všechny kontroly)
class Rozbor:
    """Míry podle názvu (DAX nerozlišuje velikost písmen), jejich závislosti, „cena“ a použití ve vizuálech."""

    def __init__(self, p: Projekt):
        self.miry = {m.nazev.casefold(): m for m in p.miry}
        self.tabulky = {t.nazev.casefold(): t for t in p.tabulky}
        self.fakta = {t.casefold() for t in _faktove(p)}
        self._vaha: dict[str, tuple[int, int]] = {}
        self._vlastni = {k: {s.casefold() for s in re.findall(r'"([^"]+)"', m.dax)} for k, m in self.miry.items()}
        self._refs = {k: self.odkazy(k, m.dax) for k, m in self.miry.items()}
        # vizuály: míry přímo použité (i ve filtrech, titulku a podmíněném formátování) a všechno, na čem závisí
        self.vizualy, self.pouziti = [], defaultdict(set)
        z_reportu = self._pres_miry_reportu(p)
        for v in p.vizualy:
            pole = {n.casefold() for _, n in v.pole(bez_selektoru=True)}
            prime = {n for n in pole if n in self.miry}.union(*(z_reportu[n] for n in pole if n in z_reportu))
            vse = self.uzaver(prime)
            self.vizualy.append((v, prime, vse))
            for x in vse:
                self.pouziti[x].add(v.typ)

    def _pres_miry_reportu(self, p: Projekt) -> dict[str, set[str]]:
        """Míra reportu (report-level) -> míry modelu, které počítá, i přes jiné míry reportu."""
        dax = {m.nazev.casefold(): m.dax for m in p.miry_reportu}
        out = {}
        for n in dax:
            hotovo, fronta, cile = {n}, [n], set()
            while fronta:
                sl, hole = daxlib.odkazy(dax[fronta.pop()])
                refs = {x.casefold() for x in hole + [c for _, c in sl]}
                cile |= {x for x in refs if x in self.miry}
                fronta += [x for x in refs if x in dax and x not in hotovo]
                hotovo |= refs
            out[n] = cile
        return out

    def odkazy(self, mira: str, text: str) -> set[str]:
        """Míry, na které odkazuje `text` z míry `mira` (bez sloupců pojmenovaných v ADDCOLUMNS apod.)."""
        sl, hole = daxlib.odkazy(text)
        return {x.casefold() for x in hole + [c for _, c in sl]
                if x.casefold() in self.miry and x.casefold() not in self._vlastni[mira]}

    def uzaver(self, start) -> set[str]:
        hotovo, fronta = set(start), list(start)
        while fronta:
            nove = self._refs[fronta.pop()] - hotovo
            hotovo |= nove
            fronta += nove
        return hotovo

    def vaha(self, n: str, cesta: tuple = ()) -> tuple[int, int]:
        """(počet CALCULATE v míře a jejích závislostech, délka řetězu měr). Cyklus se počítá jako 0 (hlásí ho M22)."""
        if n in cesta:
            return 0, 0
        if n not in self._vaha:
            pocet = len(daxlib.volani(self.miry[n].dax, {"CALCULATE", "CALCULATETABLE"}))
            hloubka = 0
            for x in sorted(self._refs[n]):
                c, h = self.vaha(x, cesta + (n,))
                pocet += c
                hloubka = max(hloubka, h)
            self._vaha[n] = pocet, hloubka + 1
        return self._vaha[n]

    def tabulky_v(self, text: str) -> set[str]:
        """Tabulky modelu, které se v textu objeví (sloupcem i samotným názvem) – malými písmeny."""
        out = {t.casefold() for t, _ in daxlib.odkazy(text)[0]}
        m = daxlib.maska(text)
        for r in re.finditer(r"'_+'|(?<![\w.'\[\"])[^\W\d][\w.]*(?!\s*\(|[\w.])", m):
            out.add(_jmeno(text[r.start():r.end()]).casefold())
        return out & set(self.tabulky)

    def directquery(self, mira: str) -> bool:
        return any(self.tabulky[t].rezim == "directQuery" for x in self.uzaver({mira}) for t in self.tabulky_v(self.miry[x].dax))


def rozbor(p: Projekt) -> Rozbor:
    if not hasattr(p, "_rozbor"):
        p._rozbor = Rozbor(p)
    return p._rozbor


def _nalez(kod, uroven, oblast, objekt, popis, priorita=1, **k) -> Nalez:
    return Nalez(kod, uroven, oblast, objekt, popis, DOPORUCENI[kod], priorita=priorita, **k)


def _promenna(promenne, text: str, pozice: int):
    """VAR, na kterou holý název v místě `pozice` odkazuje (poslední deklarace před ním)."""
    n = text.strip().casefold()
    return next((x for x in reversed(promenne) if x.nazev.casefold() == n and x.konec <= pozice), None)


def _v_jedne_podmince(podminky, pr, uziti) -> bool:
    return any(v.zacatek >= pr.konec and all(v.zacatek < u < v.konec for u in uziti) and
               not all(any(od <= u < do for u in uziti) for od, do in v.rozsahy[1:]) for v in podminky)


def _konecna_uziti(mk: str, promenne, uziti: list[int]) -> list[int]:
    """Použití uvnitř jiné VAR nahradí místy, kde se používá ta VAR (VAR a = …, VAR b = a + 1, RETURN IF ( x, 1, b ) -> větev IF)."""
    hotovo, fronta, out = set(), list(uziti), []
    while fronta:
        u = fronta.pop()
        obal = next((x for x in promenne if x.zacatek <= u < x.konec), None)
        if not obal:
            out.append(u)
        elif obal.deklarace not in hotovo:
            hotovo.add(obal.deklarace)
            fronta += [x.start() for x in re.finditer(rf"(?<![\w.\[]){re.escape(obal.nazev)}(?![\w.])", mk, re.I) if x.start() >= obal.konec]
    return out


# ------------------------------------------------------------------ DAX jedné míry
@kontrola
def vykon_mer(p: Projekt):
    if not p.miry:
        return []
    r, mez, out = rozbor(p), prahy(p), []
    pouziva_report = any(prime for _, prime, _ in r.vizualy)
    for klic, m in r.miry.items():
        if not m.dax.strip():
            continue
        dax, kde = m.dax, f"{m.tabulka}{m.plny}"
        promenne, typy = daxlib.promenne(dax), r.pouziti.get(klic, set())
        jen_karty = bool(typy) and typy <= KARTY
        mimo = pouziva_report and not typy                                      # žádný vizuál ji nepoužívá ani nepřímo
        nalezy = []

        def add(kod, popis, uroven="varovani", priorita=1, oblast="vykon"):
            if oblast == "vykon" and (mimo or (jen_karty and kod in ("P04", "P07"))):
                uroven = "info"
            nalezy.append(_nalez(kod, uroven, oblast, kde, popis, priorita, mimo_vizual=mimo and oblast == "vykon"))

        iteratory = [v for v in daxlib.volani(dax, ITERATORY_X) if len(v.argumenty) >= 2]
        for v in iteratory:
            mnozina, telo_od, telo_do = v.argumenty[0], v.rozsahy[1][0], v.konec - 1
            telo = dax[telo_od:telo_do]
            zdroj = _promenna(promenne, mnozina, v.zacatek)
            zdroj = dax[zdroj.zacatek:zdroj.konec] if zdroj else mnozina
            nad = daxlib.na_radek(mnozina, 60)
            uvnitr = [x for x in iteratory if telo_od <= x.zacatek < telo_do]

            # D14 celý výraz iterátoru je proměnná spočítaná mimo něj
            pr = _promenna(promenne, v.argumenty[1], v.zacatek) if v.nazev not in ("RANKX", "CONCATENATEX") else None
            if pr:
                nasobi = v.nazev in ("SUMX", "PRODUCTX")
                dopad = {"SUMX": L("vrací její hodnotu × počet řádků", "returns its value × the number of rows"),
                         "PRODUCTX": L("vrací její hodnotu umocněnou na počet řádků", "returns its value to the power of the number of rows"),
                         "COUNTX": L("vrací jen počet řádků", "returns just the number of rows"),
                         "COUNTAX": L("vrací jen počet řádků", "returns just the number of rows")}.get(
                             v.nazev, L("vrací jen její hodnotu, iterace nic nedělá", "returns just its value, the iteration does nothing"))
                add("D14", L(f"{v.nazev} nad {nad} iteruje hotovou proměnnou {pr.nazev} – {dopad.cs}.",
                             f"{v.nazev} over {nad} iterates the ready-made variable {pr.nazev} – {dopad.en}."),
                    "chyba" if nasobi else "varovani", 0, "dax")

            # P09 pořadí nad množinou se zrušeným filtrem
            poradi = v.nazev == "RANKX" and bool(daxlib.volani(zdroj, RUSI_FILTR | {"ALLSELECTED"}))
            if poradi:
                add("P09", L(f"RANKX pro každý řádek vizuálu znovu prochází všechny položky: {daxlib.na_radek(zdroj)}.",
                             f"RANKX goes through all items again for every row of the visual: {daxlib.na_radek(zdroj)}."))

            # P01 vnitřní CALCULATETABLE ruší filtr z iterace a výsledek se iteruje dál
            iterovane = r.tabulky_v(zdroj)
            for c in daxlib.volani(dax, {"CALCULATETABLE"}) if uvnitr else []:
                if not telo_od <= c.zacatek < telo_do:
                    continue
                zrusene, ostatni = set(), []
                for arg in c.argumenty[1:]:
                    rusi = next((x for f in RUSI_FILTR if (x := daxlib.jedine_volani(arg, f))), None)
                    if not rusi:
                        ostatni.append(arg)
                    elif rusi.argumenty:
                        zrusene |= r.tabulky_v(" , ".join(rusi.argumenty)) & iterovane
                    else:
                        zrusene |= iterovane                                    # REMOVEFILTERS () ruší všechno
                if zrusene and not any(r.tabulky_v(x) & zrusene for x in ostatni):
                    t = ", ".join(sorted(r.tabulky[x].nazev for x in zrusene))
                    add("P01", L(f"{v.nazev} iteruje {t}, ale vnitřní CALCULATETABLE ten filtr ruší a výsledek se prochází znovu v každém kroku.",
                                 f"{v.nazev} iterates {t}, but the inner CALCULATETABLE removes that filter and its result is scanned again in every step."),
                        priorita=0)
                    break

            # P02 drahá míra v iterátoru
            drahe = sorted((x for x in r.odkazy(klic, telo) if r.vaha(x)[0] >= mez["calculate"]), key=lambda x: (-r.vaha(x)[0], x))
            if drahe and not poradi:
                seznam = ", ".join(f"[{r.miry[x].nazev}] ({r.vaha(x)[0]}× CALCULATE)" for x in drahe)
                dq = r.directquery(klic)
                add("P02", L(f"{v.nazev} nad {nad} volá pro každý řádek {seznam}" + ("; tabulky jsou v DirectQuery." if dq else "."),
                             f"{v.nazev} over {nad} calls for every row {seznam}" + ("; the tables are in DirectQuery." if dq else ".")),
                    priorita=0 if uvnitr or dq else 1)

            # P03 iterátor v iterátoru, vnitřní s context transition
            for x in uvnitr:
                vnitrni = dax[x.rozsahy[1][0]:x.konec - 1]
                if r.odkazy(klic, vnitrni) or daxlib.volani(vnitrni, {"CALCULATE", "CALCULATETABLE"}):
                    add("P03", L(f"{x.nazev} uvnitř {v.nazev} nad {nad}, vnitřní volá míru nebo CALCULATE pro každou dvojici řádků.",
                                 f"{x.nazev} inside {v.nazev} over {nad}, the inner one calls a measure or CALCULATE for every pair of rows."))
                    break

        # P04 drahá proměnná, kterou potřebuje jen některá větev IF / SWITCH
        podminky = daxlib.volani(dax, {"IF", "SWITCH"}) if promenne else []
        mk = daxlib.maska(dax)
        for pr in promenne:
            cena = sum(r.vaha(x)[0] for x in r.odkazy(klic, dax[pr.zacatek:pr.konec]))
            if cena < mez["calculate"]:
                continue
            uziti = [x.start() for x in re.finditer(rf"(?<![\w.\[]){re.escape(pr.nazev)}(?![\w.])", mk, re.I) if x.start() >= pr.konec]
            uziti = _konecna_uziti(mk, promenne, uziti) if not _v_jedne_podmince(podminky, pr, uziti) else uziti
            for v in podminky:
                if v.zacatek < pr.konec or not uziti or not all(v.zacatek < u < v.konec for u in uziti):
                    continue
                a = v.rozsahy
                if v.nazev == "IF":
                    vetve, prazdna = a[1:], len(a) < 3                          # IF bez třetího argumentu má ještě větev BLANK
                else:
                    prazdna = len(a) % 2 == 1                                   # SWITCH bez výchozí větve
                    vetve = a[2::2] + ([] if prazdna else [a[-1]])
                zasah = [any(od <= u < do for u in uziti) for od, do in vetve]
                if all(any(od <= u < do for od, do in vetve) for u in uziti) and (prazdna or not all(zasah)):
                    add("P04", L(f"Proměnnou {pr.nazev} ({cena}× CALCULATE) potřebuje jen některá větev {v.nazev}.",
                                 f"Variable {pr.nazev} ({cena}× CALCULATE) is needed only in some branches of {v.nazev}."))
                break

        # P05 stejná sada filtrů ve více CALCULATE (samotné REMOVEFILTERS se nepočítá)
        sady, ukazka = Counter(), {}
        for v in daxlib.volani(dax, {"CALCULATE"}):
            filtry = v.argumenty[1:]
            if any(not any(daxlib.jedine_volani(x, f) for f in RUSI_FILTR) for x in filtry):
                k = tuple(sorted(daxlib.bez_mezer(x) for x in filtry))
                sady[k] += 1
                ukazka.setdefault(k, ", ".join(daxlib.na_radek(x) for x in filtry))
        for k, n in sady.items():
            if n >= mez["opakovani"]:
                add("P05", L(f"{n}× stejná sada filtrů: {daxlib.na_radek(ukazka[k])}.", f"{n}× the same set of filters: {daxlib.na_radek(ukazka[k])}."), "info")

        # P07 míra nikdy není prázdná
        konec = daxlib.vysledek(dax)
        coalesce = daxlib.jedine_volani(konec, "COALESCE")
        if (coalesce and coalesce.argumenty[-1:] == ["0"]) or re.search(r"\S\s*\+\s*0\s*$", daxlib.maska(konec)):
            add("P07", L("Výsledek nikdy není prázdný (+ 0 / COALESCE s nulou).", "The result is never blank (+ 0 / COALESCE with zero)."))

        hloubka = r.vaha(klic)[1]
        if hloubka > mez["hloubka"]:
            add("P08", L(f"Řetěz závislostí je dlouhý {hloubka} měr.", f"The dependency chain is {hloubka} measures long."), "info")

        out += {n.id: n for n in nalezy}.values()                               # stejný vzor víckrát v jedné míře = jeden nález
    return out


# ------------------------------------------------------------------ DAX napříč mírami
@kontrola
def opakovani_napric_mirami(p: Projekt):
    r, mez, out = rozbor(p), prahy(p), []
    promenne, text, seznamy = defaultdict(set), {}, defaultdict(set)
    for klic, m in r.miry.items():
        for pr in daxlib.promenne(m.dax):
            vyraz = m.dax[pr.zacatek:pr.konec]
            if daxlib.pocet_prvku(vyraz) >= 12:
                k = daxlib.bez_mezer(vyraz)
                promenne[k].add(klic)
                text.setdefault(k, vyraz)
        mk = daxlib.maska(m.dax)
        for x in re.finditer(r"\{([^{}]*)\}", mk):
            obsah = m.dax[x.start(1):x.end(1)]
            hodnoty = re.findall(r'"(?:[^"]|"")*"|-?\d+(?:\.\d+)?', obsah)
            if len(hodnoty) >= 2 and re.fullmatch(r'(?:\s|[(),-]|"_*"|\d+(?:\.\d+)?)*', mk[x.start(1):x.end(1)]):
                seznamy[tuple(sorted(hodnoty))].add(klic)

    def jmena(klice):
        return ", ".join(f"[{r.miry[k].nazev}]" for k in sorted(klice))
    skupiny = defaultdict(list)                                                 # stejné míry sdílí víc proměnných -> jeden nález
    for k, klice in promenne.items():
        if len(klice) >= mez["opakovani"]:
            skupiny[frozenset(klice)].append(text[k])
    for klice, vyrazy in skupiny.items():
        out.append(_nalez("P06", "info", "vykon", jmena(klice),
                          L(f"Stejná proměnná v {len(klice)} mírách: {daxlib.na_radek(vyrazy[0])}", f"The same variable in {len(klice)} measures: {daxlib.na_radek(vyrazy[0])}")))
    for hodnoty, klice in seznamy.items():
        if len(klice) >= 2:
            s = daxlib.na_radek(", ".join(hodnoty), 70)
            out.append(_nalez("D16", "varovani", "dax", jmena(klice), L(f"Stejný natvrdo zapsaný seznam hodnot: {s}.", f"The same hard-coded list of values: {s}.")))
    return out


# ------------------------------------------------------------------ Power Query
def _m_bez_textu(m: str) -> str:
    """M bez komentářů a obsahu řetězců; názvy kroků #"…" zůstávají (naivní hledání řetězců by je rozbilo)."""
    return re.sub(r'#"(?:[^"]|"")*"|//[^\n]*|/\*.*?\*/|"(?:[^"]|"")*"',
                  lambda x: x.group() if x.group().startswith("#") else '""' if x.group().startswith('"') else " ", m, flags=re.S)


def _m_odkazy(cisty: str, nazvy) -> set[str]:
    """Dotazy z `nazvy`, na které M kód odkazuje (bez vlastních kroků, parametrů funkcí a přístupu k poli [Sloupec])."""
    mistni = {a or b for a, b in re.findall(r'(?:#"((?:[^"]|"")+)"|(?<![\w.])([^\W\d][\w.]*))\s*=(?![=>])', cisty)}
    for par in re.findall(r"\(([^()]*)\)\s*(?:as\s+[\w ]+?\s*)?=>", cisty):
        mistni |= {x.split()[-1] if x.startswith("optional ") else x.split()[0] for x in (y.strip() for y in par.split(",")) if x}
    kod = re.sub(r"(?<!#)\[[^\[\]]*\]", " ", cisty)
    hole = re.sub(r'#"(?:[^"]|"")*"', " ", kod)                                # „Sales“ uvnitř #"RAW-Sales" není odkaz na Sales
    out = set()
    for n in nazvy:
        if n in mistni:
            continue
        uvozeny = '#"' + n.replace('"', '""') + '"'
        if uvozeny in kod or (re.fullmatch(r"[^\W\d][\w.]*", n) and re.search(rf"(?<![\w.]){re.escape(n)}(?![\w.])", hole)):
            out.add(n)
    return out


def _m_distinct_po_razeni(cisty: str) -> bool:
    """Table.Distinct podle klíče nad výsledkem Table.Combine / Table.Sort, bez Table.Buffer."""
    if "Table.Buffer" in cisty:
        return False
    for v in daxlib.volani(cisty, {"TABLE.DISTINCT"}):
        pred = cisty[:v.zacatek] + (v.argumenty[0] if v.argumenty else "")
        if len(v.argumenty) >= 2 and re.search(r"Table\.(Combine|Sort)\s*\(", pred):
            return True
    return False


@kontrola
def power_query(p: Projekt):
    dotazy = dict(p.dotazy)
    mimo_m = {}
    for t in p.tabulky:
        if t.nazev.startswith(SYSTEMOVE):
            continue
        if t.druh == "m":
            dotazy[t.nazev] = t.m_vyraz
        elif t.druh in ("calculated", "entity"):
            mimo_m[t.nazev] = t.druh
    if not dotazy:
        return []
    mimo_m = {k: h for k, h in mimo_m.items() if k not in dotazy}
    cisty = {n: _m_bez_textu(m) for n, m in dotazy.items()}
    hrany = {n: sorted(_m_odkazy(c, set(dotazy) - {n})) for n, c in cisty.items()}
    out, videne, hotovo = [], set(), set()

    def dfs(n, cesta):
        if n in cesta:
            cyklus = cesta[cesta.index(n):] + [n]
            if frozenset(cyklus) not in videne:
                videne.add(frozenset(cyklus))
                s = " → ".join(cyklus)
                out.append(_nalez("M25", "chyba", "model", n, L(f"Dotazy Power Query na sebe odkazují v kruhu: {s}.", f"Power Query queries refer to each other in a circle: {s}.")))
            return
        if n in hotovo:
            return
        for x in hrany[n]:
            dfs(x, cesta + [n])
        hotovo.add(n)
    for n in sorted(dotazy):
        dfs(n, [])
    for n, c in cisty.items():
        for x in sorted(_m_odkazy(c, set(mimo_m))):
            out.append(_nalez("M26", "chyba", "model", n, L(f"Dotaz odkazuje na tabulku {x}, která v Power Query není ({mimo_m[x]}).",
                                                            f"The query refers to table {x}, which doesn't exist in Power Query ({mimo_m[x]}).")))
        if _m_distinct_po_razeni(c):
            out.append(_nalez("M27", "varovani", "model", n, L("Table.Distinct podle klíče až po Combine / Sort bez Table.Buffer – není zaručeno, který řádek zůstane.",
                                                               "Table.Distinct by key after Combine / Sort without Table.Buffer – which row is kept is not guaranteed.")))
    for n, pocet in Counter(x for h in hrany.values() for x in h).items():
        funkce = re.search(r"(?:^|[=\n])\s*\([^()]*\)\s*(?:as\s+[\w ]+?\s*)?=>", cisty[n])
        if pocet >= prahy(p)["opakovani"] and len(dotazy[n]) > 150 and not funkce and not re.search(r"\bmeta\s*\[", cisty[n]):
            out.append(_nalez("P10", "info", "vykon", n, L(f"Na dotazu Power Query závisí další dotazy ({pocet}).", f"Other Power Query queries depend on this one ({pocet}).")))
    return out


# ------------------------------------------------------------------ vizuály
def _sloupce_dotazu(v, sloupce: set) -> set[tuple[str, str]]:
    """Sloupce přímo v datech vizuálu (ne ve filtrech a formátování)."""
    return set(_najdi_pole(v.data.get("visual", {}).get("query", {}))) & sloupce


def _filtry(v) -> list[dict]:
    """Filtry na úrovni vizuálu: PBIR filterConfig.filters[].field, PBIR-Legacy filters[].expression."""
    f = v.data.get("filterConfig", {}).get("filters") or v.data.get("filters") or []
    return [x for x in f if isinstance(x, dict)] if isinstance(f, list) else []


@kontrola
def vykon_vizualu(p: Projekt):
    r, mez, out = rozbor(p), prahy(p), []
    sloupce = {(s.tabulka, s.nazev) for s in p.sloupce}
    pomale, filtry = defaultdict(set), defaultdict(list)
    for n in vykon_mer(p) if p.miry else []:
        if n.kod in POMALE:
            pomale[n.objekt].add(n.kod)
    for v, _, vse in r.vizualy:
        kde, misto = p.kde(v), ((v.stranka, v.nazev),)
        hit = [m for m in (r.miry[x] for x in sorted(vse)) if f"{m.tabulka}{m.plny}" in pomale]
        if hit:
            s = ", ".join(f"[{m.nazev}] ({'+'.join(sorted(pomale[f'{m.tabulka}{m.plny}']))})" for m in hit[:4]) + (" …" if len(hit) > 4 else "")
            out.append(_nalez("P11", "varovani", "vykon", kde, L(f"Vizuál počítá míry s nálezem: {s}.", f"The visual evaluates measures with a finding: {s}."), 0, mista=misto))
        tabulky = {t for t, _ in _sloupce_dotazu(v, sloupce)}
        # jen míry v datech vizuálu: míra v titulku nebo filtru se pro každou buňku nepočítá
        v_datech = {c.casefold() for _, c in _najdi_pole(v.data.get("visual", {}).get("query", {})) if c.casefold() in r.miry}
        drahe = sorted((x for x in v_datech if r.vaha(x)[0] >= mez["calculate"]), key=lambda x: (-r.vaha(x)[0], x))
        if v.typ in ("pivotTable", "tableEx") and len(tabulky) > 1 and drahe:
            s = ", ".join(f"[{r.miry[x].nazev}]" for x in drahe[:3])
            out.append(_nalez("P12", "varovani", "vykon", kde, L(f"Tabulka kombinuje sloupce z {len(tabulky)} tabulek ({', '.join(sorted(tabulky))}) s drahou mírou {s}.",
                                                                 f"The table combines columns from {len(tabulky)} tables ({', '.join(sorted(tabulky))}) with an expensive measure {s}."), mista=misto))
        vis = v.data.get("visual", {})
        stavy = vis.get("query", {}).get("queryState", {})
        if vis.get("showAllRoles") or any(isinstance(x, dict) and x.get("showAll") is True for x in stavy.values()):
            out.append(_nalez("P13", "varovani", "vykon", kde, L("Vizuál zobrazuje položky bez dat.", "The visual shows items with no data."), mista=misto))
        filtrovane = sorted({(x.get("field") or x.get("expression") or {}).get("Measure", {}).get("Property", "") for x in _filtry(v) if x.get("filter")} - {""})
        for x in filtrovane:
            filtry[x].append(v)
    # jedna míra ve filtru = jedna příčina, i když je v desítkách slicerů
    tabulka_miry = {m.nazev: m.tabulka for m in p.miry + p.miry_reportu}
    for mira, vizualy in filtry.items():
        stranky = Counter((st.zobrazeny.strip(), st.skryta) for v in vizualy if (st := p.stranka(v.stranka)))
        skryte = sum(k for (_, skryta), k in stranky.items() if skryta)
        kde_cs = ", ".join(f"{s} ({k})" for (s, _), k in stranky.items())
        out.append(_nalez("P14", "varovani", "vykon", f"{tabulka_miry.get(mira, '')}[{mira}]",
                          L(f"Míra je aktivním filtrem {len(vizualy)} {'vizuálu' if len(vizualy) == 1 else 'vizuálů'}" + (f", z toho {skryte} na skrytých stránkách" if skryte else "") + f": {kde_cs}.",
                            f"The measure is an active filter of {len(vizualy)} visual{'' if len(vizualy) == 1 else 's'}" + (f", {skryte} of them on hidden pages" if skryte else "") + f": {kde_cs}."),
                          mista=tuple((v.stranka, v.nazev) for v in vizualy), klic="filtr vizuálu přes míru"))
    for st in p.stranky:
        objekty = [v for v in p.vizualy if v.stranka == st.nazev and not v.skryty and "visualGroup" not in v.data]
        if len(objekty) > mez["objekty"]:
            out.append(_nalez("R15", "info", "report", st.zobrazeny, L(f"Na stránce je {len(objekty)} objektů včetně tlačítek, textů a tvarů.",
                                                                       f"The page has {len(objekty)} objects including buttons, texts and shapes."), mista=((st.nazev, ""),)))
    return out


def rezimy(p: Projekt) -> str:
    """Přehled storage mode pro úvod reportu: „import 8 · directQuery 2“ (bez počítaných tabulek a výpočtových skupin)."""
    c = Counter(t.rezim or L("výchozí", "default") for t in p.tabulky
                if t.druh not in ("calculated", "calculationGroup", "") and not t.nazev.startswith(SYSTEMOVE))
    def ktere(rezim):                                                           # u smíšeného modelu vypsat těch pár výjimek
        tt = [t.nazev for t in p.tabulky if t.rezim == rezim and t.druh not in ("calculated", "calculationGroup", "")]
        return f" ({', '.join(tt)})" if len(c) > 1 and str(rezim).lower() != "import" and len(tt) <= 3 else ""
    return " · ".join(f"{k} {n}{ktere(k)}" for k, n in c.most_common())


# ------------------------------------------------------------------ dotazy nad daty (audit je jen generuje)
def _tab(t: str) -> str:
    return "'" + t.replace("'", "''") + "'"


def _sl(t: str, c: str) -> str:
    return f"{_tab(t)}[{c.replace(']', ']]')}]"


def _ret(s: str) -> str:
    return '"' + s.replace('"', '""') + '"'


def dotazy_dax(p: Projekt, navrhy: list[dict]) -> str:
    """Text souboru runtime_checks_<nazev>.dax; prázdný, když není co ověřovat."""
    r = rozbor(p)
    dimenze, bloky = defaultdict(list), []
    for v in p.vztahy:
        if v.aktivni and v.kardinalita_z == "many" and v.kardinalita_do == "one" and not v.tabulka_do.startswith(SYSTEMOVE):
            dimenze[(v.tabulka_do, _rozdel_odkaz(v.do)[1])].append((v.tabulka_z, _rozdel_odkaz(v.z)[1]))
    for (dim, klic), fakta in sorted(dimenze.items()):
        hodnoty = [f"DISTINCT ( {_sl(*f)} )" for f in fakta]
        pouzite = hodnoty[0] if len(hodnoty) == 1 else "DISTINCT (\n            UNION (\n                " + ",\n                ".join(hodnoty) + "\n            )\n        )"
        radky = [f"    {_ret(L('Řádky dimenze', 'Dimension rows'))}, COUNTROWS ( {_tab(dim)} )",
                 f"    {_ret(L('Použité klíče', 'Used keys'))}, COUNTROWS ( {pouzite} )"]
        radky += [f"    {_ret(L('Mimo dimenzi: ', 'Not in dimension: ') + f'{t}[{c}]')},\n"
                  f"        COUNTROWS ( EXCEPT ( DISTINCT ( {_sl(t, c)} ), DISTINCT ( {_sl(dim, klic)} ) ) ) + 0" for t, c in fakta]
        bloky.append(f"// Q01 · {dim}[{klic}] · " + L("využití dimenze a osiřelé klíče", "dimension usage and orphaned keys")
                     + "\nEVALUATE\nROW (\n" + ",\n".join(radky) + "\n)")
    # Q02: SELECTEDVALUE nad sloupcem faktu vrátí prázdno i při více hodnotách – kolik jich na entitu a období je?
    datum = {}
    for (dim, _), fakta in dimenze.items():
        if r.tabulky.get(dim.casefold()) and r.tabulky[dim.casefold()].kategorie.lower() == "time":
            datum.update({t: c for t, c in fakta})
    atributy = sorted({(t, c) for m in p.miry for v in daxlib.volani(m.dax, {"SELECTEDVALUE"}) if v.argumenty
                       and (x := daxlib.sloupec_odkaz(v.argumenty[0])) for t, c in [x] if t.casefold() in r.fakta})
    for t, c in atributy:
        entita = next((k for (d, _), f in sorted(dimenze.items()) for tt, k in f if tt == t and k not in (c, datum.get(t))), None)
        if not entita or t not in datum:
            continue
        bloky.append(f"// Q02 · {t}[{c}] · " + L(f"více hodnot na {entita} a {datum[t]} (entitu si uprav podle toho, co míra porovnává)",
                                                 f"several values per {entita} and {datum[t]} (change the entity to what the measure compares)")
                     + f"""
EVALUATE
ROW (
    {_ret(L("Entity s více hodnotami", "Entities with several values"))},
        COUNTROWS (
            FILTER (
                ADDCOLUMNS (
                    SUMMARIZE ( {_tab(t)}, {_sl(t, entita)}, {_sl(t, datum[t])} ),
                    "@N", CALCULATE ( DISTINCTCOUNT ( {_sl(t, c)} ) )
                ),
                [@N] > 1
            )
        ) + 0
)""")
    sloupce = {(s.tabulka, s.nazev) for s in p.sloupce}
    for x in navrhy:
        if not x["vse"]:
            continue
        osy = next((sorted(s) for v, prime, _ in r.vizualy if x["mira"].casefold() in prime and (s := _sloupce_dotazu(v, sloupce))), [])
        osy_text = "".join(f"        {_sl(*s)},\n" for s in osy)
        nova = L("__nova", "__new")
        porovnani = (f"FILTER (\n    SUMMARIZECOLUMNS (\n{osy_text}        \"@Old\", [{x['mira']}],\n        \"@New\", [{nova}]\n    ),\n    [@Old] <> [@New]\n)"
                     if osy else f"ROW ( \"@Old\", [{x['mira']}], \"@New\", [{nova}] )")
        telo = "\n".join("        " + s for s in x["vse"].splitlines())
        bloky.append(f"// Q03 · {x['objekt']} · " + (L("shoda staré a navržené míry – prázdný výsledek = shoda (prázdno a nula se berou jako totéž)",
                                                      "old vs proposed measure – an empty result = match (blank and zero count as equal)") if osy else
                                                    L("stará a navržená míra vedle sebe; přidej sloupce, podle kterých se v reportu člení",
                                                      "old and proposed measure side by side; add the columns the report splits it by"))
                     + f"\nDEFINE\n    MEASURE {_tab(x['tabulka'])}[{nova}] =\n{telo}\n\nEVALUATE\n{porovnani}")
    if not bloky:
        return ""
    hlavicka = L(f"""// Dotazy nad daty pro {p.nazev} – vygeneroval pbip_audit, audit je nespouští.
// github.com/vzr-repo/tools · autor: Jakub Vozar (jakubvozar.cz)
// Použití: DAX Studio (nebo DAX query view v Desktopu) připojené k otevřenému modelu. Označ jeden blok a spusť ho (F5).
// Q01 a Q02 vrací jen počty, takže jdou použít i u citlivých dat. U DirectQuery jdou dotazy do zdroje – zvaž zátěž.
// Q01 je nález, když je dimenze výrazně větší než počet použitých klíčů A ZÁROVEŇ ji používá iterátor nebo matice.
// Q03 spusť i na úrovni detailu a celkového součtu.
// Měření rychlosti: Server Timings, Clear cache then run, každá verze zvlášť, aspoň 3×, medián.""",
                 f"""// Data queries for {p.nazev} – generated by pbip_audit, the audit doesn't run them.
// github.com/vzr-repo/tools · by Jakub Vozar (jakubvozar.cz)
// Usage: DAX Studio (or the DAX query view in Desktop) connected to the open model. Select one block and run it (F5).
// Q01 and Q02 return only counts, so they are safe for sensitive data. With DirectQuery they hit the source – mind the load.
// Q01 is a finding when the dimension is much larger than the number of used keys AND an iterator or a matrix uses it.
// Run Q03 at detail and grand total level too.
// Measuring speed: Server Timings, Clear cache then run, each version separately, at least 3×, median.""")
    return hlavicka + "\n\n" + "\n\n\n".join(bloky) + "\n"
