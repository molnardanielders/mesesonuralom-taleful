# Mesegép — a Mesés önuralom otthoni prototípusa

Egy kis PC, ami a tévére kötve „mesecsatornaként” működik: a szülő kiválasztja,
ki néz, és hogy szívre vagy észre van-e szükség; a gép korhoz illő mesét ajánl,
fogyó csillagokkal felkészít a végére, a mese végén pedig **a gyerek zárja le**
egy nagy gombbal. Nincs következő rész, nincs automatikus lejátszás.

## Mi van ebben a mappában

| Mappa | Mi ez |
|---|---|
| `app/` | A tévén futó csatorna-felület (HTML/JS, teljes képernyőn, Chromiumban). |
| `admin/` | Böngészős kezelőoldal (`http://mesegep.local/admin`) és telefonos távirányító (`/tav`). |
| `server/` | Helyi Python-szerver: kiszolgálja a felületet és a meséket, és a mesetárba húzott videókat böngészőben lejátszható formára alakítja (magyar hangsávot választ, ha van). |
| `system/` | A gép rendszerbeállításai: automatikus indulás, hang a HDMI-re, Mac-es képernyő- és fájlmegosztás, frissítés a GitHubról. |
| `install/` | Kérdés nélküli Debian 13 telepítő építése (`build-iso.sh`). |

## Hogyan működik

- **Kép:** a PC a HDMI-n át adja a képet; a tévé csak kijelző. A felület egy webalkalmazás, így később tévé-appba vagy streaming-szolgáltatásba is átültethető.
- **Mesetár:** a Mac Finderéből (`smb://mesegep.local` → *Mesek*) behúzott mappák. A gép magától felismeri az új fájlokat, a mintákat és a kis fájlokat kihagyja.
- **Besorolás:** a kezelőoldalon mesénként korsáv, szív (0–3), ész (0–3), tapadás és ijesztő elem. A besorolást **emberek** végzik.
- **Vezérlés:** billentyűzet / távirányító-egér (nyilak + Enter), telefon (`/tav`), és egy USB-s „nagy gomb” (bármely billentyűzet- vagy játékvezérlő-gomb), ami **csak a mese végén** számít.
- **Frissítés:** a gép 10 percenként megnézi ezt a tárolót; ha a `box/` mappa változott, átveszi — de mese közben soha.

## Adatok

A gyerekek neve és születési hónapja, a mesetár és a lejátszási napló **csak a gépen** tárolódik. A tárolóba nem kerül se mese, se személyes adat, se jelszó.

## Licenc

A kód GPLv3, a dokumentáció és az arculat CC BY-SA 4.0. A Nunito betűtípus SIL Open Font License alatt áll (`app/fonts/OFL.txt`).
