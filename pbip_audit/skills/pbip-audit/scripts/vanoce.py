"""Vánoční motiv HTML reportu (audit.py --html --motiv vanoce): větvička, světýlka, sníh a zimní krajina v patičce.

Mění jen vzhled. Text, čísla, skripty a barvy závažnosti (chyba, varování, info) zůstávají. Vše je vložené v souboru (SVG + CSS),
nic se nestahuje. Animace respektují nastavení „omezit pohyb“ a při tisku se vypnou.
"""
from __future__ import annotations

import math
import random
import re

from jazyk import L


def vetev(x,y,uhel,d,seed):
    rnd=random.Random(seed);o=[];a=math.radians(uhel)
    for i in range(int(d/5)):
        q=i*5;px,py=x+q*math.cos(a),y+q*math.sin(a)+.0009*q*q;L=24*(1-q/d)**.6+7
        for k in(-1,1):
            b=a+k*math.radians(rnd.uniform(38,58));c=rnd.choice(["#2F7D57","#3C9468","#25694A","#4AA577"])
            o.append(f"<path d='M{px:.0f} {py:.0f}L{px+L*math.cos(b):.0f} {py+L*math.sin(b):.0f}' stroke='{c}'/>")
    return "".join(o)
def banka(x,y,r,c,h):
    return(f"<path d='M{x} {y-r-h}V{y-r}' stroke='#D9C48A' stroke-width='1.5'/><rect x='{x-4}' y='{y-r-5}' width='8' height='7' rx='1.5' fill='#D9B65C'/>"
           f"<circle cx='{x}' cy='{y}' r='{r}' fill='{c}'/><ellipse cx='{x-r*.35:.1f}' cy='{y-r*.4:.1f}' rx='{r*.18:.1f}' ry='{r*.3:.1f}' fill='#fff' opacity='.45'/>")
veniec=("<svg class='vn-vetev' viewBox='0 0 260 170' aria-hidden='true'><g stroke-width='2.4' stroke-linecap='round'>"+vetev(264,-4,174,235,1)+vetev(262,2,152,165,2)+vetev(261,0,118,125,3)
  +"</g>"+banka(176,74,14,"#C8102E",38)+banka(219,112,12,"#E3B653",52)+banka(112,48,9,"#F4F1E8",20)+"</svg>")
rnd=random.Random(8)
snih="".join(f"<i style='left:{rnd.randint(2,97)}%;width:{s}px;height:{s}px;animation-duration:{rnd.uniform(9,17):.1f}s;animation-delay:-{rnd.uniform(0,16):.1f}s;opacity:{rnd.choice([.4,.6,.85])}'></i>" for s in [3,4,5,3,4,6,3,5,4,3,5,4,3,4])
zavej="<svg class='vn-zavej' viewBox='0 0 1120 40' preserveAspectRatio='none' aria-hidden='true'><path d='M0 22C170 -4 330 34 520 18S860 2 1120 20V41H0Z'/></svg>"
def strom(x,y,v,c):
    return (f"<rect x='{x-v*.06:.0f}' y='{y-v*.16:.0f}' width='{v*.12:.0f}' height='{v*.18:.0f}' fill='#6b4a2f'/>"+"".join(
        f"<path d='M{x} {y-v*(.16+o+h):.0f}L{x+w*v:.0f} {y-v*(.16+o):.0f}H{x-w*v:.0f}Z' fill='{c}'/><path d='M{x} {y-v*(.16+o+h):.0f}L{x+w*v*.36:.0f} {y-v*(.16+o+h*.64):.0f}Q{x} {y-v*(.16+o+h*.5):.0f} {x-w*v*.36:.0f} {y-v*(.16+o+h*.64):.0f}Z' fill='#fff' opacity='.92'/>"
        for o,h,w in((0,.44,.34),(.24,.4,.27),(.46,.38,.19))))
rnd=random.Random(3)
hvezdy="".join(f"<circle cx='{rnd.randint(20,1100)}' cy='{rnd.randint(8,90)}' r='{rnd.choice([1.5,2,2.5])}' fill='#fff' opacity='{rnd.choice([.4,.7,.9])}'/>" for _ in range(34))
domek=("<g><rect x='520' y='118' width='92' height='58' fill='#8a3b2e'/><path d='M506 122L566 78L626 122Z' fill='#5d261d'/><path d='M506 122L566 78L626 122L616 124L566 90L516 124Z' fill='#fff'/><rect x='594' y='82' width='12' height='26' fill='#5d261d'/><rect x='592' y='79' width='16' height='6' rx='3' fill='#fff'/>"
       "<rect x='534' y='134' width='20' height='20' rx='2' fill='#f6cf6a'/><rect x='580' y='134' width='20' height='20' rx='2' fill='#f6cf6a'/><path d='M544 134v20M534 144h20M590 134v20M580 144h20' stroke='#8a3b2e' stroke-width='2'/><rect x='559' y='144' width='16' height='32' rx='2' fill='#3f1a14'/></g>")
scena=("<svg class='vn-scena' viewBox='0 0 1120 210' preserveAspectRatio='xMidYMax slice' aria-hidden='true'><rect width='1120' height='210' fill='#0f3529'/>"+hvezdy+"<circle cx='935' cy='46' r='22' fill='#f4ead0'/>"
  "<path d='M0 150C160 108 330 142 520 128S900 96 1120 134V210H0Z' fill='#dfeae4'/>"+strom(405,170,104,"#25694A")+strom(345,178,78,"#2F7D57")+strom(690,172,96,"#2F7D57")+strom(748,180,70,"#25694A")+strom(466,180,56,"#3C9468")+domek+
  strom(150,182,110,"#25694A")+strom(220,186,74,"#3C9468")+strom(960,182,104,"#25694A")+strom(1030,188,72,"#2F7D57")+"<path d='M0 180C200 158 380 188 600 172S950 166 1120 180V210H0Z' fill='#fff'/></svg>")
BARVY=["#e5484d","#f0c14b","#4aa577","#6fb1ee"]
def zarovky():
    o=["<path d='M0 4Q70 26 140 4T280 4T420 4T560 4T700 4T840 4T980 4T1120 4' fill='none' stroke='#3d5a4e' stroke-width='1.6'/>"]
    for i in range(24):
        x=24+i*46.6;f=(x%140)/140;y=4+(1 if int(x//140)%2==0 else -1)*44*f*(1-f)
        o.append(f"<g style='animation-delay:{(i%4)*.7:.1f}s'><rect x='{x-2.5:.0f}' y='{y:.0f}' width='5' height='5' fill='#3d5a4e'/><ellipse cx='{x:.0f}' cy='{y+10:.0f}' rx='4.2' ry='6.2' fill='{BARVY[i%4]}'/></g>")
    return "<svg class='vn-svetla' viewBox='0 -12 1120 46' preserveAspectRatio='xMidYMid slice' aria-hidden='true'>"+"".join(o)+"</svg>"
def ik(t): return "<svg class='vn-ik' viewBox='0 0 24 24' aria-hidden='true'>"+t+"</svg>"
IKONY=[ik("<path d='M12 2l2.9 6.3 6.9.8-5.1 4.7 1.4 6.8L12 17.2l-6.1 3.4 1.4-6.8L2.2 9.1l6.9-.8z' fill='#e3b653'/>"),
 ik("<path d='M12 1l5 7h-3l4 5h-3l5 6H4l5-6H6l4-5H7z' fill='#2F7D57'/><rect x='10.5' y='19' width='3' height='4' fill='#6b4a2f'/>"),
 ik("<rect x='3' y='10' width='18' height='12' rx='1.5' fill='#C8102E'/><rect x='2' y='7' width='20' height='5' rx='1.5' fill='#E23A52'/><path d='M10.5 7h3v15h-3z' fill='#f0cf7c'/><path d='M12 7C9 1 4 3 6.5 6.5M12 7c3-6 8-4 5.5-.5' fill='none' stroke='#f0cf7c' stroke-width='2'/>"),
 ik("<rect x='10' y='1' width='4' height='4' rx='1' fill='#D9B65C'/><circle cx='12' cy='13.5' r='9' fill='#C8102E'/><path d='M3.4 11.5c5 2.6 12 2.6 17.2 0v4c-5.200 2.600-12.200 2.600-17.200 0z' fill='#f0cf7c'/>")]
PRAZ=("url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='220' height='220'%3E%3Cg stroke='%23{c}' stroke-width='1.4' stroke-linecap='round' opacity='{o}'%3E"
  "%3Cpath d='M50 34v32M36 42l28 16M36 58l28-16M50 40l-5-4M50 40l5-4M50 60l-5 4M50 60l5 4'/%3E%3Cpath d='M165 140v22M155.500 145.500l19 11M155.500 156.500l19-11'/%3E%3C/g%3E%3C/svg%3E\")")
css="""
/* Vánoční vzhled. Barvy závažnosti (chyba, varování, info) zůstávají. */
.viz-root{--accent:#1f7a55;--accent-soft:#cfe8da;--surface-0:#eef4f0;--surface-1:#fff;--border:#d5e2da;--grid:#e6eee9;--code:#eff4f1;--text-muted:#647068;position:relative;padding-bottom:0;overflow-x:clip;background-image:PRAZ_S}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{--accent:#58b98a;--accent-soft:#1f4d39;--surface-0:#0b1f18;--surface-1:#112a21;--border:#254538;--grid:#1c3a2e;--code:#183429;--text-muted:#9db3a8;--text-secondary:#c4d3cb;background-image:PRAZ_T}}
.wrap{position:relative}
header.vn{position:relative;overflow:hidden;border-radius:16px 16px 0 0;background:linear-gradient(160deg,#17493a,#0d2f25);color:#fff;padding:34px 30px 66px}
header.vn>div,header.vn>h1{position:relative;max-width:calc(100% - 230px)}header.vn h1{font-size:34px}
header.vn .tag{color:#f0cf7c}header.vn .sec{color:#d9e8df}
.vn-vetev{position:absolute;right:0;top:0;width:260px;height:170px}
.vn-zavej{position:absolute;left:0;bottom:-1px;width:100%;height:34px;fill:var(--surface-0)}
.vn-snih i{position:absolute;top:-8px;border-radius:50%;background:#fff;animation:vn linear infinite}
header.vn>.vn-snih{position:absolute;inset:0;max-width:none;pointer-events:none}
@keyframes vn{to{transform:translate(18px,240px)}}
.vn-svetla{display:block;width:100%;height:46px;margin:2px 0 -22px}.vn-svetla g{animation:vnz 2.8s ease-in-out infinite}@keyframes vnz{50%{opacity:.45}}
.vn-ik{width:24px;height:24px;vertical-align:-5px;margin-right:9px}
.kpi{position:relative}.kpi::before{content:"";position:absolute;left:-1px;right:-1px;top:-5px;height:15px;pointer-events:none;background:CEPICE center top/120px 15px repeat-x;border-radius:12px 12px 0 0}
.kpi .lbl{margin-top:4px}
.hero .meter,.hero .meter>span{border-radius:6px}.hero .meter>span{background:repeating-linear-gradient(120deg,#C8102E 0 9px,#fff 9px 16px);box-shadow:inset 0 0 0 1px #C8102E}
ol.steps li::before{box-shadow:inset 5px 5px 0 -2px rgba(255,255,255,.28)}
ol.steps li::after{content:"";position:absolute;left:11px;top:7px;width:8px;height:6px;border-radius:2px 2px 0 0;background:#d9b65c}
ol.steps li:nth-child(3n+1)::before{background:#a50d26;color:#fff}ol.steps li:nth-child(3n+2)::before{background:#e3b653;color:#1a1a19}ol.steps li:nth-child(3n)::before{background:#1f7a55;color:#fff}
.vn-prani{text-align:center;font-size:20px;font-weight:650;color:var(--text-primary);margin:0 0 10px}footer{text-align:center}
.vn-scena{display:block;width:100vw;margin:26px 0 0 calc(50% - 50vw);height:210px}
@media(max-width:760px){header.vn{padding:26px 18px 54px}header.vn>div,header.vn>h1{max-width:calc(100% - 120px)}header.vn h1{font-size:26px}.vn-vetev{width:160px;height:105px}.vn-scena{height:150px}}
@media(prefers-reduced-motion:reduce){.vn-snih i,.vn-svetla g{animation:none}.vn-snih i{top:auto;bottom:40%}}
@media print{.vn-snih,.vn-svetla{display:none}header.vn,.vn-scena{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
""".replace("PRAZ_S",PRAZ.format(c="1f7a55",o=".10")).replace("PRAZ_T",PRAZ.format(c="ffffff",o=".06")).replace("CEPICE","url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 120 15'%3E%3Cpath d='M0 0H120V6C112 6 110 13 102 12S92 7 84 8 74 15 64 13 52 6 44 8 34 12 26 10 12 5 0 6Z' fill='%23fff' stroke='%23c9dad1' stroke-width='.8'/%3E%3C/svg%3E\")")


def ozdob(html: str) -> str:
    """HTML z html_report() -> totéž s vánočním vzhledem."""
    def nahrad(t, co, cim):
        if t.count(co) != 1:
            raise ValueError(f"vánoční motiv: v HTML čekám právě jedno {co}")
        return t.replace(co, cim)
    poradi = iter(range(10 ** 6))
    i = html.index("</style>")
    t = html[:i] + css + html[i:]
    t = re.sub(r"<h2[^>]*>", lambda m: m[0] + IKONY[next(poradi) % len(IKONY)], t)
    t = nahrad(t, "<header>", f"<header class='vn'><div class='vn-snih' aria-hidden='true'>{snih}</div>{veniec}")
    t = nahrad(t, "</header>", zavej + "</header>" + zarovky())
    t = nahrad(t, "<footer>", f"<footer><p class='vn-prani'>🎄 {L('Klidné Vánoce a reporty bez chyb', 'Merry Christmas and error-free reports')}</p>")
    return nahrad(t, "</footer>", "</footer>" + scena)
