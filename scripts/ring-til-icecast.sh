#!/bin/sh
# Strøm én ring fra radiod til Icecast med lav forsinkelse (fase 1, uten voter).
#
#   ICECAST_PASSORD=... scripts/ring-til-icecast.sh <ssrc> <mountpoint> [samplingsrate]
#   ICECAST_PASSORD=... scripts/ring-til-icecast.sh 3686000 ring-12.mp3 12000
#
# Hvert flagg er forklart i docs/forsinkelse.md. Syntaksen til pcmcat og
# samplingsraten per modus er ikke verifisert ennå (se docs/lydstrom.md).
set -eu

SSRC=${1:?ssrc mangler}
MOUNT=${2:?mountpoint mangler}
RATE=${3:-12000}
STATUS=${RADIOD_STATUS:-hf.local}
ICECAST=${ICECAST_URL:-ringqso.no:8000}
: "${ICECAST_PASSORD:?sett ICECAST_PASSORD}"

pcmcat -2 "$STATUS" "$SSRC" \
 | ffmpeg -hide_banner -loglevel warning \
     -fflags +nobuffer -probesize 32 -analyzeduration 0 \
     -f s16le -ar "$RATE" -ac 1 -i - \
     -af "highpass=f=200,lowpass=f=2800,speechnorm=e=6.25:r=0.00001:l=1" \
     -c:a libmp3lame -b:a 48k -ar 22050 \
     -flush_packets 1 \
     -content_type audio/mpeg -f mp3 \
     "icecast://source:${ICECAST_PASSORD}@${ICECAST}/${MOUNT}"
