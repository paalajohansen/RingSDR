#!/bin/sh
# Strøm én ring fra radiod til Icecast med lav forsinkelse (fase 1, uten voter).
#
#   ICECAST_PASSORD=... scripts/ring-til-icecast.sh <ssrc> <mountpoint> [samplingsrate] [modus]
#   ICECAST_PASSORD=... scripts/ring-til-icecast.sh 3686000 ring-12.mp3 12000 lsb
#
# Hvert flagg er forklart i docs/forsinkelse.md. Med modus lager skriptet
# kanalen selv med tune. RADIOD_STATUS og RADIOD_DATA overstyrer hf.local og
# hf-pcm.local.
set -eu

SSRC=${1:?ssrc mangler}
MOUNT=${2:?mountpoint mangler}
RATE=${3:-12000}
STATUS=${RADIOD_STATUS:-hf.local}
ICECAST=${ICECAST_URL:-ringqso.no:8000}
: "${ICECAST_PASSORD:?sett ICECAST_PASSORD}"

DATA=${RADIOD_DATA:-hf-pcm.local}
MODUS=${4:-}
# Med modus (lsb/usb/am …) lager vi kanalen selv. SSRC er frekvensen i Hz.
# Uten modus må agenten ha laget den med tune først.
if [ -n "$MODUS" ]; then
    tune -r "$STATUS" -s "$SSRC" -f "$SSRC" -m "$MODUS" -R "$RATE" >/dev/null
fi
# pcmcat finnes ikke lenger i ka9q-radio. pcmrecord --catmode skriver ren PCM
# fra én SSRC til stdout: s16 i maskinens byte-rekkefølge (s16le på x86),
# målt 16.12.2026 med ka9q-radio 2026.12.09.
pcmrecord --catmode --ssrc "$SSRC" "$DATA" \
 | ffmpeg -hide_banner -loglevel warning \
     -fflags +nobuffer -probesize 32 -analyzeduration 0 \
     -f s16le -ar "$RATE" -ac 1 -i - \
     -af "highpass=f=200,lowpass=f=2800,speechnorm=e=6.25:r=0.00001:l=1" \
     -c:a libmp3lame -b:a 48k -ar 22050 \
     -flush_packets 1 \
     -content_type audio/mpeg -f mp3 \
     "icecast://source:${ICECAST_PASSORD}@${ICECAST}/${MOUNT}"
