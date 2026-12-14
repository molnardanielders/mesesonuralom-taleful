#!/bin/sh
# Mesegép – NAS-forrás csatolása (rendszergazdaként fut, a mesegep-nas.service indítja).
#
# A kezelőoldal a beállítást a /var/lib/mesegep/nas-keres.json fájlba írja (csak a mese
# felhasználó olvashatja); ez a szkript átveszi, a jelszót root-only helyre teszi,
# a kérést törli, majd CSAK OLVASÁSRA csatolja a megadott mappát.
# Szabály: kizárólag egy "Mesegep" nevű mappa csatolható (a NAS többi tartalmához nem nyúlunk).
# Licenc: GPLv3
set -u
ST=${MESEGEP_STATE:-/var/lib/mesegep}; ETC=${MESEGEP_ETC:-/etc/mesegep}   # (a tesztekhez felülírható)
REQ=$ST/nas-keres.json
STATUS=$ST/nas-allapot.json
CONF=$ETC/nas.json
CRED=$ETC/nas.cred
MNT=${MESEGEP_NAS_MNT:-/mnt/mesegep-nas}
umask 077

status() {  # status ÁLLAPOT ÜZENET
  python3 -I - "$1" "$2" "$STATUS" <<'EOF'
import json, sys, time
state, msg, path = sys.argv[1:4]
with open(path, "w", encoding="utf-8") as f:
    json.dump({"state": state, "message": msg, "time": time.time()}, f, ensure_ascii=False)
EOF
  chown mese:mese "$STATUS"; chmod 644 "$STATUS"
}

# 1) új beállítás a kezelőoldalról
if [ -f "$REQ" ]; then
  OUT=$(python3 -I - "$REQ" "$CONF" "$CRED" <<'EOF'
import json, re, sys, unicodedata
req, conf, cred = sys.argv[1:4]
try:
    d = json.load(open(req, encoding="utf-8"))
except Exception:
    print("hiba:A kérés nem olvasható."); sys.exit()
if d.get("action") == "off":
    print("off"); sys.exit()
host = str(d.get("host", "")).strip()
path = unicodedata.normalize("NFC", str(d.get("path", "")).strip().strip("/"))
user = str(d.get("user", "")).strip()
pw = str(d.get("password", ""))
parts = [p for p in path.split("/") if p]
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", host):
    print("hiba:A NAS címe érvénytelen (csak név vagy IP-cím, pl. DiskStation.local)."); sys.exit()
if len(parts) < 2 or any(p in (".", "..") or not re.fullmatch(r"[^\\:*?\"<>|\x00-\x1f]+", p) for p in parts):
    print("hiba:A mappa útvonala érvénytelen (megosztás/mappa, pl. Video/Mesegep)."); sys.exit()
if parts[-1].casefold() != "mesegep":
    print("hiba:Csak egy Mesegep nevű mappa csatolható (pl. Video/Mesegep)."); sys.exit()
if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", user):
    print("hiba:A felhasználónév érvénytelen."); sys.exit()
if not pw or "\n" in pw or "\r" in pw:
    print("hiba:Adj meg jelszót."); sys.exit()
with open(cred, "w", encoding="utf-8") as f:
    f.write(f"username={user}\npassword={pw}\n")
with open(conf, "w", encoding="utf-8") as f:
    json.dump({"host": host, "path": "/".join(parts), "user": user}, f, ensure_ascii=False)
print("ok")
EOF
)
  rm -f "$REQ"
  case "$OUT" in
    off)
      umount -l "$MNT" 2>/dev/null
      rm -f "$CONF" "$CRED"
      status off "A NAS-forrás kikapcsolva."
      exit 0 ;;
    hiba:*)
      status hiba "${OUT#hiba:}"
      exit 0 ;;
  esac
  chmod 600 "$CRED"; chown root:root "$CRED"
  chmod 644 "$CONF"
  umount -l "$MNT" 2>/dev/null   # új beállítás: újracsatolás
fi

# 2) csatolás (indításkor és beállítás után); ha már csatolva van, nincs teendő
[ -f "$CONF" ] && [ -f "$CRED" ] || { status off "Nincs beállítva NAS-forrás."; exit 0; }
mountpoint -q "$MNT" && { status ok "Csatlakozva."; exit 0; }
install -d -m 755 "$MNT"
SRC=$(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print("//%s/%s" % (d["host"], d["path"]))' "$CONF")
UID_M=$(id -u mese); GID_M=$(id -g mese)
OPTS="ro,credentials=$CRED,uid=$UID_M,gid=$GID_M,file_mode=0444,dir_mode=0555,iocharset=utf8,noserverino,nosuid,nodev,noexec"
TRIES=${1:-1}
try_mount() {  # különböző SMB-változatokkal próbálkozunk: a Synology beállításától függ, melyik megy
  for V in "" ",vers=3.0" ",vers=2.1" ",vers=3.0,sec=ntlmssp"; do
    if E=$(mount -t cifs "$SRC" "$MNT" -o "$OPTS$V" 2>&1); then return 0; fi
    ERR="$E"
    case "$E" in *"error(13)"*|*"error(2)"*|*"error(112)"*|*"error(113)"*|*"error(115)"*) return 1 ;; esac   # ezeken a változat nem segít
  done
  return 1
}
i=0; ERR=""
while [ "$i" -lt "$TRIES" ]; do
  i=$((i + 1))
  if try_mount; then
    status ok "Csatlakozva."
    exit 0
  fi
  [ "$i" -lt "$TRIES" ] && sleep 15
done
CODE=$(echo "$ERR" | grep -o 'error([0-9]*)' | head -1)
KERN=$(dmesg 2>/dev/null | grep -i 'cifs\|smb' | tail -2 | sed 's/^\[[^]]*\] *//' | tr '\n' ' ' | cut -c1-200)
case "$CODE" in
  "error(13)") MSG="A NAS elutasította a belépést: hibás felhasználónév/jelszó, vagy nincs olvasási jog a mappára." ;;
  "error(2)") MSG="A megadott mappa nem található a NAS-on (ellenőrizd: megosztás/mappa, pl. Video/Mesegep)." ;;
  "error(112)"|"error(113)"|"error(115)"|"error(110)") MSG="A NAS nem érhető el ezen a címen (be van kapcsolva? jó az IP-cím? be van kapcsolva rajta az SMB?)." ;;
  "error(95)") MSG="A NAS nem fogadja a kapcsolat módját (SMB-változat). Synology: Vezérlőpult → Fájlszolgáltatások → SMB → Speciális beállítások: a legalacsonyabb SMB-protokoll legyen SMB2." ;;
  *) MSG="Nem sikerült csatlakozni." ;;
esac
DETAIL=$(echo "$ERR" | grep -v 'Refer to the mount.cifs' | tr '\n' ' ' | cut -c1-200)
status hiba "$MSG [Részletek: ${CODE:-?} ${DETAIL} ${KERN}]"
exit 0
