# Sette opp NAS-en på nytt (sdr.ringqso.no)

Denne guiden setter opp hele sentralen for RingSDR på en Synology-NAS: Icecast, mikseren, sertifikatet og TLS-proxyen bak `https://sdr.ringqso.no`. Den gjelder både når NAS-en har røket og må erstattes, når alt skal flyttes til en ny NAS, og første gang.

Selve installasjonen er én kommando. Det meste av guiden er det som må gjøres i DSM, i ruteren og hos Domeneshop, fordi det ikke kan skriptes.

```
mottakere ──TLS 443──► ruter ──► NAS 8443 (nginx) ──► Icecast :8000 ◄── mikser
lyttere   ──TLS 443──┘                                     ▲
                                              acme.sh henter sertifikatet (Domeneshop DNS)
```

## Det viktigste: ta vare på `ringsdr-nas.env`

Alt som ikke står på GitHub, ligger i én liten fil på NAS-en, `/volume1/docker/ringsdr/ringsdr-nas.env`:

```
DOMENE=sdr.ringqso.no
DOMENESHOP_Token=…
DOMENESHOP_Secret=…
ICECAST_KILDEPASSORD=…     ← det mottakerne har som ICECAST_PASSORD
ICECAST_RELAYPASSORD=…
ICECAST_ADMINPASSORD=…     ← for https://sdr.ringqso.no/admin/ (bruker admin)
```

Skriptet viser innholdet når det lager fila. **Lagre det i en passordbehandler** (som et sikkert notat), ikke bare på NAS-en. Med den fila kan en ny NAS settes opp på et kvarter uten å røre mottakerne.

Har du mistet den, går det også. Da lager skriptet nye passord, og alle mottakerne må få det nye kildepassordet, se [Uten sikkerhetskopi](#uten-sikkerhetskopi).

## Dette trenger du

- En Synology-NAS med DSM 7.2 eller nyere og en x86- eller ARM64-prosessor (Container Manager må finnes for modellen)
- Tilgang til ruteren hjemme (port-videresending)
- Innlogging hos Domeneshop for ringqso.no
- `ringsdr-nas.env` fra passordbehandleren, hvis du har den
- En PC med en terminal (Windows: PowerShell eller Terminal har `ssh`)

## Trinn for trinn

### 1. Installer DSM

1. Sett inn diskene og slå på NAS-en. Gå til `https://find.synology.com` og følg veiviseren.
2. Lag en administratorbruker. Navnet brukes over SSH senere (her `paal`).
3. **Lagringsbehandling**: lag en lagringsgruppe og et volum. Det første volumet heter `volume1`.

### 2. Gi NAS-en en fast adresse

Ruteren må vite hvor port 443 skal. Enten:

- i ruteren: reserver adressen til NAS-en i DHCP (anbefalt), eller
- i DSM: **Kontrollpanel → Nettverk → Nettverksgrensesnitt → Rediger → Bruk manuell konfigurasjon**.

Notér adressen. Dagens NAS har `172.16.34.30`.

### 3. Installer Container Manager

**Pakkesenter** → søk etter **Container Manager** → **Installer**. Den lager også den delte mappa `docker` på `volume1`.

### 4. Slå på SSH

**Kontrollpanel → Terminal og SNMP → Aktiver SSH-tjeneste** (port 22) → **Bruk**.

Du kan slå det av igjen når du er ferdig, men da må du slå det på igjen for å oppdatere.

### 5. DNS hos Domeneshop

1. Finn den offentlige IP-adressen hjemme, for eksempel på `https://ifconfig.me` fra en PC hjemme.
2. Logg inn på domeneshop.no → **Mine domener → ringqso.no → DNS-pekere**.
3. Sørg for at det finnes en **A**-post med vert `sdr` som peker på den offentlige adressen. Er adressen den samme som før, trenger du ikke gjøre noe.

### 6. API-nøkkel hos Domeneshop

Trengs bare hvis du ikke har `ringsdr-nas.env`, eller nøkkelen der er slettet.

Gå til `https://domeneshop.no/admin?view=api` → **Ny API-nøkkel**. Notér **token** og **secret**. Nøkkelen brukes bare til å lage en midlertidig DNS-post som beviser for Let's Encrypt at vi eier domenet. Derfor trenger ikke port 80 være åpen.

### 7. Port-videresending i ruteren

Lag én regel: **ekstern TCP 443 → NAS-adressen, port 8443**.

Ikke videresend 8000. Den er bare for testing på LAN.

### 8. Kjør installasjonen

Fra PC-en:

```bash
ssh paal@172.16.34.30
```

Så, på NAS-en:

```bash
curl -fsSL https://raw.githubusercontent.com/paalajohansen/ringsdr/main/synology/installer-nas.sh -o installer-nas.sh
sudo bash installer-nas.sh
```

`sudo` spør etter passordet til DSM-brukeren. Skriptet spør så:

1. **Lim inn `ringsdr-nas.env`.** Har du den, limer du inn hele innholdet og trykker Enter på en tom linje. Da spør det ikke om mer.
2. Har du den ikke, trykker du bare Enter. Da spør det om domenet (Enter for `sdr.ringqso.no`), Domeneshop-token og -secret, og kildepassordet. Kjenner du kildepassordet mottakerne bruker, skriv det inn. Ellers trykk Enter for et nytt.

Deretter laster det ned koden fra GitHub, bygger containerne og starter dem. Første gang tar det 3–5 minutter. Det skriver til slutt om Icecast svarer og om sertifikatet er klart.

Får du en ny `ringsdr-nas.env`, viser skriptet den mellom to streker. **Kopier den inn i passordbehandleren nå.**

### 9. Sjekk at det virker

Vent et par minutter på sertifikatet første gang (`sudo docker logs -f ringsdr-acme`, Ctrl+C for å gå ut). Så:

| Sjekk | Forventet |
|---|---|
| `sudo docker ps` | `ringsdr-icecast`, `ringsdr-mikser`, `ringsdr-acme` og `ringsdr-proxy` er `Up` |
| `http://172.16.34.30:8000/` fra LAN | Icecast-statussiden |
| `https://sdr.ringqso.no/status-json.xsl` fra mobilen på 4G/5G (ikke Wi-Fi) | JSON, uten advarsel om sertifikat |
| `https://sdr.ringqso.no/status/ringsdr-status.json` | Statusen fra mikseren |
| Når en ring går: `https://sdr.ringqso.no/lytt.html?m=3686.mp3` | Lyd |

Mottakerne kobler seg til igjen av seg selv. De prøver på nytt ved neste ring.

## Oppdatere

Kjør de samme to kommandoene igjen (steg 8). Når `ringsdr-nas.env` finnes, spør skriptet ikke om noe. Det henter siste `main`, lager `icecast.xml` på nytt og starter containerne på nytt. Lyden faller ut noen sekunder, så gjør det ikke midt i en ring.

Forrige utgave ligger i `kode.forrige/`. Slik går du tilbake:

```bash
cd /volume1/docker/ringsdr
sudo mv kode kode.feil && sudo mv kode.forrige kode
cd kode/synology && sudo docker-compose -p ringsdr up -d --force-recreate
```

## Flytte fra den gamle mappa

NAS-en ble først satt opp for hånd i `/volume1/docker/icecast-ringsdr`. Finner skriptet den mappa, spør det om det skal hente passordene, Domeneshop-nøkkelen og sertifikatet derfra. Svar `j`. Det spør også før det stopper de gamle containerne, siden de nye har samme navn. Mottakerne merker ingenting, bortsett fra noen sekunder uten lyd.

Den gamle mappa blir liggende. Slett den når det nye har gått en stund.

## Uten sikkerhetskopi

Lager skriptet et nytt kildepassord, må hver mottaker få det:

```bash
sudo nano /etc/ringsdr/icecast.env        # ICECAST_PASSORD=<nytt kildepassord>
sudo systemctl restart ringsdr-power
```

På stasjoner laget med `proxmox/ny-stasjon.sh` ([ny-stasjon.md](ny-stasjon.md)) går det også slik, i containeren: `/opt/ringsdr/scripts/sett-stasjon.sh --passord-stdin`. Den spør ikke, men leser passordet fra neste linje du skriver.

Domeneshop-nøkkelen og admin-passordet kan alltid lages på nytt, så de er ikke kritiske.

## Hva ligger hvor

| Sti på NAS-en | Hva | Overlever oppdatering |
|---|---|---|
| `/volume1/docker/ringsdr/ringsdr-nas.env` | Passord, domene, Domeneshop-nøkkel (600, bare root) | Ja |
| `/volume1/docker/ringsdr/acme/`, `certs/` | Sertifikatet og acme.sh sitt oppsett. Lages på nytt om de mangler. | Ja |
| `/volume1/docker/ringsdr/kode/` | Repoet fra GitHub. `synology/icecast.xml` lages av skriptet fra malen. | Nei, byttes ut |
| `/volume1/docker/ringsdr/kode.forrige/` | Forrige utgave | Nei |
| Docker-volumet `ringsdr_status` | `ringsdr-status.json` fra mikseren | Ja |

Compose-prosjektet heter `ringsdr`, og compose-fila er `kode/synology/docker-compose.yml`. Docker-nettet er låst til `10.213.47.0/28`. Kolliderer det med et nett på LAN-et eller over VPN, endre `subnet` i compose-fila i repoet.

## Feilsøking

| Symptom | Årsak og løsning |
|---|---|
| `Fant ikke docker` | Container Manager er ikke installert (steg 3) |
| `sudo: command not found` eller avvist | Brukeren er ikke i administratorgruppen i DSM |
| `ringsdr-proxy` skriver «venter på sertifikat» lenge | Se `sudo docker logs ringsdr-acme`. Feil token eller secret: rett i `ringsdr-nas.env` og kjør skriptet igjen. |
| Virker på LAN, ikke utenfra | Port-videresendingen (steg 7) eller DNS-posten (steg 5). Test fra mobilnett, ikke Wi-Fi. |
| Icecast svarer 404 på `lytt.html` | ACL-er fra Synology. Skriptet fjerner dem, men kjør det igjen hvis noen har endret mappa i File Station. |
| `Pool overlaps with other one on this address space` | Docker-nettet kolliderer, se over |
| Mottakeren får `401` eller `403` i loggen | Feil kildepassord på mottakeren, se [Uten sikkerhetskopi](#uten-sikkerhetskopi) |
| Mikseren | `sudo docker logs -f ringsdr-mikser`, og [mikser.md](mikser.md#drift) |

Mer bakgrunn om oppsettet og hva vi lærte da det ble laget: [synology/README.md](../synology/README.md).
