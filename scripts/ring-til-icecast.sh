#!/bin/sh
# Strøm én ring fra radiod til Icecast med lav forsinkelse (fase 1, uten voter).
#
#   ICECAST_PASSORD=... scripts/ring-til-icecast.sh <ssrc> <mountpoint> [samplingsrate] [modus]
#   ICECAST_PASSORD=... scripts/ring-til-icecast.sh 3686000 3686.mp3 12000 lsb
#
# Mountpointet er frekvensen i kHz (3686.mp3). Agenten (ringsdr power --stream)
# starter skriptet selv for hver ring. RINGSDR_NAVN blir stream-navnet i
# Icecast, for eksempel navnet på ringen.
#
# Hvert flagg er forklart i docs/forsinkelse.md. Med modus lager skriptet
# kanalen selv med tune. RADIOD_STATUS og RADIOD_DATA overstyrer hf.local og
# hf-pcm.local. RINGSDR_BITRATE og RINGSDR_FILTER overstyrer bitraten og
# hele ffmpeg-filteret. RINGSDR_NB, RINGSDR_ANF og RINGSDR_NR (0 = av) styrer
# støyfiltrene hver for seg.
# RINGSDR_MOTTAKER=LB7PJ (flere mottakere, docs/mikser.md): agenten sender da
# til 3686-lb7pj.mp3, og ringsdr.tidsstempel legger tidskode og SNR inn i
# MP3-rammene og sender til Icecast selv. Mikseren på NAS-en lager 3686.mp3.
# ICECAST_TLS=1 sender over HTTPS, for eksempel ICECAST_URL=sdr.ringqso.no:443
# når Icecast står bak en TLS-proxy (synology/).
set -eu

SSRC=${1:?ssrc mangler}
MOUNT=${2:?mountpoint mangler}
RATE=${3:-12000}
STATUS=${RADIOD_STATUS:-hf.local}
ICECAST=${ICECAST_URL:-ringqso.no:8000}
: "${ICECAST_PASSORD:?sett ICECAST_PASSORD}"

DATA=${RADIOD_DATA:-hf-pcm.local}
MODUS=${4:-}
# 64 kbit/s og 24 kHz ut. Med 48k/22050 Hz ble lyden for dårlig (16.12.2026).
# burst-size 8192 i Icecast er da rundt 1 s.
BITRATE=${RINGSDR_BITRATE:-64k}
# Støyfiltre (docs/lydstrom.md), alle på som standard. Sett RINGSDR_NB=0,
# RINGSDR_ANF=0 eller RINGSDR_NR=0 for å skru av ett av dem. radiod har ingen
# støyfiltre for SSB-kanaler, så de ligger her i ffmpeg.
#  NB  (noiseblanker): adeclick fjerner korte smell (tenning, gjerdeapparat,
#      lyn) før båndpasset, mens de fortsatt er smale.
#  ANF (autonotch): NLMS-prediktor. Lyden forsinket 18 sampler (1,5 ms) er
#      inngangen, lyden selv er ønsket signal, og out_mode=o gir ønsket minus
#      prediksjon. Bæretoner kan predikeres og trekkes fra, tale knapt.
#  NR  (støyreduksjon): afftdn. nf=-32 dBFS passer støygulvet som AGC-en i
#      radiod holder når båndet er stille (headroom -15 dB + threshold -15 dB).
NB=""; ANF=""; NR=""
[ "${RINGSDR_NB:-1}" = 0 ] || NB="adeclick,"
[ "${RINGSDR_ANF:-1}" = 0 ] || ANF=",asplit[nf_a][nf_b];[nf_b]adelay=delays=18S[nf_d];[nf_d][nf_a]anlms=order=128:mu=0.001:out_mode=o"
[ "${RINGSDR_NR:-1}" = 0 ] || NR=",afftdn=nr=18:nf=-32:tn=1"
# speechnorm med e=3 i stedet for 6.25: mildere, og løfter mindre sus mellom ordene.
# Den står sist, så den ikke løfter støyen før filtrene har tatt den.
FILTER=${RINGSDR_FILTER:-${NB}highpass=f=150,lowpass=f=3000${ANF}${NR},speechnorm=e=3:r=0.0001:l=1}
# Med modus (lsb/usb/am …) lager vi kanalen selv. SSRC er frekvensen i Hz.
# Uten modus må agenten ha laget den med tune først.
if [ -n "$MODUS" ]; then
    tune -r "$STATUS" -s "$SSRC" -f "$SSRC" -m "$MODUS" -R "$RATE" >/dev/null
fi
# pcmcat finnes ikke lenger i ka9q-radio. pcmrecord --catmode skriver ren PCM
# fra én SSRC til stdout: s16 i maskinens byte-rekkefølge (s16le på x86),
# målt 16.12.2026 med ka9q-radio 2026.12.09.
set -- ffmpeg -hide_banner -loglevel warning \
     -fflags +nobuffer -probesize 32 -analyzeduration 0 \
     -f s16le -ar "$RATE" -ac 1 -i - \
     -af "$FILTER" \
     -c:a libmp3lame -b:a "$BITRATE" -ar 24000 \
     -flush_packets 1

if [ -n "${RINGSDR_MOTTAKER:-}" ]; then
    # Koderen skriver MP3 til tidsstempel, som setter inn tidskoden og sender.
    AGENT=$(cd "$(dirname "$0")/../agent" && pwd)
    pcmrecord --catmode --ssrc "$SSRC" "$DATA" \
     | PYTHONPATH="$AGENT" ICECAST_URL="$ICECAST" RINGSDR_NAVN="${RINGSDR_NAVN:-RingSDR $MOUNT}" \
       python3 -m ringsdr.tidsstempel "$MOUNT" "$RATE" "$@" -id3v2_version 0 -f mp3 pipe:1
else
    pcmrecord --catmode --ssrc "$SSRC" "$DATA" \
     | "$@" \
         -ice_name "${RINGSDR_NAVN:-RingSDR $MOUNT}" \
         -content_type audio/mpeg -tls "${ICECAST_TLS:-0}" -f mp3 \
         "icecast://source:${ICECAST_PASSORD}@${ICECAST}/${MOUNT}"
fi
