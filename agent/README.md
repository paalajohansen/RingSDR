# RingSDR-agent

Første del av agenten som skal kjøre på hver mottakerplass (se `docs/agent.md`): den henter dagens ringer fra JSON-API-et på ringqso.no og regner ut hva mottakeren skal stilles inn på. Selve `tune`/`pcmrecord` mot radiod kommer senere.

Bare Python-standardbiblioteket, Python 3.9 eller nyere.

## Bruk

```bash
cd agent
python3 -m ringsdr today            # dagens ringer
python3 -m ringsdr active           # ringene som pågår nå, med deltakerliste
python3 -m ringsdr ring 12          # ring 12 i dag (eller: ring 12 next / ring 12 2026-12-06)
python3 -m ringsdr today --watch    # oppdater fortløpende (se «Hvor ofte agenten spør» under)
```

`--path-param` bruker `v1.php?path=today` i stedet for `v1.php/today`.

Eksempel:

```
Tid       Frekvens  Modus     Status     Lytt Ring
19:00    3.650 MHz  SSB (lsb) planlagt   ja   Søndagsringen (#12)
```

«Lytt» betyr at mottakeren skal være stilt inn nå: ringen pågår, eller den er planlagt og starter om 60 minutter eller mindre. Streamen starter altså 60 minutter før planlagt start, eller så snart noen trykker start på ringqso.no.

## Hvor ofte agenten spør

- **Aldri oftere enn én gang i minuttet**, uansett adresse. Klienten passer på dette selv, og `--interval` kan ikke settes under 60 sekunder.
- **Dagens ringer** (`/today`) hentes hvert 10. minutt.
- **Om ringene pågår** sjekkes hvert minutt med `/active`. Hvert 10. minutt brukes `/today` i stedet, fordi den også har statusen. Det blir én forespørsel i minuttet, aldri to.
- `active --watch` og `ring … --watch` spør én gang i minuttet.

En ring som noen starter tidlig, oppdages derfor innen et minutt. Det samme gjelder en ring som flyttes til en annen frekvens mens den pågår: Agenten stopper strømmen på den gamle frekvensen (`5346.mp3`) og starter en ny på den nye (`5347.mp3`). Flyttes ringen før den er startet, oppdages det innen 10 minutter.

Ringer utenfor 1–30 MHz, for eksempel på 2 m, hoppes over, fordi RX-888 bare dekker dette området (se `docs/maskinvare.md`). De vises med `nei*` og får ingen egen stream.

## Strømsparing

`python3 -m ringsdr power --watch` skrur radioen av når ingen ring går, og på igjen 20 minutter før neste. Den stopper og starter `radiod@ringsdr-hf` med systemctl. Uten datastrøm blir både RX-888 og PC-en kjøligere. USB-strømmen kuttes ikke. Radioen står på så lenge en lydstrøm går (til 30 minutter etter at ringen er avsluttet) og skrus bare av hvis den får stå av i minst 30 minutter.

```bash
python3 -m ringsdr power                  # vis om radioen skal stå på nå, og hvorfor
sudo python3 -m ringsdr power --watch --dry-run
```

Oppsett og systemd-tjeneste står i `docs/strom.md`. Med `--wspr` står radioen på fra 60 minutter før til 60 minutter etter ringene.

## WSPR

`python3 -m ringsdr wspr` leser spottene `wspr-decoded` (ka9q-radio) skriver i `/var/lib/ka9q-radio/wspr/<ssrc>/ALL_WSPR.TXT`, retter frekvensen og laster dem opp til wsprnet.org.

```bash
python3 -m ringsdr wspr --dry-run                              # vis spottene som ligger der nå
python3 -m ringsdr wspr --call LB7PJ --grid <LOKATOR> --watch     # last opp fortløpende
```

Den spør aldri ringqso.no. Oppsett og hvorfor vi ikke sender rett til radioværmeldingen står i `docs/wspr.md`.

## Hvordan API-et brukes

- `GET /today`, `GET /active` og `GET /rings/{id}/{dato}` på `https://ringqso.no/api/v1.php`. Lesing krever ingen nøkkel, så agenten sender aldri `Authorization`.
- ETag fra hvert svar sendes tilbake i `If-None-Match`. Ved 304 brukes forrige svar.
- API-et spørres aldri oftere enn én gang i minuttet, uansett adresse. API-et selv tillater hvert 5. sekund, men vi trenger ikke mer. Klienten nekter å settes opp med kortere intervall.
- Feil fra API-et blir `RingQSOError` med HTTP-status og den norske meldingen fra siden.

## Modus

ringqso.no oppgir `SSB` eller `FM`. Agenten gjør `SSB` om til `lsb` under 10 MHz og `usb` over, unntatt 60 m (5,25–5,45 MHz), som er `usb`. Frekvensen i Hz brukes som SSRC.

## Tester

```bash
cd agent && python3 -m unittest discover -s tests
```
