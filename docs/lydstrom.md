# Lydkjeden

```
RX-888 → radiod → RTP-multicast (LAN) → pcmrecord --catmode → koder → [voter] → Icecast → <audio>
```

## 1. Ut av ka9q-radio

- radiod sender hver kanal som en RTP-strøm med multicast på LAN. Kanalen identifiseres med en **SSRC**, og vi bruker frekvensen i Hz som SSRC, for eksempel `3686000`.
- Kanaler opprettes dynamisk med `tune`.
- `pcmrecord --catmode` skriver ren PCM fra én SSRC til stdout. `pcmcat` fantes i eldre versjoner, men er borte i ka9q-radio 2026.12.09.

Målt hos Pål 16.12.2026 med ka9q-radio 2026.12.09:

```bash
tune -r hf.local -s 3686000 -f 3686000 -m lsb -R 12000
pcmrecord --catmode --ssrc 3686000 hf-pcm.local > ring.pcm
```

- Utdata er s16 i maskinens byte-rekkefølge, altså **s16le** på x86, mono, **12 kHz** med `-R 12000`.
- `pcmrecord` leser fra datagruppa (`data =` i radiod-oppsettet, hos oss `hf-pcm.local`), ikke fra statusgruppa `hf.local`.
- Samplingsraten for FM er ikke målt ennå.

## 2. Direkte til Icecast (fase 1, ett sted, uten voter)

Kommandoen ligger i [scripts/ring-til-icecast.sh](../scripts/ring-til-icecast.sh). Med modus som fjerde argument lager den kanalen selv med `tune`. Kjeden spiller til Icecast hos Pål.

```bash
pcmrecord --catmode --ssrc 3686000 hf-pcm.local \
 | ffmpeg -fflags +nobuffer -probesize 32 -analyzeduration 0 \
   -f s16le -ar 12000 -ac 1 -i - \
   -af "adeclick,highpass=f=150,lowpass=f=3000,<autonotch>,afftdn=…,speechnorm=e=3:r=0.0001:l=1" \
   -c:a libmp3lame -b:a 64k -ar 24000 -flush_packets 1 \
   -content_type audio/mpeg -f mp3 \
   icecast://source:PASSORD@ringqso.no:8000/3686.mp3
```

- `speechnorm` jevner ut volumet mellom sterke og svake stasjoner, og det betyr mye på SSB. Vi brukte `loudnorm` før, men den legger til 3 sekunder forsinkelse. `e=3` er mildere enn `e=6.25`, som vi startet med, og løfter mindre sus mellom ordene.
- **64 kbit/s og 24 kHz.** Med 48 kbit/s og 22 050 Hz ble lyden for dårlig (Pål, 16.12.2026). Båndet slipper gjennom 150–3000 Hz. `RINGSDR_BITRATE` og `RINGSDR_FILTER` overstyrer bitraten og filteret uten at skriptet må endres.
- **Støyfiltre** (Pål, 20.12.2026): noiseblanker (`adeclick`), autonotch (NLMS-prediktor med `anlms`) og støyreduksjon (`afftdn`) er på som standard, i den rekkefølgen, før `speechnorm`. radiod har ingen støyfiltre for SSB-kanaler (bare faste spur-notcher i front-enden), så de ligger i ffmpeg. Målt på syntetisk tale med hvit støy, en 1 kHz bæretone og smell: støyen i pausene gikk fra −22 til −45 dBFS, bæretonen ned cirka 13 dB, smellene ned cirka 13 dB, mens talen var nesten uendret. `afftdn` legger til 25 ms forsinkelse, og kjeden bruker cirka 1 % av en CPU-kjerne per strøm. `nf=-32` passer støygulvet AGC-en i radiod holder på et stille bånd (−30 dBFS). Sett `RINGSDR_NB=0`, `RINGSDR_ANF=0` eller `RINGSDR_NR=0` i `/etc/ringsdr/icecast.env` for å skru av ett av dem.
- `-flush_packets 1` og flaggene før `-f s16le` holder forsinkelsen i ffmpeg på cirka 0,2 s. Se [forsinkelse.md](forsinkelse.md).
- Vi bruker MP3 fordi det spilles av overalt, også på eldre iPhones. Opus kan legges til som et ekstra mountpoint.
- Vil vi ta opp ringen, kan `-f tee` skrive til fil samtidig.

## 3. Flere mottakere (mikseren)

- Med `RINGSDR_MOTTAKER=<kallesignal>` sender hver mottaker til `3686-<kallesignal>.mp3`, med tidskode og SNR i MP3-rammene.
- Mikseren på NAS-en legger strømmene på samme tidslinje, velger den beste og sender `3686.mp3`. Se [mikser.md](mikser.md).

## 4. Icecast

- Icecast2 på samme server som ringqso.no, eller på en egen server, bak HTTPS-proxy (`ringqso.no/stream/…` → `localhost:8000`). Proxyen må ha `proxy_buffering off`. Se [config/nginx-stream.conf](../config/nginx-stream.conf).
- `burst-size` må ned fra 65535 til 8192 byte (cirka 1 s på 64 kbit/s), ellers ligger nye lyttere 8 sekunder bak. Se [config/icecast-ringsdr.xml](../config/icecast-ringsdr.xml).
- Ett mountpoint per ring, oppkalt etter frekvensen i kHz: `3686.mp3` for 3686 kHz, `3686.5.mp3` for 3686,5 kHz (Pål, 16.12.2026). ringqso.no kjenner frekvensen og kan lage adressen selv, og navnet passer med SSRC. To ringer på samme frekvens samtidig deler strømmen.
- `ringsdr power --watch --stream` starter `scripts/ring-til-icecast.sh` for hver ring 60 minutter før start (Pål, 17.12.2026) (eller når ringen startes) og stopper den 30 minutter etter at ringen er avsluttet (Pål, 18.12.2026), eller 1 time etter planlagt start om ringen aldri startet. Dør skriptet, startes det igjen etter 5 s, så 10, 20 … opp til 2 min. Navnet på ringen blir stream-navnet i Icecast (`RINGSDR_NAVN`). Adressen og passordet til Icecast leses fra `/etc/ringsdr/icecast.env`.
- Icecast på Synology tillater 10 kilder samtidig (`<sources>`).
- Med mikseren har hver mottaker sitt eget mountpoint, `3686-<kallesignal>.mp3`, som også kan lyttes på direkte.
- `status-json.xsl` viser aktive mountpoints og antall lyttere, og ringsiden bruker den.

## 5. Ringsiden

**Playknapp på ringqso.no.** Legg dette på ringsiden, med frekvensen til ringen i kHz (eller `data-ringsdr-mhz="3.686"`):

```html
<span data-ringsdr="3686"></span>
<script src="https://sdr.ringqso.no/ringsdr-knapp.js" defer></script>
```

[web/ringsdr-knapp.js](../web/ringsdr-knapp.js) ligger på sdr.ringqso.no. Den sjekker `status-json.xsl` hos Icecast hvert 30. sekund mens siden er synlig, viser «▶ Lytt» og antall lyttere bare når strømmen går, og spiller med RingSDR-spilleren under. Siden både status og strøm hentes med `fetch()` fra et annet domene, må Icecast sende `Access-Control-Allow-Origin: *`. Det står i `synology/icecast.xml`. Virker det ikke, er reserven en iframe: `<iframe src="https://sdr.ringqso.no/lytt.html?m=3686.mp3">`.

Vi bruker vår egen spiller, [web/ringsdr-spiller.js](../web/ringsdr-spiller.js), i stedet for en vanlig `<audio src>`. Den holder lytteren under 1 sekund bak det Icecast sender. En vanlig `<audio>` ligger 5–6 sekunder bak, også med lav `burst-size`. Åpner man mp3-adressen rett i nettleseren, blir det enda mer: Pål så rundt 9 sekunder i Chrome, mot omtrent 1 sekund med spilleren.

**Prøve lokalt med Icecast på mottakeren:** Legg en side som [web/eksempel.html](../web/eksempel.html) (for eksempel `lytt.html`, med mountpointet i adressen endret) og `ringsdr-spiller.js` i webroot til Icecast, `/usr/share/icecast2/web`. Da kommer siden og strømmen fra samme origin (`http://<maskin>:8000/lytt.html`), og spilleren får hente strømmen med `fetch()` uten nginx foran. Slik ble omtrent 1 s målt hos Pål.

```html
<button id="lytt">▶ Lytt</button>
<audio id="lyd"></audio>
<script src="/js/ringsdr-spiller.js"></script>
<script>
  const spiller = new RingSDRSpiller(document.getElementById("lyd"), "/stream/3686.mp3");
  document.getElementById("lytt").onclick = () => spiller.start();
</script>
```

- Spilleren skjules når mountpointet ikke er aktivt.
- Siden viser «Sender nå – N lyttere» og hvilken mottaker som er valgt.

## Forsinkelse og båndbredde

- Målet er cirka 3 s med Icecast. Lokalt har vi målt under 1,2 s med alle grepene i [forsinkelse.md](forsinkelse.md), mot 13,7 s med oppsettet vi hadde før. Lytte og svare i sanntid krever fortsatt WebRTC, og det gjør vi ikke nå.
- Med MP3 på 64 kbit/s gir 100 lyttere cirka 6,4 Mbit/s fra serveren.
