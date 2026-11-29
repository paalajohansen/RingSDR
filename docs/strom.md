# Strømsparing: radioen er av når ingen ring går

Ringene går noen timer i uka. Resten av tida trenger vi verken radiod eller RX-888. Agenten skrur derfor radioen av når ingen ring går, og på igjen i god tid før neste. Det sparer strøm og varme både i RX-888 og i PC-en (radiod bruker mye CPU på FFT-en).

«Radioen» er to ting:

1. **radiod** (`systemctl start/stop radiod@ringsdr-hf`). Dette virker på alle maskiner. Når radiod står, går CPU-lasten nesten til null, men RX-888 har fortsatt strøm fra USB og blir lunken.
2. **USB-strømmen til RX-888** med [uhubctl](https://github.com/mvp/uhubctl). Dette kutter strømmen helt, men bare hvis huben støtter strømstyring per port. Det er valgfritt.

## Reglene

| Regel | Standard | Hvorfor |
|---|---|---|
| Oppvarming før start | 10 min | RX-888 må komme opp på USB, radiod må laste fastvaren, og kanalen stilles inn 5 min før start. 10 min gir god margin. |
| Nedetid etter slutt | 15 min | ringqso.no har ingen sluttid, bare status `ended`. Hvis ringen fortsetter litt, eller noen starter den igjen, er radioen fortsatt på. |
| Minste tid av | 30 min | Radioen skrus bare av hvis den får stå av minst 30 min før neste oppvarming. Ringer som ligger tett, gir ingen av-og-på. |
| Planen er gammel | 2 timer | Får agenten ikke hentet planen, brukes forrige. Er den eldre enn 2 timer, eller har vi aldri fått noen, står radioen på. Bedre å bruke litt strøm enn å miste en ring. |

En planlagt ring som har passert starttid uten å bli startet, holder radioen på til den blir avsluttet eller dagen er omme, akkurat som for lyttingen. Ringer utenfor 1–30 MHz teller ikke.

Når agenten starter og radioen allerede er på, får den vanlig nedetid først. Da skrus den aldri av rett etter en omstart midt i en ring.

## Rekkefølge og oppstartstid

På:

1. `uhubctl -a on` (hvis USB-styring er satt opp)
2. Vent til RX-888 dukker opp på USB som `04b4:00f3` (FX3 uten fastvare), maks 30 s
3. `systemctl start radiod@ringsdr-hf`. radiod laster fastvaren.
4. Vent til RX-888 kommer tilbake som `04b4:00f1` (fastvaren kjører), maks 60 s

Av: `systemctl stop` først, så `uhubctl -a off`. Da rekker radiod å stoppe strømmen pent før strømmen går.

Feiler noe, logges det, og agenten prøver igjen neste runde (hvert minutt).

**FFTW-wisdom:** radiod planlegger FFT-en første gang den starter, og uten lagret wisdom kan det ta flere minutter. Lag wisdom på forhånd slik ka9q-radio-dokumentasjonen beskriver, og sjekk med `journalctl -u radiod@ringsdr-hf` hvor lang tid en kald start tar på din maskin. Bruker den over 5 minutter, øk `--warmup`.

## Oppsett

Eksemplene går ut fra at repoet ligger i `/opt/ringsdr`.

```bash
# 1. Finn huben og porten RX-888 står i
sudo uhubctl
# Se etter en linje med 04b4:00f1 (eller 04b4:00f3). Huben er "hub 1-1", porten "Port 2".

# 2. Test at strømmen faktisk går
sudo systemctl stop radiod@ringsdr-hf
sudo uhubctl -l 1-1 -p 2 -a off
lsusb | grep 04b4      # skal ikke vise noe. Lyser LED-en på RX-888 fortsatt, kutter ikke huben strømmen.
sudo uhubctl -l 1-1 -p 2 -a on
sudo systemctl start radiod@ringsdr-hf

# 3. Prøv styringen uten å endre noe
cd /opt/ringsdr/agent
python3 -m ringsdr power                       # viser om radioen skal stå på nå, og hvorfor
sudo python3 -m ringsdr power --watch --dry-run --usb-hub 1-1 --usb-port 2

# 4. Installer tjenesten (rediger --usb-hub og --usb-port først)
sudo cp config/ringsdr-power.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ringsdr-power
journalctl -fu ringsdr-power
```

La `radiod@ringsdr-hf` være `enabled`. Da starter radioen ved oppstart av maskinen, og agenten skrur den av hvis den ikke trengs. Stopper agenten, står radioen på som før.

Uten USB-styring: dropp `--usb-hub` og `--usb-port`. Da stoppes bare radiod.

### Holde radioen på for hånd

```bash
sudo touch /run/ringsdr/radio-on    # radioen står på uansett plan
sudo rm /run/ringsdr/radio-on       # styringen tar over igjen
```

Fila ligger i `/run` og forsvinner ved omstart. Bruk `--hold-file` for en annen sti.

### Justere reglene

`--warmup`, `--linger` og `--min-off` tar minutter. `--warmup` må være minst 5, fordi kanalen stilles inn 5 min før start.

## Om huber og uhubctl

- Mange huber og innebygde porter later som de kutter strømmen, men gjør det ikke. Sjekk med `lsusb` og LED-en som i steg 2. uhubctl har en liste over huber som virker.
- På Raspberry Pi 4 og 5 styres alle USB-portene samlet. Skrur du av porten til RX-888, går strømmen til alle portene, også til en eventuell disk eller nettverksadapter på USB.
- En USB 3-hub består av to logiske huber (USB 2 og USB 3). Nyere uhubctl skrur av begge når du oppgir huben RX-888 står i, men sjekk at `lsusb` er tom etterpå.
- RX-888 trekker mer strøm enn mange passive huber tåler. Bruk en hub med egen strømforsyning.

## Docker

Når agenten senere pakkes i Docker (se [agent.md](agent.md)), må strømstyringen kunne nå `systemctl` og `uhubctl` på verten. Enten kjører denne delen direkte på verten, eller så får containeren tilgang til `/sys/bus/usb` og systemd sin D-Bus. Det er ikke bestemt.

## Kjente begrensninger

- Agenten leser bare `/today`. En ring som starter før kl. 00:10, dukker først opp etter midnatt. Radioen skrus på med en gang, men får kortere oppvarming enn 10 min.
- Sluttid finnes ikke i API-et. Nedetiden på 15 min regnes fra den siste runden ringen var aktiv. Se [api.md](api.md).
