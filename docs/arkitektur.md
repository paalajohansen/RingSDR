# Arkitektur

## Komponenter

| Komponent | Hvor den kjører | Ansvar |
|---|---|---|
| **SDR-mottaker** | Mottakerplass | Direktesampler 1–30 MHz (RX-888 MkII på 64,8 MHz). Se [maskinvare.md](maskinvare.md). |
| **radiod** (ka9q-radio) | Mottakerplass | Lager virtuelle mottakere (kanaler) inne i det samplede spekteret og sender PCM som RTP-multicast på LAN |
| **RingSDR-agent** | Mottakerplass (Docker) | Henter ringplanen, stiller inn kanaler lokalt, koder lyden og sender den ut, sender heartbeat og oppdaterer seg selv. Se [agent.md](agent.md). |
| **ringqso.no API** | Sentral | Ringplan, signert release-manifest, mottak av heartbeat. Se [api.md](api.md). |
| **Voter** | Sentral | Tar imot strømmer fra alle stedene, justerer tid, velger beste signal og sender én strøm per ring til Icecast. Se [voter.md](voter.md). |
| **Icecast** | Sentral, bak HTTPS-proxy | Distribuerer lyd til lytterne. Ett mountpoint per ring (og eventuelt per mottakerplass). |
| **Ringsiden** | ringqso.no | `<audio>`-spiller og status («Sender nå – 7 lyttere», hvilken mottaker som er valgt) |
| **Container-registry** | GitHub Container Registry | Agent-images, referert med digest |

## Dataflyt for én ring

1. **T − 15 min:** Hver agent ser i planen den har hentet, at ring X starter snart. Agenten sender `tune` til sin lokale radiod med frekvens, modus og SSRC.
2. Agenten leser PCM for kanalen (`pcmrecord --catmode`), koder den til Opus og legger på tidsstempel (RTP-tid eller GPS/NTP-tid).
3. Strømmen sendes **utgående** til voteren, enten som RTP/UDP eller SRT, autentisert med en token per sted.
4. Voteren bufrer strømmene (0,5–1 s), justerer tiden mellom dem, måler SNR per ramme og velger eller vekter, med crossfade ved bytte.
5. Resultatet kodes til MP3 (og eventuelt Opus) og sendes til Icecast på mountpointet `<kHz>.mp3`, for eksempel `3686.mp3`.
6. Ringsiden spiller av `3686.mp3` på sdr.ringqso.no med playknappen `web/ringsdr-knapp.js`, og status hentes fra Icecasts `status-json.xsl`.
7. **T slutt + margin:** Agentene stopper kanalen og strømmen. Opptaket, hvis det er slått på, knyttes til loggen på ringqso.no.

## Tillitsmodell

- Mottakerplassene kobler seg bare *ut*. Sentralen kan ikke sende kommandoer til dem.
- Kontrollprotokollen i ka9q-radio har ingen autentisering og skal **aldri** eksponeres utenfor LAN-et på stedet.
- Release-manifestet signeres med en nøkkel som ligger offline. Agenten avviser alt som ikke er signert.
- Hvert sted har sin egen token for å sende lyd og heartbeat, og tokenen kan trekkes tilbake enkeltvis.

## Forsinkelse

Målet er cirka 3 sekunder med Icecast. Det krever lav `burst-size` i Icecast, riktige flagg i ffmpeg, ingen buffring i nginx og vår egen spiller på ringsiden. Lokalt har vi målt under 1,2 sekunder. Voteren legger til 0,3–0,5 sekunder. Se [forsinkelse.md](forsinkelse.md). Skal noen lytte og svare i sanntid, trengs WebRTC (for eksempel mediamtx eller Janus). Det er utenfor det vi skal gjøre nå.

## Båndbredde

- Fra hver mottakerplass: én Opus-strøm per aktiv ring, cirka 24–32 kbit/s.
- Fra sentralen: cirka 64 kbit/s per lytter med MP3. 100 lyttere tilsvarer cirka 6,4 Mbit/s.
