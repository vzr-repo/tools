"""Plánek stránek do HTML reportu: vizuály jako obdélníky na skutečných místech, obarvené podle nálezů, a pod nimi
tabulka s číslem, názvem, typem, celým ID a nálezy. Kreslí se z pozic v projektu – bez dat, obrázků a Desktopu.

Které nálezy ke kterému vizuálu patří, říká Nalez.mista (interní názvy stránky a vizuálu), ne text nálezu.
"""
from __future__ import annotations

import html
from collections import defaultdict

from jazyk import L, tvar

PORADI = {"chyba": 0, "varovani": 1, "info": 2}
TRIDA = {"chyba": ("critical", "✕"), "varovani": ("warning", "!"), "info": ("info", "i")}
OTEVRENO = 10                       # tolik prvních stránek s nálezem je rozbalených

CSS = """
.plan-scroll{overflow:hidden}.plan{position:relative;margin:4px auto 14px;max-width:100%}
.plan .page{position:absolute;background:var(--surface-1);border:1px solid var(--text-muted)}
.vz{position:absolute;display:flex;flex-direction:column;align-items:stretch;justify-content:flex-start;margin:0;padding:3px;overflow:hidden;text-align:left;font:inherit;font-size:11px;line-height:1.3;
color:var(--text-primary);background:var(--code);border:1px solid var(--border);border-radius:3px;cursor:pointer}
.vz.deko{background:var(--surface-1);border-style:dotted}.vz.skr{border-style:dashed;display:none}.plan.se-skr .vz.skr{display:flex}
.vz.critical{background:linear-gradient(rgba(208,59,59,.24),rgba(208,59,59,.24)),var(--surface-1);border:2px solid var(--critical)}.vz.warning{background:linear-gradient(rgba(250,178,25,.26),rgba(250,178,25,.26)),var(--surface-1);border:2px solid var(--warning)}
.vz.info{background:linear-gradient(rgba(134,182,239,.30),rgba(134,182,239,.30)),var(--surface-1);border:2px solid var(--info)}
.vz b,.vz span{display:block;flex:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.vz .id{color:var(--text-secondary);font-family:ui-monospace,Consolas,monospace;font-size:10px}
.vz i{font-style:normal;font-weight:700}.vz.mini{padding:0 2px}.vz.mini span{display:none}
.vz:hover,.vz:focus-visible{outline:2px solid var(--accent);outline-offset:-1px}
.vz.sel{outline:3px solid var(--accent);outline-offset:-1px;z-index:9}tr.sel td{background:var(--accent-soft)}table.t tr.sel .nr{color:var(--text-primary)}
.sid{font-size:13px;margin:0 0 10px;overflow-wrap:anywhere}table.vt td{vertical-align:top}table.vt .nic{color:var(--text-muted)}table.vt code{white-space:nowrap}table.vt .dot{margin-right:6px}
table.vt .nal{display:flex;margin:0 0 4px}.nr{font:inherit;font-weight:700;color:var(--accent);background:none;border:0;padding:0;cursor:pointer;min-width:24px;text-align:left}
details.zb>summary{cursor:pointer;color:var(--text-secondary);font-size:14px;padding:10px 0}
@media print{.vz{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
@media(max-width:760px){.vz{padding:0 2px;font-size:10px}.vz span{display:none}details.str .body{padding:0 10px 12px}table.vt .typ,table.vt thead{display:none}
table.vt tr{display:grid;grid-template-columns:30px minmax(0,1fr);border-bottom:1px solid var(--grid);padding:6px 0}table.vt td{grid-column:2;border:0;padding:2px 4px}
table.vt td:first-child{grid-column:1}table.vt code{white-space:normal;overflow-wrap:anywhere}}
"""

JS = """
(function(){function vyber(k,kam){document.querySelectorAll('.vz.sel,tr.sel').forEach(x=>x.classList.remove('sel'));
const b=document.getElementById('b-'+k),r=document.getElementById('r-'+k);if(!b||!r)return;
for(let d=b.closest('details');d;d=d.parentElement.closest('details'))d.open=true;
if(b.classList.contains('skr')){const pl=b.closest('.plan');pl.classList.add('se-skr');
const c=pl.closest('.body').querySelector('.skr-prep');if(c)c.setAttribute('aria-pressed','true')}
for(let d=r.closest('details');d;d=d.parentElement.closest('details'))d.open=true;
b.classList.add('sel');r.classList.add('sel');(kam==='r'?r:b).scrollIntoView({block:kam==='r'?'nearest':'center',behavior:'smooth'})}
document.querySelectorAll('.vz').forEach(b=>b.addEventListener('click',()=>vyber(b.id.slice(2),'r')));
document.querySelectorAll('[data-plan]').forEach(a=>a.addEventListener('click',ev=>{ev.preventDefault();vyber(a.dataset.plan,'b')}));
document.querySelectorAll('.skr-prep').forEach(c=>c.addEventListener('click',()=>{
const z=c.closest('.body').querySelector('.plan').classList.toggle('se-skr');c.setAttribute('aria-pressed',z)}));})();
"""


def e(x) -> str:
    return html.escape(str(x), quote=True)


def _nazev(v) -> str:
    """Titulek; titulek z míry jako [Míra]; bez titulku prázdné."""
    t = v.titulek.strip()
    return f"[{t[1:]}]" if t.startswith("=") else t


def _cislo(x: float) -> str:
    return f"{x:.3f}".rstrip("0").rstrip(".")


def klice(p) -> dict[tuple[str, str], str]:
    """(stránka, vizuál) -> klíč prvku v HTML; číslo za pomlčkou je číslo vizuálu na plánku (pořadí čtení shora dolů)."""
    out = {}
    for si, st in enumerate(p.stranky, 1):
        vv = [v for v in p.vizualy if v.stranka == st.nazev and "visualGroup" not in v.data]
        vv.sort(key=lambda v: (round(p.pozice(v)[1] / 20), p.pozice(v)[0], v.nazev))
        out |= {(st.nazev, v.nazev): f"{si}-{i}" for i, v in enumerate(vv, 1)}
    return out


def html_planky(p, nalezy, klic: dict[tuple[str, str], str]) -> str:
    from kontroly import DATOVE_VIZUALY, NADPISY
    podle = defaultdict(list)
    for n in nalezy:
        for misto in dict.fromkeys(n.mista):
            podle[misto].append(n)
    for nn in podle.values():
        nn.sort(key=lambda n: (PORADI[n.uroven], n.kod))
    h, otevreno = [], 0

    def tecka(u):
        cls, ikona = TRIDA[u]
        return f"<span class='dot d-{cls}' aria-hidden='true'>{ikona}</span>"

    for st in p.stranky:
        vizualy = [v for v in p.vizualy if (v.stranka, v.nazev) in klic and v.stranka == st.nazev]
        if not vizualy and not podle.get((st.nazev, "")):
            continue
        # skupina se nekreslí; nález na ní (přesah plátna) dostane stránka
        skupiny = [n for v in p.vizualy if v.stranka == st.nazev and "visualGroup" in v.data for n in podle.get((st.nazev, v.nazev), [])]
        ke_strance = podle.get((st.nazev, ""), []) + skupiny
        skryty = {v.nazev: v.skryty or any(s.skryty for s in p.skupiny(v)) for v in vizualy}
        s_nalezem = [v for v in vizualy if podle.get((v.stranka, v.nazev))]
        otevrit = bool(s_nalezem or ke_strance) and otevreno < OTEVRENO
        otevreno += otevrit
        pocet = len({id(n) for v in s_nalezem for n in podle[(v.stranka, v.nazev)]} | {id(n) for n in ke_strance})
        h.append(f"<details class='grp str'{' open' if otevrit else ''}><summary><span class='t'>{e(st.zobrazeny)}</span>"
                 + (f"<span class='badge'>{L('skrytá stránka', 'hidden page')}</span>" if st.skryta else "")
                 + f"<span class='c'>{tvar(len(vizualy), 'vizuál', 'vizuály', 'vizuálů', 'visual', 'visuals')} · "
                   f"{tvar(pocet, 'nález', 'nálezy', 'nálezů', 'finding', 'findings')}</span></summary><div class='body'>")
        slozka = f" · {L('složka', 'folder')} <code>{e(st.slozka.name)}</code>" if st.slozka and st.slozka.name != st.nazev else ""
        h.append(f"<div class='sec sid'>{L('ID stránky', 'Page ID')} <code>{e(st.nazev)}</code>{slozka}</div>")
        for n in ke_strance:
            h.append(f"<div class='sec' style='display:flex;gap:8px;margin:0 0 8px'>{tecka(n.uroven)}<span><strong>{n.kod}</strong> {e(n.popis)}</span></div>")
        n_skr = sum(skryty.values())
        if n_skr:
            h.append(f"<button type='button' class='chip skr-prep' aria-pressed='false' style='margin:0 0 10px'>{L('Zobrazit skryté', 'Show hidden')} ({n_skr})</button>")

        # --- plánek: stránka + co z ní přečnívá (nejvýš o 15 % na každou stranu)
        sirka, vyska = st.sirka or 1280, st.vyska or 720
        poz = {v.nazev: p.pozice(v) for v in vizualy}
        viditelne = [poz[v.nazev] for v in vizualy if not skryty[v.nazev]]
        x0 = max(min([0] + [q[0] for q in viditelne]), -0.15 * sirka)
        y0 = max(min([0] + [q[1] for q in viditelne]), -0.15 * vyska)
        cw = min(max([sirka] + [q[0] + q[2] for q in viditelne]), 1.15 * sirka) - x0
        ch = min(max([vyska] + [q[1] + q[3] for q in viditelne]), 1.15 * vyska) - y0
        px = min(1040, max(320, cw * 0.8), 900 * cw / ch)                        # vysoké a malé stránky nezvětšovat

        def styl(x, y, w, v):
            return (f"left:{_cislo(100 * (x - x0) / cw)}%;top:{_cislo(100 * (y - y0) / ch)}%;"
                    f"width:{_cislo(100 * w / cw)}%;height:{_cislo(100 * v / ch)}%")
        h.append(f"<div class='plan-scroll'><div class='plan' role='group' aria-label='{e(L('Plánek stránky', 'Page map') + ' ' + st.zobrazeny)}' "
                 f"style='width:{_cislo(px)}px;aspect-ratio:{_cislo(cw)}/{_cislo(ch)}'><div class='page' style='{styl(0, 0, sirka, vyska)}'></div>")

        def vrstva(v):                                                          # z skupin zvenku dovnitř, pak vlastní
            return [(x.data.get("position") or {}).get("z") or 0 for x in (*reversed(p.skupiny(v)), v)]
        for v in sorted(vizualy, key=vrstva):
            k, nn = klic[(v.stranka, v.nazev)], podle.get((v.stranka, v.nazev), [])
            cislo, vid = k.split("-")[1], str(v.data.get("name") or v.nazev)
            kody = " · ".join(dict.fromkeys(n.kod for n in nn))
            x, y, w, vys = poz[v.nazev]
            tr = ["vz"] + ([TRIDA[nn[0].uroven][0]] if nn else []) + (["skr"] if skryty[v.nazev] else [])
            if not nn and v.typ not in DATOVE_VIZUALY and not v.pole():
                tr.append("deko")
            if w * px / cw < 60 or vys * px / cw < 34:
                tr.append("mini")
            jmeno = _nazev(v) or v.popisek or v.typ
            popis = f"{cislo} · {jmeno} · {v.typ} · ID {vid}" + (f" · {kody}" if kody else "")
            h.append(f"<button type='button' id='b-{k}' class='{' '.join(tr)}' style='{styl(x, y, w, vys)}' title='{e(popis)}' aria-label='{e(popis)}'>"
                     f"<b>{cislo} <i>{e(jmeno)}</i></b><span class='id'>{e(vid)}</span>" + (f"<span>{kody}</span>" if kody else "") + "</button>")
        h.append("</div></div>")

        # --- tabulka
        def radek(v):
            k, nn = klic[(v.stranka, v.nazev)], podle.get((v.stranka, v.nazev), [])
            jmeno = e(_nazev(v)) or f"<span class='nic'>{L('bez titulku', 'no title')}</span>" + (
                f"<div class='nic'>{e(v.popisek)}</div>" if v.popisek else "")
            nal = "".join(f"<div class='nal'>{tecka(n.uroven)}<span><a href='#g-{n.uroven}-{n.oblast}-{n.kod}' data-open='g-{n.uroven}-{n.oblast}-{n.kod}' "
                          f"title='{e(NADPISY.get(n.kod, n.kod))}' style='color:inherit'><strong>{n.kod}</strong></a> {e(n.popis)}</span></div>" for n in nn)
            return (f"<tr id='r-{k}'><td><button type='button' class='nr' data-plan='{k}' aria-label='{L('Ukázat na plánku', 'Show on the map')} {k.split('-')[1]}'>"
                    f"{k.split('-')[1]}</button></td><td>{jmeno}{L(' (skrytý)', ' (hidden)') if skryty[v.nazev] else ''}</td><td class='typ'>{e(v.typ)}</td>"
                    f"<td><code>{e(v.data.get('name') or v.nazev)}</code></td>" + (f"<td>{nal}</td>" if nn else "") + "</tr>")

        def tabulka(vv, nalez):
            return ("<div style='overflow-x:auto'><table class='t vt'><thead><tr><th>#</th>"
                    f"<th>{L('Název', 'Name')}</th><th class='typ'>{L('Typ', 'Type')}</th><th>ID</th>" + (f"<th>{L('Nálezy', 'Findings')}</th>" if nalez else "")
                    + "</tr></thead><tbody>" + "".join(radek(v) for v in vv) + "</tbody></table></div>")

        def poradi(v):
            return int(klic[(v.stranka, v.nazev)].split("-")[1])
        if s_nalezem:
            h.append(tabulka(sorted(s_nalezem, key=lambda v: (PORADI[podle[(v.stranka, v.nazev)][0].uroven], poradi(v))), True))
        ciste = sorted((v for v in vizualy if v not in s_nalezem), key=poradi)
        if ciste:
            h.append(f"<details class='zb'><summary>{L('Vizuály bez nálezu', 'Visuals without findings')} ({len(ciste)})</summary>{tabulka(ciste, False)}</details>")
        h.append("</div></details>")
    if not h:
        return ""
    uvod = L("Obdélníky jsou vizuály na svých skutečných místech, barva ukazuje nejzávažnější nález. Klikni na vizuál nebo na číslo v tabulce.",
             "Rectangles are visuals at their real positions, the colour shows the most severe finding. Click a visual or a number in the table.")
    legenda = "".join(f"<span><i class='sw' style='background:var(--{TRIDA[u][0]})'></i>{t}</span>" for u, t in
                      (("chyba", L("chyba", "error")), ("varovani", L("varování", "warning")), ("info", "info")))
    return (f"<h2 id='planek'>{L('Plánek stránek', 'Page map')}</h2><p class='sec' style='margin:0 0 8px'>{uvod}</p>"
            f"<div class='legend' style='margin:0 0 12px'>{legenda}<span><i class='sw' style='background:var(--code);border:1px solid var(--border)'></i>"
            f"{L('bez nálezu', 'no finding')}</span></div>" + "".join(h))
