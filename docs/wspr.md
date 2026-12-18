# WSPR rundt ringene

Når radioen likevel går for en ring, kan vi like gjerne lytte på WSPR på alle bånd samtidig. RX-888 sampler hele 1–30 MHz, så elleve WSPR-kanaler koster nesten ingenting ekstra i radiod. Spottene lastes opp til wsprnet.org, og radioværmeldingen på johansenutvikling.no får dem derfra via wspr.live.

## Når

WSPR går **så lenge en lydstrøm er i gang** (Pål, 18.12.2026). radiod skrus på 65 minutter før en ring starter (strømmen starter 60 min før), og står til strømmen stopper: 30 minutter etter at ringen er avsluttet, eller 1 time etter planlagt start om ringen aldri startet. WSPR-kanalene ligger fast i radiod-oppsettet, så de dekoder så lenge radiod går. radiod skrus fortsatt bare av hvis den får stå av minst 30 minutter, så ringer som ligger tett, gir WSPR hele tida mellom dem.

`--wspr` godtas fortsatt, men endrer ingenting lenger. `--warmup` og `--linger` (ekstra minutter etter strømmen) overstyrer (se [strom.md](strom.md)).

## Bånd

Dial-frekvenser (USB). Signalene ligger 1400–1600 Hz over.

| Bånd | Dial (MHz) | SSRC |
|---|---|---|
| 160 m | 1,8366 | 1837 |
| 80 m | 3,5686 | 3569 |
| 60 m | 5,2872 (Europa) og 5,3647 | 5287, 5365 |
| 40 m | 7,0386 | 7039 |
| 30 m | 10,1387 | 10139 |
| 20 m | 14,0956 | 14096 |
| 17 m | 18,1046 | 18105 |
| 15 m | 21,0946 | 21095 |
| 12 m | 24,9246 | 24925 |
| 10 m | 28,1246 | 28125 |

## Kjeden

```
radiod [WSPR] ──RTP wspr.local──► wspr-decoded (jt-decoded -w) ──► wsprd hvert 2. minutt
                                                                    │
                     /var/lib/ka9q-radio/wspr/<ssrc>/ALL_WSPR.TXT ◄─┘
                                        │
                                        ▼
                          ringsdr wspr ──HTTP──► wsprnet.org/meptspots.php
```

1. **radiod** har seksjonen `[WSPR]` i `config/radiod@ringsdr-hf.conf`: 12 kHz, USB 1300–1700 Hz, fast forsterkning (ingen AGC, så SNR-tallene blir riktige), egen multicast-gruppe `wspr.local`.
2. **wspr-decoded** følger med ka9q-radio (pakken `ka9q-radio-ft`). Den tar opp hver 2-minutters periode per kanal og kjører `wsprd` fra WSJT-X på den. `wsprd` legger hver dekoding til i `ALL_WSPR.TXT` i mappa for kanalen.
3. **`ringsdr wspr`** ser etter nye linjer hvert 30. sekund og laster dem opp i én forespørsel til `meptspots.php`, slik wsprdaemon gjør. Hvor langt den har lest i hver fil, står i `/var/lib/ringsdr/wspr-state.json`, og posisjonen flyttes bare fram når wsprnet har svart «N out of M spot(s) added». Er wsprnet nede, prøver den igjen etter 2 minutter, så 4, 8 og høyst 15. wsprnet avviser duplikater, så det er trygt å sende på nytt.

### Frekvensen rettes

radiod gir hver kanal SSRC lik frekvensen i hele kHz (14 095,6 kHz blir 14096), og `jt-decoded` gir `wsprd` SSRC/1000 som frekvens. Uten retting havner alle spottene noen hundre Hz feil, på 20 m 400 Hz for høyt. `ringsdr wspr` kjenner den riktige frekvensen for hver SSRC og retter det før opplasting. Derfor må lista i `agent/ringsdr/wspr.py` og `[WSPR]` i radiod-oppsettet være like. En test sjekker det.

## Oppsett

Eksemplene går ut fra at repoet ligger i `/opt/ringsdr` og at ka9q-radio er installert som i [strom.md](strom.md).

```bash
# 1. wsprd fra WSJT-X og wspr-decoded fra ka9q-radio
sudo apt install wsjtx            # gir /usr/bin/wsprd
#    (ka9q-radio fra kilde: make install installerer jt-decoded og wspr-decoded.service)

# 2. radiod med WSPR-kanalene
sudo cp config/radiod@ringsdr-hf.conf /etc/radio/
sudo systemctl restart radiod@ringsdr-hf

# 3. dekoderen
sudo cp config/wspr-decode.conf /etc/radio/
sudo install -d -o radio -g radio /var/lib/ka9q-radio/wspr
sudo systemctl enable --now wspr-decoded
tail -f /var/log/wspr.log         # dekodingene kommer hvert partall minutt + noen sekunder

# 4. se at det virker, uten å laste opp
cd /opt/ringsdr/agent && python3 -m ringsdr wspr --dry-run

# 5. opplasting
sudo mkdir -p /etc/ringsdr
printf 'RINGSDR_CALL=LB7PJ\nRINGSDR_GRID=<LOKATOR>\n' | sudo tee /etc/ringsdr/wspr.env
sudo cp config/ringsdr-wspr.service /etc/systemd/system/
sudo cp config/ringsdr-wspr.rotate /etc/logrotate.d/ringsdr-wspr
sudo systemctl daemon-reload && sudo systemctl enable --now ringsdr-wspr
journalctl -fu ringsdr-wspr

# 6. radioen en time før og etter ringene
#    (config/ringsdr-power.service har allerede --wspr)
sudo cp config/ringsdr-power.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl restart ringsdr-power
```

Kallesignalet og lokatoren i `wspr.env` er mottakerstasjonens, slik de skal stå på wsprnet. Lokatoren kan ha 4 eller 6 tegn. wsprnet avviser flere.

**Klokka må gå riktig.** WSPR-periodene starter på partall minutt, og `wsprd` tåler bare et par sekunders feil. Bruk chrony eller systemd-timesyncd og sjekk med `timedatectl`.

## Hvorfor ikke rett til radioværmeldingen?

Vi har sett på det, og det sparer lite:

- Spottene er hos wsprnet 10–40 sekunder etter at en periode er over (dekoding pluss opplasting).
- wspr.live henter nye spotter fra wsprnet «every few minutes», ifølge wspr.live.
- Radioværmeldingen henter WSPR fra wspr.live på serveren når det den har, er over ti minutter gammelt. Ellers brukes timesjobben.

En spot fra oss er altså med i prognosen etter omtrent 5–15 minutter. Den største delen er de ti minuttene radioværmeldingen selv mellomlagrer. En direkte vei ville spart noen få minutter, bare for spotter fra våre egne mottakere, og krevd et nytt endepunkt med nøkkel. Korreksjonen etter spotter regnes dessuten over siste time. Vil vi ha ferskere WSPR i prognosen, er det enklere å korte ned mellomlagringen på radioværsiden enn å bygge en egen vei.

## Ikke testet ennå

- Hele kjeden på ekte maskinvare: at `wspr-decoded` finner `wspr.local` igjen når radiod har vært stoppet (tjenesten starter på nytt av seg selv hvis ikke), og at første, halve periode etter oppstart bare gir null dekodinger.
- At wsprnet godtar type 2- og type 3-meldinger (`LA1ABC/P 37`, `<LA1ABC> JO59ab 37`) slik vi sender dem. Vanlige meldinger følger formatet wsprd selv skriver i `wspr_spots.txt`.
- Formatet i `ALL_WSPR.TXT` er det WSJT-X 2.x skriver. En annen versjon av `wsprd` kan skrive kolonnene annerledes. Linjer som ikke kan leses, hoppes over og vises med `--dry-run`/debug-logg.
