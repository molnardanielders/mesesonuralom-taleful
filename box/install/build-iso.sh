#!/bin/sh
# Mesegép – kérdés nélküli telepítő pendrive-kép építése a hivatalos Debian 13 netinst ISO-ból.
# Használat (Linuxon):  sh build-iso.sh debian-13.x.y-amd64-netinst.iso mesegep-telepito.iso JELSZO
# Kell hozzá: xorriso, cpio, gzip, openssl.
# A jelszó csak a kész ISO-ba kerül, a tárolóba soha.
set -eu
IN=$1; OUT=$2; PW=$3
HERE=$(cd "$(dirname "$0")" && pwd)
BOX=$(cd "$HERE/.." && pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

echo "1/6 Az eredeti kép kibontása"
xorriso -osirrox on -indev "$IN" -extract / "$WORK/iso" >/dev/null 2>&1
chmod -R u+w "$WORK/iso"

echo "2/6 Válaszfájl (preseed) kitöltése"
HASH=$(openssl passwd -6 "$PW")
PKGS=$(grep -v '^#' "$BOX/system/packages.txt" | tr '\n' ' ')
PKGS="$PKGS firmware-realtek firmware-iwlwifi firmware-misc-nonfree firmware-intel-graphics firmware-intel-sound firmware-sof-signed intel-microcode"
mkdir -p "$WORK/pre"
HASH="$HASH" PKGS="$PKGS" awk '{gsub(/__JELSZO_HASH__/, ENVIRON["HASH"]); gsub(/__CSOMAGOK__/, ENVIRON["PKGS"]); print}' \
  "$HERE/preseed.cfg" > "$WORK/pre/preseed.cfg"
grep -q "__" "$WORK/pre/preseed.cfg" && { echo "HIBA: kitöltetlen helyőrző a preseedben"; exit 1; }

echo "3/6 A válaszfájl beépítése a telepítő indítólemezébe (initrd)"
gunzip "$WORK/iso/install.amd/initrd.gz"
(cd "$WORK/pre" && echo preseed.cfg | cpio -H newc -o -A -F "$WORK/iso/install.amd/initrd" 2>/dev/null)
gzip -9 "$WORK/iso/install.amd/initrd"

echo "4/6 A mesegép programjának hozzáadása"
mkdir -p "$WORK/iso/mesegep"
cp -a "$BOX" "$WORK/iso/mesegep/box"
printf '%s' "$PW" > "$WORK/iso/mesegep/titok"

echo "5/6 Indítómenü (UEFI: üres gépen magától települ, telepített gépen a lemezről indul; régi BIOS-mód: Enterre)"
cat > "$WORK/iso/isolinux/isolinux.cfg" <<'EOF'
path
default vesamenu.c32
prompt 0
# régi BIOS-mód: itt nem látjuk, van-e már mesegép a lemezen, ezért nem indulunk magától (Enter kell)
timeout 0
menu title Mesegep telepito - Meses onuralom
menu background splash.png
menu color title 1;37;40 #fff2b40a #00000000 std
label mesegep
  menu label ^Mesegep telepitese  (A GEP TELJES LEMEZET TORLI!)
  menu default
  kernel /install.amd/vmlinuz
  append vga=788 initrd=/install.amd/initrd.gz priority=critical quiet ---
label hd
  menu label ^Megsem - inditas a beepitett lemezrol
  localboot 0x80
EOF
awk '/^menuentry|^submenu/{exit} {print}' "$WORK/iso/boot/grub/grub.cfg" | grep -v '^insmod play$\|^play ' > "$WORK/grub.head"
# UEFI: ha a gépen már van mesegép, alapból AZT indítja (bent felejtett pendrive-tól nem települ újra)
cat "$WORK/grub.head" - > "$WORK/iso/boot/grub/grub.cfg" <<'EOF'
set default=0
set timeout=10
if search --no-floppy --file --set=mg_root /etc/mesegep/admin.json; then
  menuentry 'A mesegep mar telepitve van - inditas a lemezrol' {
      # a telepitett rendszer sajat menujet toltjuk be (Secure Boot alatt is ez a megbizhato ut)
      if search --no-floppy --file --set=root /etc/mesegep/admin.json; then
          configfile /boot/grub/grub.cfg
      fi
      exit
  }
  menuentry 'Mesegep UJRATELEPITESE  (A GEP TELJES LEMEZET TORLI!)' {
      set background_color=black
      linux    /install.amd/vmlinuz vga=788 priority=critical quiet ---
      initrd   /install.amd/initrd.gz
  }
else
  menuentry 'Mesegep telepitese  (A GEP TELJES LEMEZET TORLI!)' {
      set background_color=black
      linux    /install.amd/vmlinuz vga=788 priority=critical quiet ---
      initrd   /install.amd/initrd.gz
  }
fi
menuentry 'Megsem - kilepes (inditas a beepitett lemezrol)' {
    exit
}
EOF
(cd "$WORK/iso" && find . -type f ! -name md5sum.txt ! -name boot.cat -print0 | xargs -0 md5sum > md5sum.txt)

echo "6/6 Az új kép összeállítása (BIOS és UEFI indítással, pendrive-ra írható)"
rm -f "$OUT"
# csak a módosított fájlokat cseréljük; minden más bitre azonos marad az eredeti Debian-képpel
xorriso -indev "$IN" -outdev "$OUT" -boot_image any replay \
  -map "$WORK/iso/isolinux/isolinux.cfg" /isolinux/isolinux.cfg \
  -map "$WORK/iso/boot/grub/grub.cfg" /boot/grub/grub.cfg \
  -map "$WORK/iso/install.amd/initrd.gz" /install.amd/initrd.gz \
  -map "$WORK/iso/md5sum.txt" /md5sum.txt \
  -map "$WORK/iso/mesegep" /mesegep \
  -commit >/dev/null 2>&1
ls -lh "$OUT"
echo "Kész: $OUT"
