# Strømsparing: radiod står når ingen ring går

Ringene går noen timer i uka. Resten av tida trenger vi ikke radiod. Agenten stopper derfor radiod når ingen ring går, og starter den igjen i god tid før neste. Uten datastrøm fra RX-888 går temperaturen godt ned både i RX-888 og i PC-en (radiod bruker mye CPU på FFT-en).

USB-strømmen til RX-888 kuttes ikke foreløpig. Det kan legges til senere med uhubctl hvis det viser seg at RX-888 fortsatt blir for varm.

## Reglene

| Regel | Standard | Hvorfor |
|---|---|---|
| Start før ringen | 65 min | Strømmen og kanalen starter 60 min før ringen (Pål, 17.12.2026, siden WSPR uansett går fra 1 time før). radiod får 5 min på å starte og laste fastvaren. |
| Etter slutt | 30 min | Lydstrømmen går 30 min etter at ringen er avsluttet (Pål, 18.12.2026), og radiod går så lenge en strøm går. Ingen ekstra nedetid etter det (`--linger 0`). |
| Minste tid av | 30 min | radiod stoppes bare hvis den får stå i minst 30 min før neste oppstart. Ringer som ligger tett, gir ingen av-og-på. |
| Planen er gammel | 2 timer | Får agenten ikke hentet planen, brukes forrige. Er den eldre enn 2 timer, eller har vi aldri fått noen, går radiod. Bedre å bruke litt strøm enn å miste en ring. |

Planen og statusen kommer fra ringqso.no: dagens ringer hentes hvert 10. minutt, og om de pågår, sjekkes hvert minutt (se `agent/README.md`). Trykker noen start på en ring tidlig, mens radiod står, oppdager agenten det innen et minutt og starter radiod med en gang. Da tar det litt tid før streamen er i gang.

ringqso.no har ingen sluttid, bare status `ended`. Agenten husker derfor når den så at en aktiv ring forsvant fra `/active` (innen et minutt), og regner de 30 minuttene derfra. Oppgir API-et `ended_at` eller `stopped_at`, brukes det. En ring som allerede var avsluttet da agenten startet, får ingen strøm etterpå.

En planlagt ring som ikke blir startet, strømmes til 1 time etter planlagt starttid (Pål, 18.12.2026, var 3 timer). Startes den senere, strømmes den som vanlig. Ringer utenfor 1–30 MHz teller ikke.

WSPR-kanalene går så lenge radiod går, altså fra 65 min før start og så lenge en lydstrøm er i gang. Se [wspr.md](wspr.md).

## Oppstart

`systemctl start radiod@ringsdr-hf`, og så venter agenten til RX-888 melder seg som `04b4:00f1` på USB (fastvaren kjører), maks 60 s. Feiler noe, logges det, og agenten prøver igjen neste runde (hvert minutt).

**FFTW-wisdom:** radiod planlegger FFT-en når den starter, og uten lagret wisdom kan det ta flere minutter. Lag wisdom på forhånd slik ka9q-radio-dokumentasjonen beskriver, og sjekk med `journalctl -u radiod@ringsdr-hf` hvor lang tid en start tar på din maskin. Bruker den over 5 minutter (65 min oppvarming minus 60), øk `--warmup`.

## Oppsett

Eksemplene går ut fra at repoet ligger i `/opt/ringsdr`.

```bash
cd /opt/ringsdr/agent
python3 -m ringsdr power                       # viser om radiod skal gå nå, og hvorfor
sudo python3 -m ringsdr power --watch --dry-run   # logger bare hva den ville gjort

sudo cp ../config/ringsdr-power.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ringsdr-power
journalctl -fu ringsdr-power
```

La `radiod@ringsdr-hf` være `enabled`. Da starter radiod ved oppstart av maskinen, og agenten stopper den hvis den ikke trengs. Stopper agenten, går radiod som før.

### Holde radiod i gang for hånd

```bash
sudo touch /run/ringsdr/radio-on    # radiod går uansett plan
sudo rm /run/ringsdr/radio-on       # styringen tar over igjen
```

Fila ligger i `/run` og forsvinner ved omstart. Bruk `--hold-file` for en annen sti.

### Justere reglene

`--warmup`, `--linger` og `--min-off` tar minutter. `--warmup` må være minst 60, fordi kanalen stilles inn 60 min før start.

## Docker

Når agenten senere pakkes i Docker (se [agent.md](agent.md)), må denne delen kunne nå `systemctl` på verten, enten ved å kjøre på verten eller via systemd sin D-Bus. Det er ikke bestemt.

## Kjente begrensninger

- Agenten leser bare `/today`. En ring som starter før kl. 00:10, dukker først opp etter midnatt. radiod startes med en gang, men får kortere oppvarming enn 65 min.
- Sluttid finnes ikke i API-et. De 30 minuttene etter slutt regnes fra runden agenten så at ringen ikke var aktiv lenger, og glemmes om agenten startes på nytt i mellomtiden. Se [api.md](api.md).
