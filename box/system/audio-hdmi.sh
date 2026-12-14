#!/bin/sh
# A hangot a HDMI-kimenetre (a tévére) állítja, ha van ilyen.
# A gép kis belső hangszórója helyett így a tévé szól.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

for i in $(seq 1 30); do pactl info >/dev/null 2>&1 && break; sleep 1; done

CARD=$(pactl list short cards 2>/dev/null | awk '{print $2}' | grep -m1 pci)
if [ -z "$CARD" ]; then echo "Nem találok hangkártyát."; exit 1; fi

# először olyan HDMI-profil, amelyen épp van tévé ("available: yes"), különben az első HDMI-profil
PROFILE=$(pactl list cards | awk -v c="$CARD" '
  /^\tName: / { incard = ($2 == c) }
  incard && match($0, /output:hdmi-stereo(-extra[0-9]+)?/) {
    p = substr($0, RSTART, RLENGTH)
    if ($0 ~ /available: yes/ && !yes) yes = p
    if (!first) first = p
  }
  END { print (yes ? yes : first) }')

if [ -z "$PROFILE" ]; then echo "Nincs HDMI-hangprofil ($CARD)."; exit 1; fi
pactl set-card-profile "$CARD" "$PROFILE" && echo "Hangprofil: $PROFILE"

sleep 1
SINK=$(pactl list short sinks | awk '/hdmi/{print $2; exit}')
if [ -n "$SINK" ]; then
  pactl set-default-sink "$SINK"
  pactl set-sink-mute "$SINK" 0
  echo "Hangkimenet: $SINK"
fi
