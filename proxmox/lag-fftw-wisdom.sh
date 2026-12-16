#!/bin/bash
# Lager FFTW-wisdom for radiod med RX-888 på 64,8 MHz (docs/proxmox.md).
# Uten wisdom bruker radiod en raskere, dårligere plan ved oppstart. Det går
# som regel greit på x86, men en plan laget på forhånd gir lavere CPU-last.
#
#   sudo proxmox/lag-fftw-wisdom.sh [timer]     (standard: høyst 6 timer)
#
# Wisdom gjelder bare den CPU-en den er laget på. Lag den på Proxmox-verten
# der VM-en skal kjøre, med CPU-type «host». Kjør den mens radiod står.
#
# rof1620000 = 64,8 MHz * 0,02 s * 5/4 (fram-FFT). cob300/600/1200 = bak-FFT
# for kanaler på 12, 24 og 48 kHz. -T 1 må være med (radiod bruker tråder).
set -euo pipefail
TIMER=${1:-6}
cd /etc/fftw
ny=nwisdom.$(date +%Y%m%d%H%M)
touch "$ny"
systemctl stop radiod@ringsdr-hf 2>/dev/null || true
time fftwf-wisdom -v -T 1 -t "$TIMER" -o "$ny" rof1620000 cob300 cob600 cob1200
gammel=$(stat -c %s wisdomf 2>/dev/null || echo 0)
if [ "$(stat -c %s "$ny")" -gt "$gammel" ]; then
    [ -f wisdomf ] && cp -p wisdomf "wisdomf.$(date +%Y%m%d%H%M)"
    cp "$ny" wisdomf
    chgrp radio wisdomf 2>/dev/null || true
    chmod 0664 wisdomf
    echo "Ny wisdom i /etc/fftw/wisdomf"
else
    echo "Den nye fila er ikke større enn den gamle, beholder /etc/fftw/wisdomf" >&2
fi
