#!/bin/bash
# Kjøres inne i VM-en av proxmox/lag-mal.sh rett før den blir gjort om til mal.
# Fjerner alt som skal være unikt for hver klone, så cloud-init og systemd
# lager det på nytt ved første oppstart.
set -euo pipefail

systemctl stop ringsdr-power ringsdr-wspr wspr-decoded radiod@ringsdr-hf icecast2 2>/dev/null || true

# Nye Icecast-passord på hver klone (ringsdr-forste-oppstart.service).
rm -f /var/lib/ringsdr/forste-oppstart-ferdig /var/lib/ringsdr/wspr-state.json
rm -f /etc/ringsdr/wspr.env
rm -rf /var/lib/ringsdr-mal /usr/local/sbin/ringsdr-bygg-mal

# cloud-init skal kjøre som første gang: brukernavn, SSH-nøkler, vertsnavn og nett.
cloud-init clean --logs --seed
rm -f /etc/ssh/ssh_host_*
# «uninitialized» gir ny machine-id (og dermed ny DHCP-klient-id) på hver klone.
echo uninitialized > /etc/machine-id
rm -f /var/lib/dbus/machine-id

apt-get clean
rm -rf /var/lib/apt/lists/* /root/ringsdr.tar.gz /var/tmp/* /tmp/*
journalctl --rotate >/dev/null 2>&1 || true
journalctl --vacuum-time=1s >/dev/null 2>&1 || true
: > /var/log/wspr.log 2>/dev/null || true
rm -f /root/.bash_history
fstrim -av >/dev/null 2>&1 || true
sync
echo klar
