# Agentbygger

En enkel måte å lage agenter når et behov dukker opp, og la dem bli bedre av tilbakemelding. Ligger klar og koster ingenting før den brukes.

Bygd for å være billig. Den forrige fabrikken (Agentfabrikk) brukte rundt en million tokens per bygging, fordi den hadde sju subagenter, lange filer og la til en regel for hver lærdom. Her er det én skill, korte filer og faste tak.

## Fra behov til agent

1. Åpne mappen i Claude Code.
2. `/ny-agent <hva du trenger hjelp med>`
3. Svar på maks tre spørsmål. Holder et filter, et varsel eller en engangsforespørsel, sier den det i stedet for å bygge.
4. Lim inn teksten fra `agenter/<navn>/planlagt.md` som en planlagt oppgave i Claude.
5. Første uka går den på A1: bare lesing og utkast, alt annet blir forslag.
6. `/tilbakemelding <navn> <hva som var feil>` når noe bommer.
7. `/gjennomgang <navn>` etter en uke eller to. Løft til A2 når forslagene stemmer.

## Innhold

| Del | Hva |
|---|---|
| `.claude/skills/agentbygger/` | Skillen som bygger og tilpasser agenter. Kjører i samtalen, så den kan spørre deg direkte |
| `.claude/commands/` | `/ny-agent`, `/tilbakemelding`, `/gjennomgang` |
| `maler/` | Mal for agent, kontrakt og planlagt oppgave |
| `agenter/<navn>/` | Én mappe per agent: agent, kontrakt, playbook, config, planlagt, logg |
| `verktoy/sjekk.py` | Sjekker at en agent holder takene |
| `tester/fabrikk-testsett.md` | 10 bestillinger med fasit for å måle om byggeren blir bedre |
| `runtime/` | Runner med risikosperre i kode (Claude Agent SDK). Ligger klar til en agent må gjøre ting som ikke kan angres selv |

## Tak

Alt i agentmappen leses ved hver kjøring, så det holdes kort:
- `agent.md` og `kontrakt.md` maks 400 ord hver
- `playbook.md` maks 15 punkter. Ny lærdom erstatter eller slås sammen med gammel
- Startsjekk: hver agent sjekker billig om det er noe å gjøre før den leser resten

`python verktoy/sjekk.py <navn>` viser om en agent holder seg innenfor.

## Risiko og autonomi

| Nivå | Eksempel | A1 | A2 |
|---|---|---|---|
| R0 lese | søke, lese | kjører | kjører |
| R1 utkast | lage utkast | kjører | kjører |
| R2 kan angres, bare deg | etikett, hendelse uten gjester | forslag | kjører |
| R3 kan ikke angres eller berører andre | sende, slette, invitere, betale | forslag | forslag |

R3 uten godkjenning (A3) krever runneren i `runtime/`, der sperren ligger i kode. Se `runtime/` for bruk.

## Slik lærer agentene

```
kjøring -> logglinje -> /tilbakemelding eller /gjennomgang -> forslag til endring -> du sier ja -> playbook oppdateres
```

Playbooken endres med små endringer, aldri en omskriving, og hvert punkt har tellere for nyttig og skadelig.

## Runneren (senere)

```
pip install claude-agent-sdk pyyaml
python runtime/test_risiko.py
python runtime/runner.py <navn> --tørrkjøring
python runtime/runner.py <navn>
python runtime/godkjenn.py
```

Krever `config.yaml` med `mcp_servere`, API-nøkkel og egne MCP-koblinger, siden koblingene i Claude-appen ikke følger med. Mal for GitHub Actions ligger i `runtime/workflow-mal.yml`. Feltet `startsjekk` i config kan peke på et script, og agenten starter bare når scriptet returnerer 0.
