# Veikart

## Fase 0: Ett sted, manuelt
- [ ] RX-888 MkII på Jokerud med beskyttelse, MW-filter og 30 MHz lavpass
- [ ] ka9q-radio installert og radiod kjører på 64,8 MSPS med `config/radiod@ringsdr-hf.conf`
- [ ] Måle temperaturen på RX-888 over et døgn, med og uten vifte
- [x] Verifisere `tune`- og `pcmcat`-syntaks, samplingsrater og byte-rekkefølge (`pcmcat` er borte, vi bruker `pcmrecord --catmode`: s16le, 12 kHz)
- [ ] WSPR: `wspr-decoded` og `ringsdr wspr --dry-run` på Jokerud, så opplasting til wsprnet og sjekk av spottene på wspr.live (se [wspr.md](wspr.md))
- [ ] Teste `ringsdr power`: hvor lang tid tar en kald start av radiod, og hvor mye kaldere blir RX-888 når radiod står?
- [x] Proxmox: RX-888 i privilegert LXC, 64,8 Msps og 11 WSPR-kanaler uten tap (se [proxmox.md](proxmox.md#lxc-container))
- [ ] Proxmox: sjekke at RX-888 går uten tap over et døgn i LXC
- [x] Manuell kjede `pcmrecord --catmode | ffmpeg → Icecast` for én ring
- [ ] Icecast bak HTTPS på ringqso.no med `config/icecast-ringsdr.xml` og `config/nginx-stream.conf`, og `web/ringsdr-spiller.js` på én ringside
- [ ] Måle forsinkelsen fra båndet til nettleseren på PC og mobil (mål: cirka 3 s) og prøve `speechnorm` med øret

## Fase 1: Automatisk på ett sted
- [ ] `GET /api/rings` på ringqso.no
- [ ] Agent v0.1: henter planen og starter og stopper kanaler og strømmer automatisk
- [ ] Spilleren og «Sender nå» på alle ringsider
- [ ] Opptak knyttet til loggen (valgfritt)
- [ ] ~~2 m FM: egen mottaker og egen instans av radiod~~ Utsatt. Ringer utenfor 1–30 MHz får foreløpig ingen stream (beslutning 9).

## Fase 2: Agenten gjort klar for andres maskinvare
- [ ] Docker-image på GHCR
- [ ] Signert release-manifest og signaturkontroll i agenten
- [ ] Oppdatering bare utenom ringer, helsesjekk og rollback
- [ ] Heartbeat og statusside
- [ ] Installasjonsskript og dokumentasjon for eierne

## Fase 3: Flere steder
- [ ] Rekruttere 2–4 mottakerplasser (NRRL-grupper og klubber)
- [ ] Én strøm per sted og manuelt valg på ringsiden
- [ ] Voter v1: tidsjustering, valg etter SNR og crossfade
- [ ] (Valgfritt) GPSDO på stedene

## Åpne spørsmål
- Hvilken transport fra agenten til voteren: SRT eller RTP/UDP?
- Kilde for SNR: statusen fra radiod eller beregning fra lyden?
- Rotasjon av signeringsnøkkelen hvis den blir kompromittert
- Personvern: Hvordan skal deltakerne i en ring informeres når den strømmes eller tas opp, og skal en ring kunne reservere seg?
- Lisens for koden. ka9q-radio er GPL-3.0, så vi må se på hva det betyr når den pakkes i vårt image.
- Standardmaskin: N100 mini-PC eller Raspberry Pi 5? Det må testes.
- Hvordan modus (LSB/USB) og sluttid skal lagres på ringqso.no. Se [api.md](api.md).
