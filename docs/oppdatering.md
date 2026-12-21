# Oppdatering av mottakeren

Mottakeren henter ny kode selv fra GitHub. Repoet er offentlig, så det trengs ingen nøkkel. `/opt/ringsdr` er en git-klone, og `ringsdr-oppdater.timer` kjører [scripts/oppdater-mottaker.sh](../scripts/oppdater-mottaker.sh) en gang i timen:

1. Hopper over runden hvis en ring strømmes nå (`ring-til-icecast.sh` kjører).
2. `git fetch` og `git merge --ff-only` mot `main`.
3. Kopierer servicefiler som er endret, til `/etc/systemd/system/`, og kjører `daemon-reload`.
4. Starter `ringsdr-power` på nytt hvis agenten eller strømskriptet er endret, og `ringsdr-wspr` hvis WSPR-delen er endret.

Det spør ikke ringqso.no-API-et. Lokale innstillinger ligger i `/etc/ringsdr/` og `/etc/radio/`, og de blir ikke rørt.

Selve Proxmox-verten oppdateres for seg, en gang i uka, se [proxmox-oppdatering.md](proxmox-oppdatering.md).

Dette er en enkel løsning for én mottaker vi eier selv. Signerte utgivelser for andres mottakere er beskrevet i [agent.md](agent.md#selvoppdatering).

## Gjøre en eksisterende mottaker om til en git-klone

Kjør dette i containeren som root:

```bash
apt-get install -y git
git clone https://github.com/paalajohansen/RingSDR.git /opt/ringsdr.ny
mv /opt/ringsdr /opt/ringsdr.gammel && mv /opt/ringsdr.ny /opt/ringsdr
cd /opt/ringsdr
cp config/ringsdr-power.service config/ringsdr-oppdater.service config/ringsdr-oppdater.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now ringsdr-oppdater.timer
systemctl restart ringsdr-power
```

Når alt virker, kan `/opt/ringsdr.gammel` slettes.

## For hånd

```bash
/opt/ringsdr/scripts/oppdater-mottaker.sh        # bare når ingen ring strømmes
/opt/ringsdr/scripts/oppdater-mottaker.sh --nå   # uansett
journalctl -u ringsdr-oppdater                    # hva timeren har gjort
```
