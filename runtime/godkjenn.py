"""
Se og godkjenn forslag fra agentene.

    python runtime/godkjenn.py                  vis alle forslag som venter
    python runtime/godkjenn.py vis <id>         vis hele forslaget
    python runtime/godkjenn.py ja <id> [<id>]   godkjenn
    python runtime/godkjenn.py nei <id> "grunn" avvis, med grunn agentbyggeren kan lære av

Godkjente forslag utføres ved agentens neste kjøring, eller med en gang med
    python runtime/runner.py <agent> --kun-forslag
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import risiko  # noqa: E402

ROT = Path(__file__).resolve().parent.parent


def finn(fid: str) -> dict:
    treff = [f for f in risiko.hent_forslag(ROT) if f["id"].startswith(fid)]
    if len(treff) != 1:
        sys.exit(f"Fant {len(treff)} forslag som starter med {fid}")
    return treff[0]


def kort(f: dict) -> str:
    inp = json.dumps(f["input"], ensure_ascii=False)
    return f"{f['id']}  {f['agent']:20} {f['nivå']}  {f['verktøy']}\n    {inp[:160]}"


def main():
    a = sys.argv[1:]
    if not a:
        venter = risiko.hent_forslag(ROT, status="venter")
        if not venter:
            print("Ingen forslag venter.")
        for f in venter:
            print(kort(f))
        return

    kommando, rest = a[0], a[1:]
    if kommando == "vis":
        f = finn(rest[0])
        f.pop("_fil", None)
        print(json.dumps(f, ensure_ascii=False, indent=2))
    elif kommando == "ja":
        for fid in rest:
            f = finn(fid)
            risiko.sett_status(f, "godkjent")
            print(f"Godkjent {f['id']}")
    elif kommando == "nei":
        f = finn(rest[0])
        grunn = " ".join(rest[1:])
        risiko.sett_status(f, "avvist", grunn)
        logg = ROT / "agenter" / f["agent"] / "logg.md"
        if logg.exists():
            with logg.open("a", encoding="utf-8") as fil:
                fil.write(f"- TILBAKEMELDING | forslag {f['id']} ({f['verktøy']}) avvist av Ulrik: {grunn}\n")
        print(f"Avvist {f['id']}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
