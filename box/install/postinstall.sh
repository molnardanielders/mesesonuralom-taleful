#!/bin/sh
# Mesegép – a telepítés utolsó lépése.
# A Debian-telepítő futtatja a friss rendszerben, rendszergazdaként, újraindítás előtt.
set -u
SRC=/tmp/mesegep-telepito
LOG=/var/log/mesegep-telepites.log
exec >>"$LOG" 2>&1
echo "== $(date '+%F %T') mesegép telepítése =="

# 1) a program
install -d -m 755 /opt/mesegep
cp -a "$SRC/box/." /opt/mesegep/

# 2) jelszó: kezelőoldal, Mesek megosztás, képernyőmegosztás
PW=$(cat "$SRC/titok")
install -d -m 755 /etc/mesegep
python3 - "$PW" <<'EOF'
import hashlib, json, os, sys
pw = sys.argv[1].encode()
salt = os.urandom(16)
it = 200000
with open("/etc/mesegep/admin.json", "w") as f:
    json.dump({"user": "mese", "salt": salt.hex(), "iter": it,
               "hash": hashlib.pbkdf2_hmac("sha256", pw, salt, it).hex()}, f)
EOF
chown root:mese /etc/mesegep/admin.json
chmod 640 /etc/mesegep/admin.json
printf '%s\n%s\n' "$PW" "$PW" | smbpasswd -s -a mese && echo "Samba-jelszó beállítva"
install -d -o mese -g mese -m 700 /home/mese/.vnc
x11vnc -storepasswd "$PW" /home/mese/.vnc/passwd >/dev/null 2>&1 && echo "VNC-jelszó beállítva"
chown mese:mese /home/mese/.vnc/passwd 2>/dev/null
chmod 600 /home/mese/.vnc/passwd 2>/dev/null

# 3) rendszerbeállítások (ugyanaz, mint frissítéskor)
sh /opt/mesegep/system/apply.sh

# 4) az első frissítés a GitHubról hozza a legújabb változatot
echo "telepito" > /var/lib/mesegep/box.tree
chown mese:mese /var/lib/mesegep/box.tree
echo "== kész =="
