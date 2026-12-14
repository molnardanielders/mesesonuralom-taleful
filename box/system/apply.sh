#!/bin/sh
# Mesegép – rendszerbeállítások alkalmazása (rendszergazdaként fut).
# Telepítéskor és minden frissítéskor lefut; többször futtatva is ugyanazt az állapotot adja.
set -u
S=/opt/mesegep/system
LIVE=0; [ -d /run/systemd/system ] && LIVE=1      # telepítés közben (chroot) nincs futó systemd
log() { echo "apply: $*"; }

# 1) hiányzó csomagok (frissítés hozhat újat)
MISSING=""
for p in $(grep -v '^#' "$S/packages.txt"); do
  dpkg -s "$p" >/dev/null 2>&1 || MISSING="$MISSING $p"
done
if [ -n "$MISSING" ]; then
  log "csomagok telepítése:$MISSING"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq || true
  # félbemaradt csomagok rendbetétele, különben minden további telepítés elakad
  dpkg --configure -a >/dev/null 2>&1 || true
  apt-get install -y -qq -f >/dev/null 2>&1 || true
  apt-get install -y -qq $MISSING || log "nem sikerült:$MISSING"
fi

# 2) mappák
install -d -o mese -g mese -m 755 /var/lib/mesegep /srv/mesek
install -d -m 755 /etc/mesegep
chmod 755 "$S"/*.sh "$S/xinitrc"

# 3) rendszerfájlok
changed() { ! cmp -s "$1" "$2"; }
put() {  # put FORRÁS CÉL MÓD
  if changed "$1" "$2"; then install -D -m "$3" "$1" "$2"; return 0; fi
  return 1
}
put "$S/mesegep-server.service" /etc/systemd/system/mesegep-server.service 644
put "$S/mesegep-update.service" /etc/systemd/system/mesegep-update.service 644
put "$S/mesegep-update.timer"   /etc/systemd/system/mesegep-update.timer 644
put "$S/getty-autologin.conf"   /etc/systemd/system/getty@tty1.service.d/autologin.conf 644
put "$S/polkit-mesegep.rules"   /etc/polkit-1/rules.d/50-mesegep.rules 644
put "$S/avahi-mesegep.service"  /etc/avahi/services/mesegep.service 644
put "$S/chromium-policy.json"   /etc/chromium/policies/managed/mesegep.json 644
put "$S/mesegep-nas.service"    /etc/systemd/system/mesegep-nas.service 644
install -d -m 755 /mnt/mesegep-nas                        # a NAS Mesegep mappája ide csatolódik (csak olvasás)
[ -f /etc/mesegep/nas.cred ] && chmod 600 /etc/mesegep/nas.cred
SMB_CHANGED=0
put "$S/smb.conf" /etc/samba/smb.conf 644 && SMB_CHANGED=1
if visudo -cf "$S/sudoers-mesegep" >/dev/null; then
  put "$S/sudoers-mesegep" /etc/sudoers.d/mesegep 440
else
  log "a sudoers-fájl hibás, kihagyva"
fi
install -m 644 -o mese -g mese "$S/bash_profile" /home/mese/.bash_profile

# 4) a kábeles hálózatot is a NetworkManager kezelje (így a Wi-Fi és a kábel egy helyen van)
if grep -qE '^(auto|allow-hotplug) +(en|eth)' /etc/network/interfaces 2>/dev/null; then
  printf 'auto lo\niface lo inet loopback\n' > /etc/network/interfaces
  log "a hálózatot ezentúl a NetworkManager kezeli"
fi

# 5) gyors, csendes indulás
if [ -f /etc/default/grub ] && ! grep -q '^GRUB_TIMEOUT=1$' /etc/default/grub; then
  sed -i 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=1/; s/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT="quiet loglevel=3"/' /etc/default/grub
  update-grub >/dev/null 2>&1 || true
fi

# 6) szolgáltatások
systemctl enable mesegep-server.service mesegep-update.timer smbd avahi-daemon NetworkManager >/dev/null 2>&1 || true
# SSH (távoli parancssor): alapból kikapcsolva, a napi munkához nem kell.
# Visszakapcsolás: a tárolóban SSH=be-re állítva, a következő frissítéskor bekapcsol.
SSH=ki
if [ "$SSH" = be ]; then
  systemctl enable ssh.service >/dev/null 2>&1 || true
  [ "$LIVE" = 1 ] && systemctl start ssh.service 2>/dev/null || true
else
  for u in ssh.socket ssh.service; do   # egyenként, hogy egy hiányzó egység ne akassza meg a másikat
    systemctl disable "$u" >/dev/null 2>&1 || true
    [ "$LIVE" = 1 ] && systemctl stop "$u" 2>/dev/null || true
  done
fi

if [ "$LIVE" = 1 ]; then
  systemctl daemon-reload
  [ "$SMB_CHANGED" = 1 ] && systemctl restart smbd
  systemctl reload avahi-daemon 2>/dev/null || true
  systemctl start mesegep-update.timer 2>/dev/null || true
fi
log "kész"
