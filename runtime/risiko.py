"""
Risikosperre for agentene.

All sikkerhet ligger her, i kode, ikke i prompten. Hvert verktøykall en agent
prøver å gjøre, går gjennom `vurder()` før det får kjøre.

Risikonivåer
    R0 Lese            hente, søke, lese
    R1 Utkast          lage utkast og forslag som Ulrik ser før noe går ut
    R2 Kan angres      merke, flytte, opprette ting bare for Ulrik
    R3 Kan ikke angres sende, slette, invitere, betale, dele

Autonominivåer
    A1  R0 og R1 kjører. R2 og R3 blir forslag.
    A2  R0 til R2 kjører. R3 blir forslag.
    A3  Som A2, men R3-verktøy som står i `a3_handlinger` kjører.

Ukjente verktøy regnes alltid som R3. Det er bedre at en agent spør
en gang for mye enn at den sender noe den ikke skulle.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

R0, R1, R2, R3 = "R0", "R1", "R2", "R3"

TILLAT, FORSLAG, AVVIS = "tillat", "forslag", "avvis"

# Innebygde verktøy i Claude Agent SDK
STANDARD: dict[str, str] = {
    "Read": R0,
    "Glob": R0,
    "Grep": R0,
    "WebSearch": R0,
    "WebFetch": R0,
    "TodoWrite": R0,
    "Write": R2,
    "Edit": R2,
    "MultiEdit": R2,
    "NotebookEdit": R2,
    "Bash": R3,
}

FILVERKTOY = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

# Ord i navnet på MCP-verktøy. Navnet deles opp i ord (label_thread -> label, thread),
# så "thread" ikke blir lest som "read". Sjekkes i rekkefølge, første treff gjelder.
# R3 sjekkes først, så "delete_draft" blir R3 og ikke R1.
ORD: list[tuple[str, set[str]]] = [
    (R3, {"send", "delete", "trash", "remove", "forward", "reply", "share", "unshare",
          "invite", "respond", "pay", "payment", "transfer", "publish", "post",
          "purchase", "spam", "permission", "permissions", "execute", "run"}),
    (R1, {"draft", "drafts"}),
    (R0, {"search", "list", "get", "read", "fetch", "lookup", "query", "download",
          "find", "view"}),
    (R2, {"label", "labels", "unlabel", "create", "update", "move", "copy", "append",
          "insert", "add", "upload", "rename"}),
]


def _ord(navn: str) -> set[str]:
    navn = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", navn)
    return {o for o in re.split(r"[^a-zA-Z0-9]+", navn.lower()) if o}


@dataclass
class AgentConfig:
    navn: str
    autonomi: str = "A1"
    verktoy: list[str] = field(default_factory=list)
    risiko: dict[str, str] = field(default_factory=dict)
    a3_handlinger: list[str] = field(default_factory=list)
    skrivbare_mapper: list[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.skrivbare_mapper:
            self.skrivbare_mapper = [f"agenter/{self.navn}"]

    @classmethod
    def fra_dict(cls, d: dict) -> "AgentConfig":
        return cls(
            navn=d["navn"],
            autonomi=d.get("autonomi", "A1"),
            verktoy=list(d.get("verktøy", [])),
            risiko=dict(d.get("risiko", {}) or {}),
            a3_handlinger=list(d.get("a3_handlinger", []) or []),
            skrivbare_mapper=list(d.get("skrivbare_mapper") or []),
        )


@dataclass
class Godkjent:
    """Ett konkret verktøykall Ulrik har godkjent. Bare nøyaktig dette slipper gjennom."""
    id: str
    verktoy: str
    input: dict


@dataclass
class Beslutning:
    utfall: str  # tillat | forslag | avvis
    niva: str
    grunn: str


def _treff(navn: str, monstre: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(navn.lower(), m.lower()) for m in monstre)


def klassifiser(verktoy: str, cfg: AgentConfig) -> str:
    # 1. Overstyring i agentens config vinner
    for monster, niva in cfg.risiko.items():
        if fnmatch.fnmatchcase(verktoy, monster):
            return niva
    # 2. Innebygde verktøy
    if verktoy in STANDARD:
        return STANDARD[verktoy]
    # 3. MCP-verktøy etter ordene i navnet (mcp__server__verktøy, vi ser på siste del)
    ord_i_navn = _ord(verktoy.split("__")[-1])
    for niva, ordliste in ORD:
        if ord_i_navn & ordliste:
            return niva
    # 4. Ukjent er farlig
    return R3


MOTTAKERFELT = {"to", "cc", "bcc", "recipient", "recipients", "attendees", "guests",
                "invitees", "emails", "email_addresses", "share_with", "users"}


def _berorer_andre(input: dict) -> bool:
    """Sant hvis input har mottakere eller deltakere, også nøstet i underobjekter."""
    def sok(v) -> bool:
        if isinstance(v, dict):
            for k, u in v.items():
                if k.lower() in MOTTAKERFELT and u not in (None, "", [], {}):
                    return True
                if sok(u):
                    return True
        elif isinstance(v, list):
            return any(sok(u) for u in v)
        return False
    return sok(input or {})


def _innenfor(sti: str, mapper: list[str], rot: Path) -> bool:
    if not sti:
        return False
    p = (rot / sti).resolve() if not os.path.isabs(sti) else Path(sti).resolve()
    for m in mapper:
        base = (rot / m).resolve()
        if p == base or base in p.parents:
            return True
    return False


def vurder(verktoy: str, input: dict, cfg: AgentConfig, rot: Path,
           godkjent: Godkjent | None = None) -> Beslutning:
    # Modus for å utføre ett godkjent forslag: bare nøyaktig det kallet slipper gjennom
    if godkjent is not None:
        if verktoy == godkjent.verktoy and input == godkjent.input:
            return Beslutning(TILLAT, klassifiser(verktoy, cfg), f"godkjent av Ulrik ({godkjent.id})")
        return Beslutning(AVVIS, klassifiser(verktoy, cfg),
                          "Denne kjøringen skal bare utføre det godkjente kallet, ingenting annet.")

    if not any(fnmatch.fnmatchcase(verktoy, m) for m in cfg.verktoy):
        return Beslutning(AVVIS, klassifiser(verktoy, cfg),
                          f"{verktoy} står ikke i verktøylisten til agenten.")

    niva = klassifiser(verktoy, cfg)

    # Berører kallet andre mennesker, er det R3 uansett hva verktøyet heter
    if niva != R3 and _berorer_andre(input):
        niva = R3

    if verktoy in FILVERKTOY:
        sti = input.get("file_path") or input.get("notebook_path") or ""
        if not _innenfor(sti, cfg.skrivbare_mapper, rot):
            return Beslutning(AVVIS, niva,
                              f"Kan bare skrive i {', '.join(cfg.skrivbare_mapper)}.")

    if niva in (R0, R1):
        return Beslutning(TILLAT, niva, "lese eller utkast")
    if niva == R2:
        if cfg.autonomi == "A1":
            return Beslutning(FORSLAG, niva, "A1: endringer krever godkjenning")
        return Beslutning(TILLAT, niva, "kan angres, logges")
    # R3
    if cfg.autonomi == "A3" and any(fnmatch.fnmatchcase(verktoy, m) for m in cfg.a3_handlinger):
        return Beslutning(TILLAT, niva, "A3: opptjent autonomi for denne handlingen")
    return Beslutning(FORSLAG, niva, "kan ikke angres, krever godkjenning")


# ---------- Forslag ----------

def forslag_mappe(rot: Path, agent: str) -> Path:
    m = rot / "forslag" / agent
    m.mkdir(parents=True, exist_ok=True)
    return m


def lagre_forslag(rot: Path, agent: str, verktoy: str, input: dict, niva: str, grunn: str) -> str:
    tid = datetime.now().strftime("%Y%m%d-%H%M%S")
    kort = hashlib.sha1(json.dumps([verktoy, input], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:6]
    fid = f"{tid}-{kort}"
    data = {
        "id": fid,
        "agent": agent,
        "opprettet": datetime.now().isoformat(timespec="seconds"),
        "verktøy": verktoy,
        "input": input,
        "nivå": niva,
        "grunn": grunn,
        "status": "venter",
    }
    (forslag_mappe(rot, agent) / f"{fid}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return fid


def hent_forslag(rot: Path, agent: str | None = None, status: str | None = None) -> list[dict]:
    base = rot / "forslag"
    if not base.exists():
        return []
    mapper = [base / agent] if agent else [p for p in base.iterdir() if p.is_dir()]
    ut = []
    for m in mapper:
        if not m.exists():
            continue
        for f in sorted(m.glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            d["_fil"] = str(f)
            if status is None or d.get("status") == status:
                ut.append(d)
    return ut


def sett_status(forslag: dict, status: str, merknad: str = "") -> None:
    f = Path(forslag["_fil"])
    d = json.loads(f.read_text(encoding="utf-8"))
    d["status"] = status
    d[f"{status}_tid"] = datetime.now().isoformat(timespec="seconds")
    if merknad:
        d["merknad"] = merknad
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
