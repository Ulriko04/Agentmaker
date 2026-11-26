"""
Sjekker at en agentmappe holder takene, så den ikke blir dyr å kjøre.

    python verktoy/sjekk.py <agentnavn>
"""

import re
import sys
from pathlib import Path

ROT = Path(__file__).resolve().parent.parent

TAK_ORD = {"agent.md": 400, "kontrakt.md": 400}
TAK_PUNKTER = 15
PAKREVD = ["agent.md", "kontrakt.md", "playbook.md", "config.yaml", "planlagt.md"]


def ord_i(tekst: str) -> int:
    tekst = re.sub(r"\A---\n.*?\n---\n", "", tekst, flags=re.S)  # uten frontmatter
    return len(re.findall(r"\w+", tekst))


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    mappe = ROT / "agenter" / sys.argv[1]
    if not mappe.is_dir():
        sys.exit(f"Fant ikke {mappe}")

    feil, totalt = [], 0
    for fil in PAKREVD:
        if not (mappe / fil).exists():
            feil.append(f"mangler {fil}")

    for fil, tak in TAK_ORD.items():
        p = mappe / fil
        if p.exists():
            n = ord_i(p.read_text(encoding="utf-8"))
            totalt += n
            status = "ok" if n <= tak else "FOR LANG"
            print(f"{fil:14} {n:4} ord (tak {tak})  {status}")
            if n > tak:
                feil.append(f"{fil} har {n} ord, tak {tak}")

    p = mappe / "playbook.md"
    if p.exists():
        tekst = p.read_text(encoding="utf-8")
        punkter = re.findall(r"^\s*-\s*\[P-\d+\]", tekst, flags=re.M)
        n = ord_i(tekst)
        totalt += n
        status = "ok" if len(punkter) <= TAK_PUNKTER else "FOR MANGE"
        print(f"{'playbook.md':14} {len(punkter):4} punkter (tak {TAK_PUNKTER})  {status}")
        if len(punkter) > TAK_PUNKTER:
            feil.append(f"playbook har {len(punkter)} punkter, tak {TAK_PUNKTER}")

    p = mappe / "planlagt.md"
    if p.exists() and "{{" in p.read_text(encoding="utf-8"):
        feil.append("planlagt.md har plassholdere som ikke er fylt ut")

    print(f"\nLeses per kjøring: ca. {totalt} ord (ca. {int(totalt * 1.6)} tokens)")
    if feil:
        print("\nMå rettes:")
        for f in feil:
            print(f"  - {f}")
        sys.exit(1)
    print("Alt innenfor takene.")


if __name__ == "__main__":
    main()
