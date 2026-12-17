"""Nainstaluje skill pbip-audit (SKILL.md + scripts/) pro Claude Code, Codex, Gemini CLI, GitHub Copilot nebo Cursor.

    python instaluj_skill.py                              # Claude Code, pro všechny projekty
    python instaluj_skill.py --pro codex                  # jiný nástroj: codex, gemini, copilot, cursor
    python instaluj_skill.py --pro vse                    # všechny najednou
    python instaluj_skill.py --pro claude --projekt .     # jen do jednoho projektu (jde dát do Gitu pro tým)
    python instaluj_skill.py --slozka "D:/skills"         # kamkoli jinam, pro další nástroje se SKILL.md

Codex, Gemini CLI, GitHub Copilot i Cursor čtou společnou složku .agents/skills, Claude Code má .claude/skills.
Po změně skriptů spusť instalaci znovu; kdo mění repo, spustí i --balicek (kopie skriptů ve skills/ pro plugin a npx skills).
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

import jazyk
from jazyk import L

POPIS_EN = """Installs the pbip-audit skill (SKILL.md + scripts/) for Claude Code, Codex, Gemini CLI, GitHub Copilot or Cursor.

    python instaluj_skill.py                              # Claude Code, for all projects
    python instaluj_skill.py --for codex                  # another tool: codex, gemini, copilot, cursor
    python instaluj_skill.py --for all                    # all of them
    python instaluj_skill.py --for claude --project .     # a single project only (can be committed for the team)
    python instaluj_skill.py --folder "D:/skills"         # anywhere else, for other tools that read SKILL.md

Codex, Gemini CLI, GitHub Copilot and Cursor read the shared folder .agents/skills, Claude Code has .claude/skills.
"""
NAZEV = "pbip-audit"
ZDROJ = Path(__file__).resolve().parent
SKILL = ZDROJ / "skills" / NAZEV
# nástroj -> (jméno, složka pod domovem nebo projektem)
NASTROJE = {"claude": ("Claude Code", ".claude"), "codex": ("Codex", ".agents"), "gemini": ("Gemini CLI", ".agents"),
            "copilot": ("GitHub Copilot", ".agents"), "cursor": ("Cursor", ".agents")}


def skripty() -> list[Path]:
    """Vše, co skill potřebuje k běhu: všechny skripty kromě tohoto a vzory nastavení."""
    return sorted(f for f in [*ZDROJ.glob("*.py"), *ZDROJ.glob("*.json")] if f.name != Path(__file__).name)


def zkopiruj(cil: Path) -> None:
    """SKILL.md + scripts/ do složky cil; cizí soubory v ní nechá být."""
    (cil / "scripts").mkdir(parents=True, exist_ok=True)
    if cil.resolve() != SKILL.resolve():
        shutil.copy2(SKILL / "SKILL.md", cil / "SKILL.md")
    for f in skripty():
        shutil.copy2(f, cil / "scripts" / f.name)


def cile(pro: list[str], projekt: str | None) -> dict[Path, list[str]]:
    """Cílová složka -> jména nástrojů, které ji čtou."""
    out: dict[Path, list[str]] = {}
    for n in NASTROJE if {"vse", "all"} & set(pro) else dict.fromkeys(pro):
        jmeno, podslozka = NASTROJE[n]
        koren = Path(projekt).expanduser().resolve() / podslozka if projekt else Path.home() / podslozka
        if n == "claude" and not projekt and os.environ.get("CLAUDE_CONFIG_DIR"):
            koren = Path(os.environ["CLAUDE_CONFIG_DIR"])
        out.setdefault(koren / "skills" / NAZEV, []).append(jmeno)
    return out


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    for i, x in enumerate(argv):                                                 # jazyk dřív, než vznikne nápověda
        if x in ("--lang", "--jazyk") and argv[i + 1:] and argv[i + 1] in jazyk.JAZYKY:
            jazyk.nastav(argv[i + 1])
    for proud in (sys.stdout, sys.stderr):
        if hasattr(proud, "reconfigure"):
            proud.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=L(__doc__, POPIS_EN), formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(*jazyk.volby("--pro", "--for"), dest="pro", nargs="+", choices=[*NASTROJE, "vse", "all"], metavar=L("NASTROJ", "TOOL"),
                    help=L("claude (výchozí), codex, gemini, copilot, cursor nebo vse", "claude (default), codex, gemini, copilot, cursor or all"))
    ap.add_argument(*jazyk.volby("--projekt", "--project"), dest="projekt", metavar=L("SLOZKA", "FOLDER"),
                    help=L("instalovat jen do tohoto projektu, ne pro uživatele", "install into this project only, not for the user"))
    ap.add_argument(*jazyk.volby("--slozka", "--folder"), dest="slozka", metavar=L("SLOZKA", "FOLDER"),
                    help=L("vlastní složka se skilly (vznikne v ní pbip-audit)", "your own skills folder (pbip-audit is created in it)"))
    ap.add_argument(*jazyk.volby("--balicek", "--bundle"), dest="balicek", action="store_true",
                    help=L("pro vývoj: obnovit kopii skriptů ve skills/pbip-audit", "for development: refresh the script copy in skills/pbip-audit"))
    ap.add_argument(*jazyk.volby("--jazyk", "--lang"), dest="lang", choices=jazyk.JAZYKY, help=L("jazyk výpisů", "output language"))
    a = ap.parse_args(argv)
    if a.slozka and a.projekt:
        ap.error(L("zadej buď --projekt, nebo --slozka", "use either --project or --folder"))
    if a.projekt and not Path(a.projekt).expanduser().is_dir():
        ap.error(L(f"složka projektu neexistuje: {a.projekt}", f"project folder not found: {a.projekt}"))
    if a.balicek:
        zkopiruj(SKILL)
        print(L(f"Kopie skriptů obnovena: {SKILL / 'scripts'}", f"Script copy refreshed: {SKILL / 'scripts'}"))
        return
    kam = {} if a.slozka and not a.pro else cile(a.pro or ["claude"], a.projekt)
    if a.slozka:
        kam[Path(a.slozka).expanduser().resolve() / NAZEV] = [L("vlastní složka", "your folder")]
    for cil, jmena in kam.items():
        zkopiruj(cil)
        print(L(f"Skill nainstalován ({', '.join(jmena)}): {cil}", f"Skill installed ({', '.join(jmena)}): {cil}"))
    print(L("Spusť nástroj znovu a napiš třeba: „Zkontroluj mi Power BI report v <cesta>“.",
            'Restart the tool and say, for example: "Check my Power BI report in <path>".'))


if __name__ == "__main__":
    main()
