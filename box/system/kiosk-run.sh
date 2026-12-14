#!/bin/sh
# Mesegép – a böngésző egyszeri elindítása a tévén (az xinitrc hívja újra és újra)
# Licenc: GPLv3
PROFILE="$HOME/.config/mesegep-kiosk"
LOG=/var/lib/mesegep
sed -i 's/"exited_cleanly":false/"exited_cleanly":true/; s/"exit_type":"Crashed"/"exit_type":"Normal"/' \
  "$PROFILE/Default/Preferences" 2>/dev/null
# ablakkeret-kezelő nincs, ezért a méretet mi adjuk meg (különben fél képernyős lenne)
GEOM=$(xrandr --current 2>/dev/null | awk '/ connected/ && match($0,/[0-9]+x[0-9]+\+[0-9]+\+[0-9]+/){split(substr($0,RSTART,RLENGTH),a,/[x+]/); print a[1]","a[2]; exit}')
[ -z "$GEOM" ] && GEOM=1920,1080
exec chromium --kiosk --user-data-dir="$PROFILE" --class=mesegep-kiosk \
  --window-position=0,0 --window-size="$GEOM" --start-fullscreen --lang=hu \
  --noerrdialogs --disable-infobars --no-first-run --disable-session-crashed-bubble \
  --disable-features=Translate,TranslateUI,MediaRouter --autoplay-policy=no-user-gesture-required \
  --check-for-update-interval=31536000 --password-store=basic --disable-pinch \
  --overscroll-history-navigation=0 --enable-features=VaapiVideoDecoder \
  http://127.0.0.1/ >"$LOG/kioszk.log" 2>&1
