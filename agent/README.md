# RingSDR-agent

Første del av agenten som skal kjøre på hver mottakerplass (se `docs/agent.md`): den henter dagens ringer fra JSON-API-et på ringqso.no og regner ut hva mottakeren skal stilles inn på. Selve `tune`/`pcmcat` mot radiod kommer senere.

Bare Python-standardbiblioteket, Python 3.9 eller nyere.

## Bruk

```bash
cd agent
python3 -m ringsdr today            # dagens ringer
python3 -m ringsdr active           # ringene som pågår nå, med deltakerliste
python3 -m ringsdr ring 12          # ring 12 i dag (eller: ring 12 next / ring 12 2026-12-06)
python3 -m ringsdr today --watch    # oppdater fortløpende, aldri oftere enn hvert 5. sekund
```

`--path-param` bruker `v1.php?path=today` i stedet for `v1.php/today`.

Eksempel:

```
Tid       Frekvens  Modus     Status     Lytt Ring
19:00    3.650 MHz  SSB (lsb) planlagt   ja   Søndagsringen (#12)
```

«Lytt» betyr at mottakeren skal være stilt inn nå: ringen pågår, eller den er planlagt og starter om 5 minutter eller mindre.

Ringer utenfor 1–30 MHz, for eksempel på 2 m, hoppes over, fordi RX-888 bare dekker dette området (se `docs/maskinvare.md`). De vises med `nei*` og får ingen egen stream.

## Strømsparing

`python3 -m ringsdr power --watch` skrur radioen av når ingen ring går, og på igjen 10 minutter før neste. Den stopper `radiod@ringsdr-hf` med systemctl og, med `--usb-hub` og `--usb-port`, kutter den USB-strømmen til RX-888 med uhubctl. Radioen står på i 15 minutter etter siste ring og skrus bare av hvis den får stå av i minst 30 minutter.

```bash
python3 -m ringsdr power                  # vis om radioen skal stå på nå, og hvorfor
sudo python3 -m ringsdr power --watch --dry-run --usb-hub 1-1 --usb-port 2
```

Oppsett, systemd-tjeneste og hva du bør sjekke på huben står i `docs/strom.md`.

## Hvordan API-et brukes

- `GET /today`, `GET /active` og `GET /rings/{id}/{dato}` på `https://ringqso.no/api/v1.php`. Lesing krever ingen nøkkel, så agenten sender aldri `Authorization`.
- ETag fra hvert svar sendes tilbake i `If-None-Match`. Ved 304 brukes forrige svar.
- Samme adresse spørres aldri oftere enn hvert 5. sekund. Klienten nekter å settes opp med kortere intervall.
- Feil fra API-et blir `RingQSOError` med HTTP-status og den norske meldingen fra siden.

## Modus

ringqso.no oppgir `SSB` eller `FM`. Agenten gjør `SSB` om til `lsb` under 10 MHz og `usb` over, unntatt 60 m (5,25–5,45 MHz), som er `usb`. Frekvensen i Hz brukes som SSRC.

## Tester

```bash
cd agent && python3 -m unittest discover -s tests
```
