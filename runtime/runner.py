"""
Felles motor for alle agentene.

    python runtime/runner.py <agent>                    kjør med standardoppgaven fra config
    python runtime/runner.py <agent> --oppgave "..."    kjør med en egen oppgave
    python runtime/runner.py <agent> --tørrkjøring      vis oppsett og risiko uten å kalle modellen
    python runtime/runner.py <agent> --kun-forslag      utfør bare godkjente forslag

Hver kjøring:
1. Utfører forslag Ulrik har godkjent siden sist (ett og ett, bare nøyaktig det kallet)
2. Kjører selve oppgaven med risikosperren aktiv
3. Lagrer nye forslag i forslag/<agent>/
4. Skriver detaljlogg til logger/<agent>/ og én linje i agenter/<agent>/logg.md
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import risiko  # noqa: E402

from claude_agent_sdk import (  # noqa: E402
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    ResultMessage,
    TextBlock,
)

ROT = Path(__file__).resolve().parent.parent

STANDARD_MODELL = "claude-sonnet-5-5"

RUNTIME_INSTRUKS = """
## Slik fungerer miljøet ditt
- Du kjører uten at Ulrik ser på. Ingen kan svare på spørsmål underveis.
- Noen handlinger blir stoppet av en risikosperre og lagret som forslag til Ulrik.
  Når det skjer, ikke prøv igjen og ikke finn en omvei. Gå videre med resten av oppgaven.
- Er noe uklart, gjør det trygge valget og skriv det i sluttrapporten.
- Avslutt alltid med en kort sluttrapport: hva du gjorde, hva som ble forslag,
  hva som var uklart, og hvilke playbook-punkter (P-xxx) du brukte.
""".strip()


# ---------- Oppsett ----------

def les_config(agent: str) -> dict:
    sti = ROT / "agenter" / agent / "config.yaml"
    if not sti.exists():
        sys.exit(f"Fant ikke {sti}")
    cfg = yaml.safe_load(sti.read_text(encoding="utf-8"))
    cfg.setdefault("navn", agent)
    return cfg


def _uten_frontmatter(tekst: str) -> str:
    return re.sub(r"\A---\n.*?\n---\n", "", tekst, flags=re.S).strip()


def bygg_systemprompt(agent: str) -> str:
    mappe = ROT / "agenter" / agent
    deler = []
    for fil, tittel in [("agent.md", None), ("kontrakt.md", "Kontrakt"), ("playbook.md", "Playbook")]:
        p = mappe / fil
        if p.exists():
            innhold = _uten_frontmatter(p.read_text(encoding="utf-8"))
            deler.append(innhold if tittel is None else f"# {tittel}\n\n{innhold}")
    deler.append(RUNTIME_INSTRUKS)
    deler.append(f"Dato i dag: {datetime.now().strftime('%Y-%m-%d')} (Europe/Oslo)")
    return "\n\n".join(deler)


def _utvid_env(verdi):
    """Bytter ${NAVN} med miljøvariabler, så tokens aldri ligger i config."""
    if isinstance(verdi, str):
        return re.sub(r"\$\{(\w+)\}", lambda m: os.environ.get(m.group(1), ""), verdi)
    if isinstance(verdi, dict):
        return {k: _utvid_env(v) for k, v in verdi.items()}
    if isinstance(verdi, list):
        return [_utvid_env(v) for v in verdi]
    return verdi


# ---------- Logging ----------

class Logg:
    def __init__(self, agent: str):
        self.agent = agent
        mappe = ROT / "logger" / agent
        mappe.mkdir(parents=True, exist_ok=True)
        self.fil = mappe / f"{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.jsonl"
        self.forslag: list[str] = []
        self.avvist: list[str] = []
        self.utfort: list[str] = []

    def skriv(self, hendelse: str, **data):
        rad = {"tid": datetime.now().isoformat(timespec="seconds"), "hendelse": hendelse, **data}
        with self.fil.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rad, ensure_ascii=False, default=str) + "\n")


def skriv_logglinje(agent: str, oppgave: str, resultat: str, logg: Logg, kost: float | None, merknad: str):
    sti = ROT / "agenter" / agent / "logg.md"
    if not sti.exists():
        sti.write_text(f"# Logg for {agent}\n\n", encoding="utf-8")
    merknad = " ".join(merknad.split())[:300]
    linje = (
        f"- {datetime.now().strftime('%Y-%m-%d %H:%M')} | oppgave: {oppgave[:80]} | resultat: {resultat}"
        f" | utført: {len(logg.utfort)} | forslag: {len(logg.forslag)} | avvist: {len(logg.avvist)}"
        f" | kostnad: {kost if kost is not None else '?'} USD | merknad: {merknad}\n"
    )
    with sti.open("a", encoding="utf-8") as f:
        f.write(linje)


# ---------- Hooks ----------

def lag_hooks(cfg_r: risiko.AgentConfig, logg: Logg, godkjent: risiko.Godkjent | None = None):
    async def for_verktoy(inp, tool_use_id, ctx):
        navn = inp["tool_name"]
        data = inp.get("tool_input", {}) or {}
        b = risiko.vurder(navn, data, cfg_r, ROT, godkjent)
        logg.skriv("vurdering", verktøy=navn, nivå=b.niva, utfall=b.utfall, grunn=b.grunn, input=data)

        if b.utfall == risiko.TILLAT:
            logg.utfort.append(navn)
            return {"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "permissionDecisionReason": b.grunn,
            }}

        if b.utfall == risiko.FORSLAG:
            fid = risiko.lagre_forslag(ROT, cfg_r.navn, navn, data, b.niva, b.grunn)
            logg.forslag.append(fid)
            grunn = (f"Stoppet av risikosperren ({b.niva}) og lagret som forslag {fid} til Ulrik. "
                     "Ikke prøv igjen. Gå videre med resten av oppgaven.")
        else:
            logg.avvist.append(navn)
            grunn = f"Avvist av risikosperren. {b.grunn}"

        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": grunn,
        }}

    async def etter_verktoy(inp, tool_use_id, ctx):
        logg.skriv("resultat", verktøy=inp.get("tool_name"),
                   svar=str(inp.get("tool_response", ""))[:2000])
        return {}

    return {
        "PreToolUse": [HookMatcher(matcher=None, hooks=[for_verktoy])],
        "PostToolUse": [HookMatcher(matcher=None, hooks=[etter_verktoy])],
    }


def lag_options(cfg: dict, cfg_r: risiko.AgentConfig, logg: Logg, systemprompt: str,
                godkjent: risiko.Godkjent | None = None) -> ClaudeAgentOptions:
    innebygde = [v for v in cfg_r.verktoy if not v.startswith("mcp__")]
    return ClaudeAgentOptions(
        model=cfg.get("modell", STANDARD_MODELL),
        system_prompt=systemprompt,
        tools=innebygde,                         # bare innebygde verktøy agenten skal ha
        mcp_servers=_utvid_env(cfg.get("mcp_servere", {}) or {}),
        strict_mcp_config=True,                  # ingen MCP-servere utenom de i config
        permission_mode="dontAsk",               # alt som ikke er tillatt, avvises
        hooks=lag_hooks(cfg_r, logg, godkjent),
        max_turns=cfg.get("maks_steg", 30) if godkjent is None else 5,
        max_budget_usd=cfg.get("maks_kostnad_usd", 1.0) if godkjent is None else 0.2,
        cwd=str(ROT),
        setting_sources=[],                      # les ikke lokale Claude-innstillinger
    )


# ---------- Kjøring ----------

async def kjor_okt(options: ClaudeAgentOptions, prompt: str, logg: Logg) -> tuple[ResultMessage | None, str]:
    sluttekst = ""
    resultat = None
    async with ClaudeSDKClient(options=options) as klient:
        await klient.query(prompt)
        async for melding in klient.receive_response():
            if isinstance(melding, AssistantMessage):
                for blokk in melding.content:
                    if isinstance(blokk, TextBlock):
                        sluttekst = blokk.text
            elif isinstance(melding, ResultMessage):
                resultat = melding
                logg.skriv("slutt", subtype=melding.subtype, feil=melding.is_error,
                           steg=melding.num_turns, kostnad=melding.total_cost_usd,
                           stopp=melding.stop_reason)
    return resultat, (resultat.result if resultat and resultat.result else sluttekst)


async def utfor_godkjente(agent: str, cfg: dict, cfg_r: risiko.AgentConfig, logg: Logg) -> float:
    kost = 0.0
    for f in risiko.hent_forslag(ROT, agent, status="godkjent"):
        g = risiko.Godkjent(id=f["id"], verktoy=f["verktøy"], input=f["input"])
        prompt = (
            "Utfør nøyaktig ett verktøykall og ingenting annet. "
            f"Verktøy: {g.verktoy}\nInput (bruk eksakt dette):\n"
            f"{json.dumps(g.input, ensure_ascii=False, indent=2)}\n"
            "Svar deretter med OK eller FEIL og én setning om hvorfor."
        )
        foer = len(logg.utfort)
        opts = lag_options(cfg, cfg_r, logg, "Du utfører én forhåndsgodkjent handling.", godkjent=g)
        res, tekst = await kjor_okt(opts, prompt, logg)
        kost += (res.total_cost_usd or 0) if res else 0
        ok = len(logg.utfort) > foer and res is not None and not res.is_error
        risiko.sett_status(f, "utført" if ok else "feilet", tekst[:300])
        logg.skriv("godkjent_forslag", id=g.id, ok=ok)
        print(f"  forslag {g.id}: {'utført' if ok else 'feilet'}")
    return kost


def torrkjoring(agent: str, cfg: dict, cfg_r: risiko.AgentConfig):
    print(f"Agent:     {agent}")
    print(f"Modell:    {cfg.get('modell', STANDARD_MODELL)}")
    print(f"Autonomi:  {cfg_r.autonomi}")
    print(f"Budsjett:  {cfg.get('maks_steg', 30)} steg, {cfg.get('maks_kostnad_usd', 1.0)} USD")
    print(f"Skriver i: {', '.join(cfg_r.skrivbare_mapper)}")
    print(f"MCP:       {', '.join((cfg.get('mcp_servere') or {}).keys()) or 'ingen'}")
    print("\nVerktøy og hva risikosperren gjør med dem:")
    for v in cfg_r.verktoy:
        niva = risiko.klassifiser(v, cfg_r)
        if niva in (risiko.R0, risiko.R1):
            utfall = "kjører"
        elif niva == risiko.R2:
            utfall = "forslag" if cfg_r.autonomi == "A1" else "kjører, logges"
        else:
            utfall = "kjører (A3)" if (cfg_r.autonomi == "A3" and v in cfg_r.a3_handlinger) else "forslag"
        print(f"  {niva}  {v:45} {utfall}")
    venter = risiko.hent_forslag(ROT, agent, status="venter")
    godkj = risiko.hent_forslag(ROT, agent, status="godkjent")
    print(f"\nForslag: {len(venter)} venter, {len(godkj)} godkjent og klare")
    sp = bygg_systemprompt(agent)
    print(f"Systemprompt: {len(sp)} tegn")
    print(f"Oppgave: {cfg.get('oppgave', '(ingen standardoppgave)')}")


async def main():
    ap = argparse.ArgumentParser(description="Kjør en agent med risikosperre")
    ap.add_argument("agent")
    ap.add_argument("--oppgave")
    ap.add_argument("--tørrkjøring", "--torrkjoring", dest="torr", action="store_true")
    ap.add_argument("--kun-forslag", action="store_true")
    a = ap.parse_args()

    cfg = les_config(a.agent)
    cfg_r = risiko.AgentConfig.fra_dict(cfg)

    if a.torr:
        torrkjoring(a.agent, cfg, cfg_r)
        return

    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Mangler ANTHROPIC_API_KEY")

    logg = Logg(a.agent)
    kost = await utfor_godkjente(a.agent, cfg, cfg_r, logg)

    if a.kun_forslag:
        return

    oppgave = a.oppgave or cfg.get("oppgave")
    if not oppgave:
        sys.exit("Ingen oppgave. Bruk --oppgave eller sett 'oppgave' i config.yaml")

    # Startsjekk: et billig script avgjør om modellen i det hele tatt skal startes.
    # Exit-kode 0 betyr at det er noe å gjøre, alt annet betyr hopp over.
    sjekk = cfg.get("startsjekk")
    if sjekk and not a.oppgave:
        r = subprocess.run(sjekk, shell=True, cwd=ROT)
        if r.returncode != 0:
            logg.skriv("startsjekk", resultat="ingenting å gjøre")
            skriv_logglinje(a.agent, oppgave, "ingenting å gjøre", logg, kost, "startsjekk")
            print("Ingenting å gjøre.")
            return

    logg.skriv("start", oppgave=oppgave, modell=cfg.get("modell", STANDARD_MODELL))
    opts = lag_options(cfg, cfg_r, logg, bygg_systemprompt(a.agent))
    try:
        res, tekst = await kjor_okt(opts, oppgave, logg)
    except Exception as e:  # noqa: BLE001
        logg.skriv("krasj", feil=repr(e))
        skriv_logglinje(a.agent, oppgave, "feil", logg, kost, f"krasj: {e!r}")
        raise

    kost += (res.total_cost_usd or 0) if res else 0
    if res is None:
        utfall = "feil"
    elif res.subtype.startswith("error_max"):
        utfall = "delvis"   # stoppet av steg- eller kostnadsgrensen
    elif res.is_error:
        utfall = "feil"
    else:
        utfall = "ok"
    skriv_logglinje(a.agent, oppgave, utfall, logg, round(kost, 4), tekst)

    print(tekst)
    if logg.forslag:
        print(f"\n{len(logg.forslag)} nye forslag venter. Se: python runtime/godkjenn.py")
    if utfall == "feil":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
