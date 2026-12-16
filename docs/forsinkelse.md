# Forsinkelse: ned mot 3 sekunder med Icecast

Vi beholder Icecast (beslutning 4) og bruker ikke WebRTC. Målet er cirka 3 sekunder fra det blir sagt på båndet til lytteren hører det.

## Kort fortalt

| Grep | Hvor | Hva det gir |
|---|---|---|
| `burst-size` 8192 i stedet for 65535 | Icecast | **Den største enkeltgevinsten.** En ny lytter får ikke lenger 8 sekunder gammel lyd først. |
| Egen spiller som hopper fram i bufferen | Ringsiden | Holder lytteren under 1 sekund bak det Icecast sender, også etter hakk i nettet. |
| `loudnorm` erstattet av `speechnorm` | ffmpeg | Fjerner 3 sekunder. `loudnorm` har et vindu på 3 sekunder. |
| `-flush_packets 1` | ffmpeg | Lyden sendes med en gang. Uten den samler ffmpeg opp 32 KB før den sender, og det er 4 sekunder på 64 kbit/s. |
| `-probesize 32 -analyzeduration 0` | ffmpeg | Ffmpeg venter ikke 2 sekunder ved oppstart for å «gjette» formatet. Vi vet allerede at det er rå PCM. |
| `proxy_buffering off` | nginx | Nginx samler ikke opp lyd før den sender videre til lytteren. |
| `queue-size` 128 KB | Icecast | Gir ikke lavere forsinkelse i seg selv, men en lytter som har falt mer enn cirka 16 sekunder bak (64 kbit/s), kobles fra i stedet for å bli liggende etter. |

Oppsettet ligger i [config/icecast-ringsdr.xml](../config/icecast-ringsdr.xml), [config/nginx-stream.conf](../config/nginx-stream.conf), [scripts/ring-til-icecast.sh](../scripts/ring-til-icecast.sh) og [web/ringsdr-spiller.js](../web/ringsdr-spiller.js).

## Målinger

Målt 2026-11-29 med Icecast 2.4.4, ffmpeg og Chromium på én maskin, altså uten internett, HTTPS-proxy og radiod. Testsignalet var en tone som skifter frekvens hvert sekund, slik at spilleren kunne regne ut nøyaktig hvor langt bak den lå.

| Oppsett | Forsinkelse |
|---|---|
| Slik det sto i dokumentasjonen: `loudnorm`, ingen `-flush_packets`, `burst-size` 65535, vanlig `<audio>` | **13,7 s** |
| Vanlig `<audio>`, standard `burst-size` 65535, nye ffmpeg-flagg | 10,7 s |
| Vanlig `<audio>`, `burst-size` 8192 | 5,3–5,7 s |
| RingSDR-spilleren, `burst-size` 65535 | 0,7 s |
| **RingSDR-spilleren, `burst-size` 8192, hele ffmpeg-kjeden med filtre** | **0,7–1,2 s** |
| RingSDR-spilleren, `burst-size` 4096 | 0,4 s |

I virkeligheten kommer dette i tillegg:

- radiod og `pcmrecord --catmode`: trolig under 0,1 s (ikke målt)
- Internett og HTTPS: 0,1–0,5 s
- Mobilnett og svake Wi-Fi: spilleren legger seg da høyere i bufferen, opptil `maks` (2 s)

Med spilleren bør vi altså havne på 1,5–2,5 sekunder. Med vanlig `<audio>` blir det 5–6 sekunder, også med de andre grepene.

Hva ffmpeg alene legger til (rå PCM inn i sanntid, målt etter 6 sekunder):

| Koder og filter | Etterslep |
|---|---|
| MP3, ingen filter | 0,2 s |
| MP3 med `speechnorm` | 0,2 s |
| MP3 med `loudnorm` | 3,2 s |
| MP3 med `dynaudnorm` (standardverdier) | over 8 s |
| MP3 uten `-flush_packets 1` | over 6 s (ingenting kom ut) |
| Opus i Ogg, standard `page_duration` | 2,0 s |
| Opus i Ogg, `-page_duration 100000` | 0,2 s |
| Opus i WebM, `-live 1 -cluster_time_limit 100` | 0,1 s |

## Hvert grep forklart

### 1. Icecast: `burst-size` og `queue-size`

Når en lytter kobler til, sender Icecast de siste `burst-size` byte med en gang, slik at spilleren kan starte raskt. Standarden er 65535 byte. På 64 kbit/s er det 8 sekunder lyd. En vanlig `<audio>` begynner å spille fra starten av det den får, så lytteren ligger 8 sekunder bak fra første stund og henter det aldri inn igjen.

Med 8192 byte er det omtrent 1 sekund på 64 kbit/s (8192 × 8 / 64 000 ≈ 1,0 s). Det er nok til at spilleren starter raskt uten å hakke. Går vi ned til 4096 (0,5 s), sparer vi enda litt, men da er det mindre å gå på hvis nettet hakker i starten. Bytter vi bitrate, må tallet skaleres: `burst-size` ≈ bitrate / 8 × 1 s. (Målingene under ble gjort med 48 kbit/s, der 8192 byte er 1,4 s.)

Hos Pål (16.12.2026, 64 kbit/s, `burst-size` 8192) ga spilleren omtrent 1 sekund. Den samme mp3-adressen åpnet rett i Chrome ga rundt 9 sekunder.

`queue-size` er hvor langt bak en lytter kan ligge før Icecast gir opp den. Det senker ikke forsinkelsen, men hindrer at en lytter med dårlig nett blir hengende langt etter. Spilleren kobler til igjen selv.

`<mount type="default">` gjør at innstillingene gjelder alle mountpoints, også nye ringer. Det er testet at det virker i Icecast 2.4.4.

### 2. Koderen (ffmpeg)

- **`speechnorm` i stedet for `loudnorm`.** `loudnorm` jevner ut volumet, men ser 3 sekunder fram og legger derfor til 3 sekunder. `speechnorm` er laget for tale og jobber bare på noen få millisekunder om gangen. SSB-presetene i radiod har AGC fra før, så kanskje trenger vi ikke noe volumfilter i det hele tatt. **Det må prøves med øret** på en ekte ring.
- **`-flush_packets 1`** gjør at hver MP3-ramme sendes til Icecast med en gang.
- **`-fflags +nobuffer -probesize 32 -analyzeduration 0`** gjør at ffmpeg starter med en gang. Uten dem leser den 2 sekunder før den begynner å kode. Det er bare ved oppstart, men da kommer streamen 2 sekunder senere i gang.

### 3. MP3 eller Opus?

Selve kodeken betyr lite. MP3 legger til 0,2 sekunder. Opus med korte rammer (20 ms) er like raskt, **men bare hvis containeren er satt opp riktig**. Ogg samler som standard opp 1 sekund per side, og det ga 2 sekunder etterslep. Bruker vi Opus, må vi ha `-page_duration 100000` (Ogg) eller `-live 1 -cluster_time_limit 100` (WebM).

Vi blir derfor ved MP3 til lytterne. Det virker overalt, og MediaSource støtter `audio/mpeg` i Chrome og Edge. Safari og Firefox skal også støtte det, men det må testes. Opus kan komme som et ekstra mountpoint senere hvis vi vil spare båndbredde. Mellom agenten og voteren (fase 2) bruker vi Opus med 20 ms rammer, og da gjelder det samme om containeren.

### 4. nginx foran Icecast

Nginx buffrer svar fra Icecast som standard. Med `proxy_buffering off` går hver bit rett videre. Strømmen må gå via samme domene som ringsiden (`ringqso.no/stream/…`), for Icecast sender ikke CORS-hoder, og uten dem får ikke spilleren lov til å hente strømmen med `fetch()`.

### Kilden kan ikke gå gjennom en HTTP-proxy

ffmpeg sin `icecast://` sender lyden med PUT uten `Content-Length` og uten `Transfer-Encoding: chunked`, slik Icecast 2.4 vil ha det. En HTTP-proxy i nginx (`location` + `proxy_pass`) kan ikke sende en slik body videre. Den ser en tom forespørsel, så Icecast får aldri noen kilde. Det gjelder også med `proxy_request_buffering off`.

Kilden må derfor gå rett til Icecast (port 8000) eller gjennom en ren TCP-proxy som bare pakker ut TLS. Det er det [synology/nginx-stream.conf](../synology/nginx-stream.conf) gjør, med nginx sin `stream`-modul. Både lytterne og kilden bruker da port 443. En TCP-proxy buffrer ingenting og legger ikke til forsinkelse. Ulempene er at `/admin` ikke kan sperres i nginx (bruk et sterkt admin-passord) og at Icecast ser proxyen som klientadresse.

Mottakeren sender da med `ICECAST_URL=sdr.ringqso.no:443` og `ICECAST_TLS=1`.

[config/nginx-stream.conf](../config/nginx-stream.conf) (`location /stream/` på ringqso.no) virker fortsatt for **lytterne**, men ikke for kilden.

Målt utenfra 16.12.2026 via sdr.ringqso.no: rundt 1 s forsinkelse med RingSDR-spilleren, det samme som på LAN.

### 5. Spilleren på ringsiden

[web/ringsdr-spiller.js](../web/ringsdr-spiller.js) henter strømmen med `fetch()` og legger den i en MediaSource-buffer. Fire ganger i sekundet sjekker den hvor langt bak det nyeste den har mottatt den spiller:

- Mer enn `maks` (2 s) bak: hopp fram til 0,8 s før slutten av bufferen.
- Litt bak: spill 4 % fortere til den har tatt det igjen. Det hører man knapt på tale.
- Mister den forbindelsen, kobler den til igjen etter 1, 2, 4 … sekunder, høyst 30. Det går mot Icecast og ikke mot ringqso.no-API-et, så regelen om høyst én API-forespørsel i minuttet gjelder ikke her.

Har nettleseren ikke MediaSource for MP3 (eldre iPhone før iOS 17.1), brukes vanlig `<audio>`. Spilleren prøver da å hoppe fram, og hjelper ikke det, kobler den til på nytt.

Bruk på ringsiden (se [web/eksempel.html](../web/eksempel.html)):

```html
<button id="lytt">▶ Lytt</button>
<audio id="lyd"></audio>
<script src="/js/ringsdr-spiller.js"></script>
<script>
  const spiller = new RingSDRSpiller(document.getElementById("lyd"), "/stream/ring-12.mp3");
  document.getElementById("lytt").onclick = () => spiller.start();
</script>
```

`maal` og `maks` kan justeres: `new RingSDRSpiller(lyd, url, { maal: 0.8, maks: 2.0 })`. Lavere verdier gir mindre forsinkelse, men mer hakking på dårlig nett.

### 6. Voteren (fase 2)

Voteren skal ha en jitterbuffer for å kunne justere strømmene fra stedene mot hverandre. Holder vi den på 0,3–0,5 s i stedet for 0,5–1 s, havner vi fortsatt under 3 sekunder totalt.

## Må testes på ekte oppsett

- Forsinkelsen gjennom internett og HTTPS på ringqso.no, på PC og mobil
- Om `speechnorm` låter bra på SSB, eller om AGC-en i radiod holder alene
- Spilleren i Safari på iPhone og Mac og i Firefox. Den er bare testet i Chromium.
- Om `burst-size` 8192 gir hakking i starten på mobilnett
