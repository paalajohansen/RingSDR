# Icecast på Synology (sdr.ringqso.no)

Icecast i Docker på en Synology-NAS, bak en egen nginx som bare pakker ut TLS. Satt opp og testet ende til ende 16.12.2026: kilden i en LXC-container på Proxmox (`scripts/ring-til-icecast.sh`), lytting fra `https://sdr.ringqso.no/lytt.html`, rundt 1 s forsinkelse.

```
mottaker ──TLS 443──► ruter ──► NAS 8443 (nginx stream) ──► icecast:8000 ◄── lyttere (samme vei)
```

| Fil | Hva |
|---|---|
| `docker-compose.yml` | Fire tjenester: `icecast`, `mikser` (flere mottakere, [docs/mikser.md](../docs/mikser.md)), `acme` (sertifikat) og `proxy` (nginx). Rører ikke DSM: nginx lytter på 8443, og ruteren sender ekstern 443 dit. |
| `Dockerfile` | Debian trixie med `icecast2`, samme pakke som i Proxmox-malen |
| `Dockerfile.mikser` | Debian trixie med `python3` og `ffmpeg`. Koden monteres fra `../agent`. |
| `icecast.xml` | Lav forsinkelse (`burst-size` 8192), CORS, `changeowner`. Passordene er plassholdere. |
| `nginx-stream.conf` | TLS foran Icecast med `stream` (TCP), ikke HTTP-proxy. Se [docs/forsinkelse.md](../docs/forsinkelse.md#kilden-kan-ikke-gå-gjennom-en-http-proxy). |
| `acme-start.sh` | Henter og fornyer sertifikatet med acme.sh og DNS-utfordringen hos Domeneshop, så port 80 trenger ikke være åpen |
| `lytt.html` | Lytteside med RingSDR-spilleren. `?m=3686.mp3` velger strøm. `web/ringsdr-spiller.js` monteres fra repoet. |
| `../web/ringsdr-knapp.js` | Playknappen til ringqso.no, `https://sdr.ringqso.no/ringsdr-knapp.js`. Se under. |
| `domeneshop.env.example` | Mal for API-nøkkelen til Domeneshop |
| `installer-nas.sh` | Installerer, gjenoppretter og oppdaterer alt over på en Synology. Se [docs/nas.md](../docs/nas.md). |

## Oppsett

**Ny NAS, gjenoppretting eller oppdatering: følg [docs/nas.md](../docs/nas.md).** Det er én kommando på NAS-en:

```bash
curl -fsSL https://raw.githubusercontent.com/paalajohansen/ringsdr/main/synology/installer-nas.sh -o installer-nas.sh
sudo bash installer-nas.sh
```

`installer-nas.sh` henter koden fra GitHub til `/volume1/docker/ringsdr/kode`, lager `icecast.xml` med passordene fra `/volume1/docker/ringsdr/ringsdr-nas.env` og starter alt med `docker-compose -p ringsdr`. Passordene, Domeneshop-nøkkelen og sertifikatet ligger utenfor `kode/`, så samme kommando oppdaterer.

For hånd, uten skriptet:

```bash
cd synology
cp domeneshop.env.example domeneshop.env    # fyll inn token og secret
# bytt ENDRE-MEG-* i icecast.xml med lange tilfeldige passord, for eksempel:
#   openssl rand -base64 24
chmod 600 domeneshop.env icecast.xml
sudo docker-compose up -d --build
```

Videresend ekstern port 443 på ruteren til NAS-en sin port 8443. Port 8000 er bare for testing på LAN og skal ikke videresendes.

Mottakeren sender med:

```bash
ICECAST_URL=sdr.ringqso.no:443 ICECAST_TLS=1 ICECAST_PASSORD=<source-password> \
  scripts/ring-til-icecast.sh 3686000 3686.mp3 12000 lsb
```

## Én strøm per ring, og playknapp på ringqso.no

Mottakeren starter strømmene selv med `ringsdr power --watch --stream` (i `ringsdr-power.service`). Mountpointet er frekvensen i kHz, `3686.mp3`. Sett dette i `/etc/ringsdr/icecast.env` på mottakeren, så tjenesten sender hit:

```
ICECAST_URL=sdr.ringqso.no:443
ICECAST_TLS=1
ICECAST_PASSORD=<source-password>
```

På ringsiden på ringqso.no:

```html
<span data-ringsdr="3686"></span>
<script src="https://sdr.ringqso.no/ringsdr-knapp.js" defer></script>
```

Knappen vises bare når strømmen går. Den henter `status-json.xsl` og strømmen fra sdr.ringqso.no med `fetch()`, så Icecast må svare med `Access-Control-Allow-Origin: *` (står i `icecast.xml`). Husk 644 uten ACL på `ringsdr-knapp.js` også (se under).

`domeneshop.env`, `acme/` og `certs/` ligger i `.gitignore`. Det gjør ikke `icecast.xml`, så **ikke commit den etter at passordene er fylt inn**. Kjør gjerne `git update-index --skip-worktree synology/icecast.xml` på NAS-en.

## Flere mottakere

`mikser` lager `3686.mp3` av alle mottakerne som sender `3686-<kallesignal>.mp3`. Sett `RINGSDR_MOTTAKER=<kallesignal>` i `/etc/ringsdr/icecast.env` på hver mottaker. Se [docs/mikser.md](../docs/mikser.md). Første gang: `sudo docker-compose up -d --build`. Etter `git pull` holder det med `sudo docker restart ringsdr-mikser`.

## Det vi lærte

- **Kilden kan ikke gå gjennom en HTTP-proxy.** ffmpeg sender PUT uten `Content-Length` og uten chunked, og nginx sin `proxy_pass` sender da en tom body videre. Derfor `stream` og ikke `http` i nginx.
- Debian trixie har ikke lenger `mime-support`. Bruk `media-types`.
- I en container kjører Icecast som root og nekter å starte («should not run as root»). `<changeowner>` må derfor være på.
- acme.sh nekter nå `--keylength ec-256` uten `--force`. Vi bruker ec-384.
- Synology setter ACL-er på `/volume1/docker`. Filer i webroot må ha vanlige 644-rettigheter uten ACL, ellers svarer Icecast 404 etter `changeowner`. (`chmod 644` og `synoacltool -del <fil>` om nødvendig.)
- Docker valgte 172.19.0.0/16 som compose-nett, og det var i bruk over VPN. Nettet er derfor låst til 10.213.47.0/28.
- Åpnes mp3-adressen rett i Chrome, ligger man rundt 9 s bak. Med `lytt.html` og spilleren er det rundt 1 s.

## Begrensninger

- `/admin` kan ikke sperres i nginx med en TCP-proxy. Bruk et sterkt admin-passord.
- Icecast ser proxyen som klientadresse, så lytterstatistikk per IP blir feil.
