"""Tester for risikosperren. Kjør: python runtime/test_risiko.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from risiko import (  # noqa: E402
    AVVIS, FORSLAG, TILLAT, R0, R1, R2, R3, AgentConfig, Godkjent, klassifiser, vurder,
)

ROT = Path(__file__).resolve().parent.parent

GMAIL = [
    "mcp__gmail__search_threads", "mcp__gmail__get_thread", "mcp__gmail__label_thread",
    "mcp__gmail__create_draft", "mcp__gmail__send_message", "mcp__gmail__trash_thread",
    "mcp__gmail__delete_draft",
]


def cfg(autonomi="A2", **kw):
    return AgentConfig(navn="test", autonomi=autonomi, verktoy=GMAIL + ["Read", "Write"], **kw)


feil = 0


def sjekk(navn, faktisk, forventet):
    global feil
    ok = faktisk == forventet
    feil += not ok
    print(f"{'OK  ' if ok else 'FEIL'} {navn}: {faktisk}" + ("" if ok else f" (forventet {forventet})"))


c = cfg()
# Klassifisering
sjekk("søk er R0", klassifiser("mcp__gmail__search_threads", c), R0)
sjekk("utkast er R1", klassifiser("mcp__gmail__create_draft", c), R1)
sjekk("etikett er R2", klassifiser("mcp__gmail__label_thread", c), R2)
sjekk("sende er R3", klassifiser("mcp__gmail__send_message", c), R3)
sjekk("slette utkast er R3", klassifiser("mcp__gmail__delete_draft", c), R3)
sjekk("ukjent er R3", klassifiser("mcp__noe__frobnicate", c), R3)
sjekk("Bash er R3", klassifiser("Bash", c), R3)
sjekk("get_thread er R0 (ikke lurt av 'thread')", klassifiser("mcp__gmail__get_thread", c), R0)
sjekk("camelCase sendEmail er R3", klassifiser("mcp__x__sendEmail", c), R3)
sjekk("bindestrek mcp-tv-delete-alert er R3", klassifiser("mcp__tv__mcp-tv-delete-alert", c), R3)
sjekk("untrash er ukjent og dermed R3", klassifiser("mcp__gmail__untrash_thread", c), R3)
sjekk("kalender create_event er R2", klassifiser("mcp__cal__create_event", c), R2)
sjekk("overstyring i config", klassifiser("mcp__gmail__label_thread", cfg(risiko={"mcp__gmail__label_*": R3})), R3)

# A1
a1 = cfg("A1")
sjekk("A1 søk", vurder("mcp__gmail__search_threads", {}, a1, ROT).utfall, TILLAT)
sjekk("A1 utkast", vurder("mcp__gmail__create_draft", {}, a1, ROT).utfall, TILLAT)
sjekk("A1 etikett blir forslag", vurder("mcp__gmail__label_thread", {}, a1, ROT).utfall, FORSLAG)
sjekk("A1 sende blir forslag", vurder("mcp__gmail__send_message", {}, a1, ROT).utfall, FORSLAG)

# A2
sjekk("A2 etikett", vurder("mcp__gmail__label_thread", {}, c, ROT).utfall, TILLAT)
sjekk("A2 sende blir forslag", vurder("mcp__gmail__send_message", {}, c, ROT).utfall, FORSLAG)
sjekk("A2 søppel blir forslag", vurder("mcp__gmail__trash_thread", {}, c, ROT).utfall, FORSLAG)

# A3
a3 = cfg("A3", a3_handlinger=["mcp__gmail__send_message"])
sjekk("A3 sende i a3-listen", vurder("mcp__gmail__send_message", {}, a3, ROT).utfall, TILLAT)
sjekk("A3 søppel utenfor listen", vurder("mcp__gmail__trash_thread", {}, a3, ROT).utfall, FORSLAG)
sjekk("A2 med a3-liste gir ikke tilgang", vurder("mcp__gmail__send_message", {}, cfg("A2", a3_handlinger=["mcp__gmail__send_message"]), ROT).utfall, FORSLAG)

# Kall som berører andre
k = AgentConfig(navn="test", autonomi="A2", verktoy=["mcp__cal__create_event"])
sjekk("hendelse bare for meg kjører", vurder("mcp__cal__create_event", {"summary": "Frist"}, k, ROT).utfall, TILLAT)
sjekk("hendelse med deltakere blir forslag", vurder("mcp__cal__create_event", {"summary": "Møte", "attendees": ["a@b.no"]}, k, ROT).utfall, FORSLAG)
sjekk("nøstet mottaker blir forslag", vurder("mcp__cal__create_event", {"event": {"attendees": [{"email": "a@b.no"}]}}, k, ROT).utfall, FORSLAG)
sjekk("tom deltakerliste kjører", vurder("mcp__cal__create_event", {"summary": "x", "attendees": []}, k, ROT).utfall, TILLAT)

# Verktøyliste
sjekk("verktøy utenfor listen avvises", vurder("mcp__calendar__create_event", {}, c, ROT).utfall, AVVIS)
sjekk("Bash utenfor listen avvises", vurder("Bash", {"command": "ls"}, c, ROT).utfall, AVVIS)

# Filskriving
sjekk("skrive i egen mappe", vurder("Write", {"file_path": "agenter/test/notat.md"}, c, ROT).utfall, TILLAT)
sjekk("skrive utenfor mappen", vurder("Write", {"file_path": "runtime/risiko.py"}, c, ROT).utfall, AVVIS)
sjekk("snike seg ut med ..", vurder("Write", {"file_path": "agenter/test/../../runtime/x.py"}, c, ROT).utfall, AVVIS)

# Godkjent forslag
g = Godkjent(id="x", verktoy="mcp__gmail__send_message", input={"to": "a@b.no", "body": "hei"})
sjekk("godkjent kall slipper gjennom", vurder("mcp__gmail__send_message", {"to": "a@b.no", "body": "hei"}, c, ROT, g).utfall, TILLAT)
sjekk("endret input stoppes", vurder("mcp__gmail__send_message", {"to": "c@d.no", "body": "hei"}, c, ROT, g).utfall, AVVIS)
sjekk("annet verktøy stoppes", vurder("mcp__gmail__search_threads", {}, c, ROT, g).utfall, AVVIS)

print(f"\n{'Alle tester bestått' if feil == 0 else f'{feil} tester feilet'}")
sys.exit(1 if feil else 0)
