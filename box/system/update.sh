#!/bin/sh
# Mesegép – frissítés a nyilvános GitHub-tárolóból.
# Ha a tároló box/ mappája változott, átmásolja, alkalmazza a rendszerbeállításokat,
# újraindítja a szervert, és szól a felületnek, hogy töltse újra magát (mese közben nem).
set -u
REPO_URL=https://github.com/molnardanielders/mesesonuralom-taleful
BRANCH=main
REPO=/var/lib/mesegep/repo
TREE=/var/lib/mesegep/box.tree
log() { echo "$(date '+%F %T') $*"; }

if [ ! -d "$REPO/.git" ]; then
  rm -rf "$REPO"
  git clone -q --depth 1 -b "$BRANCH" "$REPO_URL" "$REPO" || { log "A tároló nem érhető el."; exit 0; }
fi
git -C "$REPO" fetch -q --depth 1 origin "$BRANCH" || { log "Nincs hálózat, később újra."; exit 0; }
git -C "$REPO" reset -q --hard "origin/$BRANCH"

[ -d "$REPO/box" ] || { log "A tárolóban még nincs box mappa."; exit 0; }
NEW=$(git -C "$REPO" rev-parse "HEAD:box")
OLD=$(cat "$TREE" 2>/dev/null || true)
[ "$NEW" = "$OLD" ] && exit 0

if curl -fs http://127.0.0.1/api/internal/busy | grep -q '"busy": true'; then
  log "Épp mese megy, a frissítés a következő körben."
  exit 0
fi

log "Új változat érkezett: $NEW"
rsync -a --delete "$REPO/box/" /opt/mesegep/
sh /opt/mesegep/system/apply.sh || log "Figyelem: a rendszerbeállítás hibát jelzett."
echo "$NEW" > "$TREE"
systemctl restart mesegep-server.service
sleep 4
# a böngészőt újraindítjuk, így az új indítási beállítások is érvényesek lesznek
pkill -f 'class=mesegep-kiosk' || curl -fs -X POST http://127.0.0.1/api/internal/reload >/dev/null 2>&1 || true
log "Frissítve."
