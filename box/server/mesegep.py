#!/usr/bin/env python3
# Mesés önuralom – mesegép helyi szerver
# Kiszolgálja a tévén futó csatorna-felületet, a meséket (Range-támogatással),
# a böngészős kezelőoldalt és a telefonos távirányítót, és a háttérben
# böngészőben lejátszható formára alakítja a mesetárba húzott videókat.
# Csak a Python szabványos könyvtárát használja.
# Licenc: GPLv3

import base64
import collections
import hashlib
import hmac
import http.server
import json
import mimetypes
import os
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
import unicodedata
import urllib.parse
from pathlib import Path

APP_DIR = Path(os.environ.get("MESEGEP_HOME", "/opt/mesegep"))
STATE_DIR = Path(os.environ.get("MESEGEP_STATE", "/var/lib/mesegep"))
LIB_DIR = Path(os.environ.get("MESEGEP_LIB", "/srv/mesek"))
AUTH_FILE = Path(os.environ.get("MESEGEP_AUTH", "/etc/mesegep/admin.json"))
PORT = int(os.environ.get("MESEGEP_PORT", "80"))
DEV = os.environ.get("MESEGEP_DEV") == "1"
KIOSK_USER_HOME = Path(os.environ.get("MESEGEP_KIOSK_HOME", "/home/mese"))
CACHE_DIR = STATE_DIR / "cache"
NAS_MNT = Path(os.environ.get("MESEGEP_NAS_MNT", "/mnt/mesegep-nas"))   # a NAS Mesegep mappája (csak olvasás)
NAS_CONF = Path(os.environ.get("MESEGEP_NAS_CONF", "/etc/mesegep/nas.json"))
NAS_PREFIX = "NAS/"
RAW_NAME, DONE_NAME = "Nyers", "Kész"   # Mesek/Nyers: nyersanyag (nem játszható) · Mesek/Kész: a mesetár

VIDEO_EXT = {".mp4", ".m4v", ".mkv", ".webm", ".avi", ".mov", ".mpg", ".mpeg",
             ".ts", ".m2ts", ".wmv", ".flv", ".vob"}
MIN_SIZE = int(os.environ.get("MESEGEP_MIN_MB", "15")) * 1024 * 1024   # ennél kisebb videó minta/előzetes
BANDS = {"18h-2": 5, "2-3": 10, "3-4": 15, "4-5": 20}   # korsáv → ajánlott max. perc

LOG = collections.deque(maxlen=400)
LOCK = threading.RLock()


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg)
    LOG.append(line)
    print(line, flush=True)


# ---------------------------------------------------------------- tárolás

class JsonStore:
    def __init__(self, path, default):
        self.path = Path(path)
        self.data = default
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception as e:  # sérült fájl: félretesszük, újrakezdjük
                log(f"Sérült adatfájl ({self.path.name}): {e}; félretéve")
                self.path.rename(self.path.with_suffix(".hibas.json"))

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)


def backup_children(keep=30):
    """Minden mentés előtt biztonsági másolat a gyerekekről (az utolsó 30 marad meg)."""
    src = STATE_DIR / "children.json"
    if not src.exists():
        return
    bdir = STATE_DIR / "mentesek"
    bdir.mkdir(exist_ok=True)
    dst = bdir / time.strftime("gyerekek-%Y%m%d-%H%M%S.json")
    try:
        dst.write_bytes(src.read_bytes())
        for old in sorted(bdir.glob("gyerekek-*.json"))[:-keep]:
            old.unlink()
    except OSError as e:
        log(f"Biztonsági másolat nem sikerült: {e}")


STATE_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR.mkdir(parents=True, exist_ok=True)
CATALOG = JsonStore(STATE_DIR / "catalog.json", {"stories": {}})
CHILDREN = JsonStore(STATE_DIR / "children.json", {"children": []})
HISTORY = JsonStore(STATE_DIR / "history.json", {"plays": []})

KIOSK = {"screen": "?", "options": [], "seen": 0, "info": {}}
CLIENTS = []          # SSE-ügyfelek sorai
WORK = {"current": None, "percent": 0}


def broadcast(event):
    payload = json.dumps(event, ensure_ascii=False)
    for q in list(CLIENTS):
        try:
            q.put_nowait(payload)
        except Exception:
            pass


# ---------------------------------------------------------------- mesetár

TAG_RE = re.compile(
    r"\b(2160p|1080p|720p|576p|480p|x26[45]|h\.?26[45]|hevc|avc|web[- .]?dl|webrip|"
    r"bluray|bdrip|brrip|dvdrip|hdtv|hdrip|aac[0-9.]*|ac3|eac3|dd[p]?[0-9.]+|dts|"
    r"hun|eng|multi|dual|subs?|remux|proper|repack|10bit|8bit|"
    r"\d{3,4}x\d{3,4})\b", re.I)
EP_RE = re.compile(r"\b[sS](\d{1,2})[ ._-]?[eE](\d{1,3})\b|\b(\d{1,2})x(\d{2,3})\b")


def story_id(rel):
    return hashlib.sha1(rel.encode("utf-8")).hexdigest()[:12]


def clean_title(stem):
    t = re.sub(r"\[[^\]]*\]", " ", stem)
    t = TAG_RE.sub(" ", t)
    t = re.sub(r"[._]+", " ", t)
    t = re.sub(r"\s*-\s*$", "", t)
    t = re.sub(r"\(\s*\)", " ", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" -")
    return t or stem


def story_title(stem, series):
    """A mesetárban a cím a sorozatnév és a sorszám nélkül látszik („Sorozat S01E03 - Cím" → „Cím")."""
    t = clean_title(stem)
    m = re.match(r"^(.*?)\s+[sS]\d{1,2}[eE]\d{1,3}\s*(?:-\s*)?(.*)$", t)
    if m and m.group(2):
        return m.group(2).strip()
    if series and nfc(t).casefold().startswith(nfc(series).casefold() + " - "):
        return t[len(series) + 3:].strip() or t
    return t


def is_candidate(p):
    n = p.name
    if n.startswith(".") or n.startswith("._"):
        return False
    if p.suffix.lower() not in VIDEO_EXT:
        return False
    if "sample" in n.lower():
        return False
    try:
        return p.stat().st_size >= MIN_SIZE
    except OSError:
        return False


def nfc(name):
    """A Mac a fájlneveket máshogy kódolja (NFD); összehasonlítás előtt egységesítünk."""
    return unicodedata.normalize("NFC", name)


def series_of(rel):
    """A sorozat neve az a mappa, amelyikben a fájl közvetlenül van (a Kész csoportmappa nem sorozat)."""
    parts = [nfc(x) for x in Path(rel).parts[:-1]]
    if parts and parts[0] == DONE_NAME:
        parts = parts[1:]
    return parts[-1] if parts else ""


def ensure_folders():
    if not LIB_DIR.exists():
        return
    for name in (RAW_NAME, DONE_NAME):
        if not any(nfc(d.name) == name for d in LIB_DIR.iterdir() if d.is_dir()):
            (LIB_DIR / name).mkdir()


RAW = JsonStore(STATE_DIR / "nyers.json", {"files": {}})


def raw_dir():
    for d in LIB_DIR.iterdir():
        if d.is_dir() and nfc(d.name) == RAW_NAME:
            return d
    return None


def lang_of(st):
    t = st.get("tags", {}) or {}
    return (t.get("language") or t.get("LANGUAGE") or "").lower(), (t.get("title") or t.get("TITLE") or "")


def inspect_raw(path):
    """Csak a fájl fejlécét olvassa (gyors): hossz, sávok, feliratok, fejezetek."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
         "-show_chapters", str(path)], capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip()[:300] or "ffprobe hiba")
    info = json.loads(out.stdout or "{}")
    streams = info.get("streams", [])
    v = next((x for x in streams if x.get("codec_type") == "video"
              and not (x.get("disposition") or {}).get("attached_pic")), None)
    audio, subs = [], []
    for x in streams:
        lang, title = lang_of(x)
        if x.get("codec_type") == "audio":
            audio.append({"lang": lang, "title": title, "codec": x.get("codec_name", ""), "ch": x.get("channels", 0)})
        elif x.get("codec_type") == "subtitle":
            subs.append({"lang": lang, "title": title, "codec": x.get("codec_name", "")})
    chapters = [{"start": round(float(c.get("start_time", 0)), 2), "end": round(float(c.get("end_time", 0)), 2),
                 "title": (c.get("tags") or {}).get("title", "")} for c in info.get("chapters", [])]
    fmt = info.get("format", {})
    return {
        "duration": round(float(fmt.get("duration") or 0), 1),
        "container": fmt.get("format_name", ""),
        "video": {"codec": v.get("codec_name", ""), "w": v.get("width", 0), "h": v.get("height", 0)} if v else None,
        "audio": audio, "subs": subs, "chapters": chapters,
    }


SIDE_EXT = (".nfo", ".vsmeta", ".srt", ".ass", ".sub", ".idx", ".jpg", ".png")


def sidecars(p):
    """A videó melletti, azonos nevű kísérőfájlok (pl. Mese.nfo, Mese.mkv.vsmeta, Mese.hu.srt)."""
    out = []
    try:
        for x in p.parent.iterdir():
            if x == p or not x.is_file() or x.suffix.lower() not in SIDE_EXT:
                continue
            if x.name.startswith(p.name) or x.stem == p.stem or x.name.startswith(p.stem + "."):
                out.append(x)
    except OSError:
        pass
    return sorted(out)


def read_nfo(p):
    """Kodi-féle .nfo (XML): cím, évad, rész, leírás. A szöveges „release" nfo-kból nem olvasunk."""
    import xml.etree.ElementTree as ET
    for x in sidecars(p):
        if x.suffix.lower() != ".nfo" or x.stat().st_size > 200_000:
            continue
        try:
            root = ET.fromstring(x.read_bytes())
        except Exception:
            continue
        g = lambda k: (root.findtext(k) or "").strip()
        res = {"title": g("title"), "season": g("season"), "episode": g("episode"),
               "plot": g("plot")[:600], "show": g("showtitle")}
        if any(res.values()):
            return res
    return None


def raw_group(rel):
    """A nyersanyag csoportja = a forrás első szintű mappája (általában a sorozat)."""
    parts = Path(rel).parts
    if rel.startswith(NAS_PREFIX):
        parts = parts[1:]
    return nfc(parts[0]) if len(parts) > 1 else "(egyéb)"


SAFE_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
LONG_LIMIT = 26 * 60   # ennél hosszabb nyersanyag darabolásra vár (a Mickey-részek ~24 percesek)


def safe_name(t, limit=140):
    t = SAFE_RE.sub(" ", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" .-")
    return t[:limit].rstrip(" .-") or "mese"


def episode_name(series, rel, info):
    """Egységes fájlnév: „Sorozat S01E03 - Cím" (vagy „Sorozat - Cím", ha nincs sorszám)."""
    stem = Path(rel).stem
    nfo = (info or {}).get("nfo") or {}
    m = EP_RE.search(stem)
    se = None
    if nfo.get("season", "").isdigit() and nfo.get("episode", "").isdigit():
        se = (int(nfo["season"]), int(nfo["episode"]))
    elif m:
        se = (int(m.group(1) or m.group(3)), int(m.group(2) or m.group(4)))
    title = nfo.get("title") or ""
    if not title:
        t = EP_RE.sub(" ", stem)
        t = clean_title(t)
        for name in {series, raw_group(rel)}:            # a sorozat nevét nem ismételjük a címben
            t = re.sub(re.escape(name), " ", t, flags=re.I)
        title = re.sub(r"\s{2,}", " ", t).strip(" -._")
    name = f"{series} S{se[0]:02d}E{se[1]:02d}" if se else series
    if title and title.casefold() != series.casefold():
        name += f" - {title}"
    return safe_name(name)


def make_playable(src, dst, duration=0, start=None, end=None):
    """Böngészőbarát mp4 (h264 + aac, a magyar hangsáv elöl). Ha lehet, átkódolás nélkül."""
    info = probe(src)
    streams = info.get("streams", [])
    video = next((x for x in streams if x.get("codec_type") == "video"
                  and not x.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise RuntimeError("nincs benne videósáv")
    audio, _ = pick_audio(streams)
    v_ok = video.get("codec_name") == "h264" and video.get("pix_fmt") in ("yuv420p", "yuvj420p")
    a_ok = audio is None or audio.get("codec_name") == "aac"
    tmp = dst.with_name(dst.stem + ".tmp.mp4")
    cmd = ["nice", "-n", "15", "ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(src)]
    if end is not None:
        cmd += ["-t", f"{end - (start or 0):.3f}"]
    cmd += ["-map", f"0:{video['index']}"]
    if audio is not None:
        cmd += ["-map", f"0:{audio['index']}"]
    cmd += ["-c:v", "copy"] if v_ok else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                                          "-vf", "scale='min(1920,iw)':-2,format=yuv420p"]
    if audio is not None:
        cmd += ["-c:a", "copy"] if a_ok else ["-c:a", "aac", "-b:a", "160k", "-ac", "2"]
        lang = ((audio.get("tags") or {}).get("language") or "").lower()
        if lang:
            cmd += ["-metadata:s:a:0", f"language={lang}"]
    cmd += ["-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart", str(tmp)]
    total = (end - (start or 0)) if end is not None else (duration or float(info.get("format", {}).get("duration") or 0))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for line in proc.stdout:
        if line.startswith("out_time_us=") and total > 0:
            try:
                WORK["percent"] = min(99, int(int(line.split("=")[1]) / 1e6 / total * 100))
            except ValueError:
                pass
    proc.wait()
    if proc.returncode != 0 or not tmp.exists():
        err = proc.stderr.read().strip()[:300] if proc.stderr else ""
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg hiba: {err}")
    os.replace(tmp, dst)
    return "átcsomagolás" if v_ok and a_ok else "átkódolás"


def done_dir():
    for d in LIB_DIR.iterdir():
        if d.is_dir() and nfc(d.name) == DONE_NAME:
            return d
    d = LIB_DIR / DONE_NAME
    d.mkdir(exist_ok=True)
    return d


def import_one(rel):
    """Egy nyersanyag átvétele a Kész/<sorozat> mappába (darabolás nélkül)."""
    with LOCK:
        rec = dict(RAW.data["files"][rel])
    job = rec["import"]
    src = raw_abs(rel)
    if not src or not src.exists():
        raise RuntimeError("a forrásfájl nem érhető el (NAS?)")
    folder = done_dir() / safe_name(job["series"], 80)
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / (job["name"] + ".mp4")
    if dst.exists():
        return str(dst.relative_to(LIB_DIR)), "már megvolt"
    mode = make_playable(src, dst, (rec.get("info") or {}).get("duration") or 0)
    for x in sidecars(src):                 # .nfo, .vsmeta, felirat: megtartjuk, az új név mellé
        if x.name.startswith(src.name):     # pl. Mese.mkv.vsmeta → Új név.mp4.vsmeta
            target = job["name"] + ".mp4" + x.name[len(src.name):]
        else:                               # pl. Mese.nfo, Mese.hu.srt → Új név.nfo, Új név.hu.srt
            target = job["name"] + x.name[len(src.stem):]
        try:
            shutil.copy2(x, folder / target)
        except OSError:
            pass
    return str(dst.relative_to(LIB_DIR)), mode


def import_next():
    """A sorban álló átvételek közül egyet elvégez. Igaz, ha dolgozott."""
    with LOCK:
        todo = [r["path"] for r in RAW.data["files"].values() if (r.get("import") or {}).get("state") == "sorban"]
        if not todo:
            return False
        rel = sorted(todo)[0]
        RAW.data["files"][rel]["import"]["state"] = "folyamatban"
        RAW.save()
    WORK.update(current="Átvétel: " + rel, percent=0)
    try:
        target, mode = import_one(rel)
        upd = {"state": "kesz", "target": target, "error": ""}
        log(f"Átvéve ({mode}): {rel} → {target}")
    except Exception as e:
        upd = {"state": "hiba", "error": str(e)[:300]}
        log(f"Átvétel nem sikerült: {rel}: {e}")
    with LOCK:
        if rel in RAW.data["files"]:
            RAW.data["files"][rel]["import"].update(upd)
            RAW.save()
    WORK.update(current=None, percent=0)
    scan_library()
    return True


RAW_BUSY = threading.Lock()


def scan_raw():
    """A Nyers mappa fájljainak felvétele és megvizsgálása (nem alakítja át őket)."""
    if not RAW_BUSY.acquire(blocking=False):   # már fut egy vizsgálat
        return
    try:
        _scan_raw()
    finally:
        RAW_BUSY.release()


def raw_sources():
    """A nyersanyag forrásai: a gépen lévő Nyers mappa és (ha csatolva van) a NAS Mesegep mappája."""
    src = []
    d = raw_dir() if LIB_DIR.exists() else None
    if d:
        src.append(("", d))
    if os.path.ismount(NAS_MNT):
        src.append((NAS_PREFIX, NAS_MNT))
    return src


def raw_abs(rel):
    """Egy nyersanyag-bejegyzés teljes útvonala (a darabolás is ezt használja)."""
    if rel.startswith(NAS_PREFIX):
        return NAS_MNT / rel[len(NAS_PREFIX):]
    d = raw_dir()
    return d / rel if d else None


def _scan_raw():
    found = {}
    for prefix, d in raw_sources():
        for root, dirs, files in os.walk(d):
            dirs[:] = [x for x in dirs if not x.startswith(".") and not x.startswith("@")   # Synology: @eaDir
                       and nfc(x).casefold() not in ("sample", "samples", "minta")]
            for f in files:
                p = Path(root) / f
                if is_candidate(p):
                    found[prefix + str(p.relative_to(d))] = p
    changed = False
    with LOCK:
        files = RAW.data["files"]
        nas_up = os.path.ismount(NAS_MNT)
        for rel in list(files):
            if rel not in found and (nas_up or not rel.startswith(NAS_PREFIX)):
                del files[rel]; changed = True
        todo = []
        for rel, p in found.items():
            st = p.stat()
            rec = files.get(rel)
            if rec and rec.get("size") == st.st_size and rec.get("mtime") == st.st_mtime:
                continue
            files[rel] = {"path": rel, "size": st.st_size, "mtime": st.st_mtime, "status": "vizsgalat",
                          "error": "", "info": None, "added": time.time(),
                          "import": (rec or {}).get("import")}
            todo.append(rel); changed = True
        if changed:
            RAW.save()
    for rel in todo:
        try:
            info = inspect_raw(found[rel])
            info["side"] = [x.name for x in sidecars(found[rel])]
            info["nfo"] = read_nfo(found[rel])
            upd = {"status": "kesz", "info": info}
        except Exception as e:
            upd = {"status": "hiba", "error": str(e)[:300]}
        with LOCK:
            if rel in RAW.data["files"]:
                RAW.data["files"][rel].update(upd)
                RAW.save()
        log(f"Nyersanyag megvizsgálva: {rel}")


NAS_REQ = STATE_DIR / "nas-keres.json"
NAS_STATUS = STATE_DIR / "nas-allapot.json"
NAS_LAST_TRY = [0.0]


def nas_info():
    conf = {}
    try:
        conf = json.loads(NAS_CONF.read_text(encoding="utf-8"))
    except Exception:
        pass
    st = {}
    try:
        st = json.loads(NAS_STATUS.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {"configured": bool(conf), "host": conf.get("host", ""), "path": conf.get("path", ""),
            "user": conf.get("user", ""), "mounted": os.path.ismount(NAS_MNT),
            "state": st.get("state", ""), "message": st.get("message", ""), "time": st.get("time", 0),
            "pending": NAS_REQ.exists()}


def nas_trigger():
    NAS_LAST_TRY[0] = time.time()
    return run(["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", "mesegep-nas.service"])


def nas_keepalive():
    """Ha be van állítva a NAS, de nincs csatolva (indulás, Wi-Fi-kiesés, alvó NAS), pár percenként újrapróbálja."""
    if NAS_CONF.exists() and not os.path.ismount(NAS_MNT) and time.time() - NAS_LAST_TRY[0] > 180:
        nas_trigger()


def scan_library():
    """Új fájlok felvétele, eltűntek törlése. Visszaadja a változások számát."""
    if not LIB_DIR.exists():
        return 0
    found = {}
    for root, dirs, files in os.walk(LIB_DIR):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        if Path(root) == LIB_DIR:   # a Nyers mappa nem része a mesetárnak
            dirs[:] = [d for d in dirs if nfc(d) != RAW_NAME]
        for f in files:
            p = Path(root) / f
            if is_candidate(p):
                rel = str(p.relative_to(LIB_DIR))
                found[story_id(rel)] = (rel, p)
    changes = 0
    with LOCK:
        stories = CATALOG.data["stories"]
        for sid in list(stories):
            if sid not in found:
                cache = CACHE_DIR / f"{sid}.mp4"
                if cache.exists():
                    cache.unlink()
                log(f"Eltávolítva a tárból: {stories[sid]['path']}")
                del stories[sid]
                changes += 1
        for sid, (rel, p) in found.items():
            st = p.stat()
            rec = stories.get(sid)
            if rec and rec.get("size") == st.st_size and rec.get("mtime") == st.st_mtime:
                continue
            series = series_of(rel)
            m = EP_RE.search(p.stem)
            ep = ""
            if m:
                s, e = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
                ep = f"S{int(s):02d}E{int(e):02d}"
            base = rec or {
                "bands": [], "heart": None, "mind": None, "sticky": "", "scary": "",
                "enabled": True, "added": time.time(),
                "title": story_title(p.stem, series),
            }
            base.update({"id": sid, "path": rel, "series": series, "episode": ep,
                         "size": st.st_size, "mtime": st.st_mtime,
                         "status": "uj", "error": "", "play": "", "duration": 0})
            stories[sid] = base
            changes += 1
            log(f"Új mese a tárban: {rel}")
        if changes:
            CATALOG.save()
    return changes


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip()[:300] or "ffprobe hiba")
    return json.loads(out.stdout)


def pick_audio(streams):
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    if not audios:
        return None, audios
    for s in audios:
        lang = (s.get("tags", {}).get("language") or "").lower()
        if lang in ("hun", "hu", "hungarian", "magyar"):
            return s, audios
    return audios[0], audios


def process_story(sid):
    with LOCK:
        rec = dict(CATALOG.data["stories"][sid])
    src = LIB_DIR / rec["path"]
    info = probe(src)
    streams = info.get("streams", [])
    fmt = info.get("format", {})
    duration = float(fmt.get("duration") or 0)
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise RuntimeError("nincs benne videósáv")
    audio, audios = pick_audio(streams)
    v_ok = video.get("codec_name") == "h264" and video.get("pix_fmt") in ("yuv420p", "yuvj420p")
    a_ok = audio is None or audio.get("codec_name") == "aac"
    is_mp4 = src.suffix.lower() in (".mp4", ".m4v") and "mp4" in fmt.get("format_name", "")
    first_audio = audio is None or (audios and audios[0] is audio)

    if is_mp4 and v_ok and a_ok and first_audio:
        play = "orig"
    else:
        play = "cache"
        out = CACHE_DIR / f"{sid}.mp4"
        tmp = CACHE_DIR / f"{sid}.tmp.mp4"
        cmd = ["nice", "-n", "15", "ffmpeg", "-nostdin", "-y", "-loglevel", "error",
               "-progress", "pipe:1", "-i", str(src), "-map", f"0:{video['index']}"]
        if audio is not None:
            cmd += ["-map", f"0:{audio['index']}"]
        if v_ok:
            cmd += ["-c:v", "copy"]
        else:
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                    "-vf", "scale='min(1920,iw)':-2,format=yuv420p"]
        if audio is not None:
            cmd += (["-c:a", "copy"] if a_ok else ["-c:a", "aac", "-b:a", "160k", "-ac", "2"])
        cmd += ["-sn", "-dn", "-map_metadata", "-1", "-movflags", "+faststart", str(tmp)]
        mode = "átcsomagolás" if v_ok else "átkódolás"
        log(f"Feldolgozás ({mode}): {rec['path']}")
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for line in proc.stdout:
            if line.startswith("out_time_us=") and duration > 0:
                try:
                    WORK["percent"] = min(99, int(int(line.split("=")[1]) / 1e6 / duration * 100))
                except ValueError:
                    pass
        proc.wait()
        if proc.returncode != 0 or not tmp.exists():
            err = proc.stderr.read().strip()[:300] if proc.stderr else ""
            if tmp.exists():
                tmp.unlink()
            raise RuntimeError(f"ffmpeg hiba: {err}")
        os.replace(tmp, out)

    with LOCK:
        cur = CATALOG.data["stories"].get(sid)
        if cur:
            cur.update({"status": "kesz", "play": play, "duration": round(duration, 1), "error": ""})
            CATALOG.save()
    log(f"Lejátszásra kész ({'eredeti' if play == 'orig' else 'átalakított'}): {rec['path']}")


def kiosk_busy():
    return KIOSK.get("screen") in ("prep", "play", "close", "bye") and time.time() - KIOSK.get("seen", 0) < 30


def worker():
    last_scan = 0
    while True:
        try:
            if time.time() - last_scan > 30:
                ensure_folders()
                nas_keepalive()
                scan_library()
                scan_raw()
                last_scan = time.time()
            with LOCK:
                todo = [s["id"] for s in CATALOG.data["stories"].values() if s.get("status") == "uj"]
            if not todo:
                if not import_next():
                    time.sleep(5)
                continue
            sid = todo[0]
            with LOCK:
                CATALOG.data["stories"][sid]["status"] = "feldolgozas"
                path = CATALOG.data["stories"][sid]["path"]
            WORK.update(current=path, percent=0)
            try:
                process_story(sid)
            except Exception as e:
                log(f"Nem sikerült feldolgozni: {path}: {e}")
                with LOCK:
                    if sid in CATALOG.data["stories"]:
                        CATALOG.data["stories"][sid].update(status="hiba", error=str(e)[:300])
                        CATALOG.save()
            WORK.update(current=None, percent=0)
        except Exception as e:
            log(f"Feldolgozó hiba: {e}")
            time.sleep(10)


def media_path(rec):
    if rec.get("play") == "cache":
        return CACHE_DIR / f"{rec['id']}.mp4"
    return LIB_DIR / rec["path"]


# ---------------------------------------------------------------- jogosultság

def load_auth():
    try:
        return json.loads(AUTH_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def check_password(header):
    auth = load_auth()
    if not auth or not header or not header.startswith("Basic "):
        return False
    try:
        user, _, pw = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except Exception:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(auth["salt"]), auth["iter"]).hex()
    return hmac.compare_digest(user, auth["user"]) and hmac.compare_digest(calc, auth["hash"])


# ---------------------------------------------------------------- rendszerparancsok

def run(cmd, timeout=20, env_extra=None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, (r.stdout + r.stderr).strip()
    except FileNotFoundError:
        return 127, f"nincs ilyen parancs: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "időtúllépés"


def user_env():
    uid = os.getuid()
    return {"DISPLAY": ":0", "XAUTHORITY": str(KIOSK_USER_HOME / ".Xauthority"),
            "XDG_RUNTIME_DIR": f"/run/user/{uid}"}


def ip_addresses():
    code, out = run(["ip", "-4", "-o", "addr", "show", "scope", "global"])
    res = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) > 3:
            res.append({"dev": parts[1], "ip": parts[3].split("/")[0]})
    return res


def status():
    du = shutil.disk_usage(LIB_DIR if LIB_DIR.exists() else "/")
    with LOCK:
        stories = list(CATALOG.data["stories"].values())
    counts = collections.Counter(s.get("status") for s in stories)
    try:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
    except Exception:
        uptime = 0
    _, net = run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"])
    _, sink = run(["pactl", "get-default-sink"], env_extra=user_env())
    _, vol = run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], env_extra=user_env())
    m = re.search(r"(\d+)%", vol)
    version = (APP_DIR / "VERSION").read_text().strip() if (APP_DIR / "VERSION").exists() else "?"
    tree = (STATE_DIR / "box.tree").read_text().strip()[:8] if (STATE_DIR / "box.tree").exists() else "telepítő"
    return {
        "host": socket.gethostname(), "ips": ip_addresses(), "uptime": int(uptime),
        "version": version, "build": tree,
        "disk": {"total": du.total, "free": du.free},
        "network": [dict(zip(["dev", "type", "state", "conn"], l.split(":"))) for l in net.splitlines() if l],
        "audio": {"sink": sink if "hiba" not in sink else "", "volume": int(m.group(1)) if m else None},
        "kiosk": {"screen": KIOSK.get("screen"), "seen_ago": int(time.time() - KIOSK["seen"]) if KIOSK["seen"] else None,
                  "info": KIOSK.get("info", {})},
        "library": {"total": len(stories), "ready": counts.get("kesz", 0), "new": counts.get("uj", 0),
                    "working": counts.get("feldolgozas", 0), "error": counts.get("hiba", 0),
                    "current": WORK["current"], "percent": WORK["percent"]},
    }


# ---------------------------------------------------------------- HTTP

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "Mesegep/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # -- segédek
    def local(self):
        addr = self.client_address[0]
        if addr.startswith("::ffff:"):          # IPv4-cím kettős (IPv6) foglalaton
            addr = addr[7:]
        return addr in ("127.0.0.1", "::1")

    def authorized(self):
        return DEV or self.local() or check_password(self.headers.get("Authorization"))

    def deny(self):
        body = "Jelszó szükséges.".encode()
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Mesegep", charset="UTF-8"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def send_file(self, path, head=False, cache=False):
        if not path.exists() or not path.is_file():
            return self.send_json({"hiba": "nincs ilyen fájl"}, 404)
        size = path.stat().st_size
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        code = 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                code = 206
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "max-age=3600" if cache else "no-cache")
        self.end_headers()
        if head:
            return
        with open(path, "rb") as f:
            f.seek(start)
            left = length
            while left > 0:
                chunk = f.read(min(1024 * 1024, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(chunk)

    def static(self, base, rel, head=False):
        base = (APP_DIR / base).resolve()
        target = (base / rel).resolve()
        if not str(target).startswith(str(base)):
            return self.send_json({"hiba": "tiltott"}, 403)
        if target.is_dir():
            target = target / "index.html"
        return self.send_file(target, head=head)

    # -- útvonalak
    def do_HEAD(self):
        self.handle_get(head=True)

    def do_GET(self):
        self.handle_get()

    def handle_get(self, head=False):
        url = urllib.parse.urlparse(self.path)
        p = url.path
        if p == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not self.authorized():
            return self.deny()
        if p == "/" or p == "/index.html":
            return self.static("app", "index.html", head)
        if p.startswith("/app/"):
            return self.static("app", p[5:], head)
        if p in ("/admin", "/admin/"):
            return self.static("admin", "index.html", head)
        if p in ("/tav", "/tav/"):
            return self.static("admin", "remote.html", head)
        if p.startswith("/admin/"):
            return self.static("admin", p[7:], head)
        if p.startswith("/media/"):
            sid = p[7:].split("?")[0]
            with LOCK:
                rec = CATALOG.data["stories"].get(sid)
            if not rec or rec.get("status") != "kesz":
                return self.send_json({"hiba": "nincs ilyen mese"}, 404)
            return self.send_file(media_path(rec), head=head)
        if p == "/api/catalog":
            return self.send_json(self.catalog_payload())
        if p == "/api/state":
            return self.send_json({"screen": KIOSK.get("screen"), "options": KIOSK.get("options", []),
                                   "info": KIOSK.get("info", {}),
                                   "seen_ago": int(time.time() - KIOSK["seen"]) if KIOSK["seen"] else None})
        if p == "/api/events":
            return self.sse()
        if p == "/api/internal/busy" and self.local():
            return self.send_json({"busy": kiosk_busy()})
        if p == "/api/admin/status":
            return self.send_json(status())
        if p == "/api/admin/screenshot.jpg":
            return self.screenshot()
        if p == "/api/admin/children":
            return self.send_json(CHILDREN.data)
        if p == "/api/admin/stories":
            with LOCK:
                stories = sorted(CATALOG.data["stories"].values(),
                                 key=lambda s: (s.get("series", ""), s.get("episode", ""), s.get("title", "")))
            return self.send_json({"stories": stories, "bands": BANDS})
        if p == "/api/admin/nas":
            return self.send_json(nas_info())
        if p == "/api/admin/raw":
            with LOCK:
                files = sorted(RAW.data["files"].values(), key=lambda r: r["path"].lower())
            return self.send_json({"files": files, "raw": RAW_NAME, "done": DONE_NAME})
        if p == "/api/admin/log":
            return self.send_json({"lines": list(LOG)[-200:]})
        if p == "/api/admin/wifi":
            _, out = run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                          "--rescan", "yes"], timeout=30)
            nets, seen = [], set()
            for line in out.splitlines():
                parts = re.split(r"(?<!\\):", line)
                if len(parts) >= 4 and parts[1] and parts[1] not in seen:
                    seen.add(parts[1])
                    nets.append({"active": parts[0] == "*", "ssid": parts[1].replace("\\:", ":"),
                                 "signal": int(parts[2] or 0), "security": parts[3]})
            return self.send_json({"networks": nets, "raw": out if not nets else ""})
        return self.send_json({"hiba": "ismeretlen cím"}, 404)

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        p = url.path
        if not self.authorized():
            return self.deny()
        data = self.read_json()
        if p == "/api/state":
            KIOSK.update(screen=data.get("screen", "?"), options=data.get("options", []),
                         info=data.get("info", {}), seen=time.time())
            return self.send_json({"ok": True})
        if p == "/api/played":
            with LOCK:
                HISTORY.data["plays"].append({"id": data.get("id"), "child": data.get("child"),
                                              "ts": time.time()})
                HISTORY.data["plays"] = HISTORY.data["plays"][-500:]
                HISTORY.save()
            return self.send_json({"ok": True})
        if p == "/api/log":
            log("Kioszk: " + str(data.get("msg", ""))[:300])
            return self.send_json({"ok": True})
        if p == "/api/command":
            broadcast({"type": "command", "action": data.get("action"), "value": data.get("value")})
            return self.send_json({"ok": True})
        if p == "/api/internal/reload" and self.local():
            broadcast({"type": "reload"})
            return self.send_json({"ok": True})
        if p == "/api/admin/children":
            kids = []
            for k in data.get("children", []):
                name = str(k.get("name", "")).strip()[:40]
                birth = str(k.get("birth", "")).strip()
                if name and re.fullmatch(r"\d{4}-\d{2}", birth):
                    kids.append({"id": k.get("id") or hashlib.sha1(f"{name}{time.time()}".encode()).hexdigest()[:8],
                                 "name": name, "birth": birth,
                                 "color": str(k.get("color", "#c62d3f"))[:9]})
            with LOCK:
                before = len(CHILDREN.data.get("children", []))
                backup_children()
                CHILDREN.data = {"children": kids}
                CHILDREN.save()
            log(f"Gyerekek mentve: {len(kids)} gyerek (előtte {before}).")
            broadcast({"type": "catalog"})
            return self.send_json(CHILDREN.data)
        if p.startswith("/api/admin/stories/"):
            sid = p.rsplit("/", 1)[1]
            with LOCK:
                rec = CATALOG.data["stories"].get(sid)
                if not rec:
                    return self.send_json({"hiba": "nincs ilyen mese"}, 404)
                for key in ("title", "sticky", "scary"):
                    if key in data:
                        rec[key] = str(data[key])[:120]
                for key in ("heart", "mind"):
                    if key in data:
                        v = data[key]
                        rec[key] = None if v in (None, "", "-") else max(0, min(3, int(v)))
                if "bands" in data:
                    rec["bands"] = [b for b in data["bands"] if b in BANDS]
                if "enabled" in data:
                    rec["enabled"] = bool(data["enabled"])
                if "long_ok" in data:
                    rec["long_ok"] = bool(data["long_ok"])
                if data.get("retry") and rec.get("status") == "hiba":
                    rec["status"] = "uj"
                CATALOG.save()
            broadcast({"type": "catalog"})
            return self.send_json(rec)
        if p == "/api/admin/rescan":
            ensure_folders()
            n = scan_library()
            threading.Thread(target=scan_raw, daemon=True).start()
            return self.send_json({"changes": n})
        if p == "/api/admin/restart-kiosk":
            code, out = run(["pkill", "-f", "mesegep-kiosk"])
            log("Kioszk újraindítása kérésre")
            return self.send_json({"ok": True})
        if p == "/api/admin/update":
            code, out = run(["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", "mesegep-update.service"])
            log(f"Frissítés kérésre: {out or 'elindítva'}")
            return self.send_json({"ok": code == 0, "out": out})
        if p == "/api/admin/reboot":
            log("Újraindítás kérésre")
            code, out = run(["sudo", "-n", "/usr/bin/systemctl", "reboot"])
            return self.send_json({"ok": code == 0, "out": out})
        if p == "/api/admin/raw/import":
            # {"group": "...", "series": "Megjelenő sorozatnév"} → a csoport darabolást nem igénylő fájljai sorba
            group, series = str(data.get("group", "")), safe_name(str(data.get("series", "")).strip(), 80)
            cancel = bool(data.get("cancel"))
            n = 0
            with LOCK:
                for r in RAW.data["files"].values():
                    if raw_group(r["path"]) != group or r.get("status") != "kesz":
                        continue
                    st = (r.get("import") or {}).get("state")
                    if cancel:
                        if st == "sorban":
                            r["import"] = None; n += 1
                        continue
                    if st in ("sorban", "folyamatban", "kesz") or (r["info"] or {}).get("duration", 0) > LONG_LIMIT:
                        continue
                    r["import"] = {"state": "sorban", "series": series,
                                   "name": episode_name(series, r["path"], r["info"]), "error": ""}
                    n += 1
                RAW.save()
            log(f"Átvétel {'visszavonva' if cancel else 'sorba állítva'}: {group} ({n} fájl)")
            return self.send_json({"ok": True, "count": n})
        if p == "/api/admin/nas":
            # a jelszót a gép csak egy rövid életű, csak a mese felhasználó által olvasható kérésfájlba írja;
            # a root szkript átveszi, védett helyre teszi és a kérést törli. Naplóba soha nem kerül.
            if data.get("action") == "off":
                req = {"action": "off"}
            else:
                req = {k: str(data.get(k, ""))[:300] for k in ("host", "path", "user", "password")}
            fd = os.open(NAS_REQ, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(req, f, ensure_ascii=False)
            log("NAS-forrás: " + ("kikapcsolás kérve" if req.get("action") == "off"
                                  else f"beállítás kérve ({req.get('host')}/{req.get('path')}, {req.get('user')})"))
            try:
                NAS_STATUS.unlink()
            except OSError:
                pass
            code, out = nas_trigger()
            if code != 0:
                NAS_REQ.unlink(missing_ok=True)
            return self.send_json({"ok": code == 0, "out": out})
        if p == "/api/admin/poweroff":
            log("Kikapcsolás kérésre")
            code, out = run(["sudo", "-n", "/usr/bin/systemctl", "poweroff"])
            return self.send_json({"ok": code == 0, "out": out})
        if p == "/api/admin/volume":
            step = data.get("step")
            if step in ("+5%", "-5%"):
                run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"], env_extra=user_env())
                run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", step], env_extra=user_env())
            return self.send_json(status()["audio"])
        if p == "/api/admin/audio-fix":
            code, out = run([str(APP_DIR / "system" / "audio-hdmi.sh")], env_extra=user_env(), timeout=30)
            return self.send_json({"ok": code == 0, "out": out})
        if p == "/api/admin/wifi":
            ssid = str(data.get("ssid", ""))
            pw = str(data.get("password", ""))
            if not ssid:
                return self.send_json({"ok": False, "out": "Hiányzik a hálózat neve."})
            cmd = ["nmcli", "device", "wifi", "connect", ssid]
            if pw:
                cmd += ["password", pw]
            code, out = run(cmd, timeout=60)
            log(f"Wi-Fi csatlakozás ({ssid}): {'sikerült' if code == 0 else 'nem sikerült'}")
            return self.send_json({"ok": code == 0, "out": out.replace(pw, "•••") if pw else out})
        return self.send_json({"hiba": "ismeretlen cím"}, 404)

    # -- tartalmak
    def catalog_payload(self):
        with LOCK:
            stories = [
                {k: s.get(k) for k in ("id", "title", "series", "episode", "duration", "bands",
                                       "heart", "mind", "sticky", "scary", "long_ok")}
                for s in CATALOG.data["stories"].values()
                if s.get("status") == "kesz" and s.get("enabled", True)
            ]
            cutoff = time.time() - 3 * 86400
            recent = [h["id"] for h in HISTORY.data["plays"] if h.get("ts", 0) > cutoff]
            kids = CHILDREN.data.get("children", [])
        return {"children": kids, "stories": stories, "bands": BANDS, "recent": recent,
                "host": socket.gethostname()}

    def screenshot(self):
        code, _ = run(["import", "-window", "root", "-resize", "1280x", "-quality", "72",
                       str(STATE_DIR / "kepernyo.jpg")], env_extra=user_env(), timeout=15)
        shot = STATE_DIR / "kepernyo.jpg"
        if code != 0 or not shot.exists():
            return self.send_json({"hiba": "nem sikerült képet készíteni"}, 503)
        return self.send_file(shot)

    def sse(self):
        q = queue.Queue(maxsize=100)
        CLIENTS.append(q)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            if q in CLIENTS:
                CLIENTS.remove(q)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    address_family = socket.AF_INET6

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        except OSError:
            pass
        super().server_bind()


def main():
    mimetypes.add_type("font/ttf", ".ttf")
    mimetypes.add_type("text/javascript", ".js")
    LIB_DIR.mkdir(parents=True, exist_ok=True) if DEV else None
    # félbeszakadt feldolgozások újrakezdése
    with LOCK:
        for s in CATALOG.data["stories"].values():
            if s.get("status") == "feldolgozas":
                s["status"] = "uj"
        CATALOG.save()
    for f in CACHE_DIR.glob("*.tmp.mp4"):
        f.unlink()
    threading.Thread(target=worker, daemon=True).start()
    try:
        srv = Server(("::", PORT), Handler)
    except OSError:                              # nincs IPv6 a gépen: csak IPv4
        Server.address_family = socket.AF_INET
        srv = Server(("0.0.0.0", PORT), Handler)
    log(f"Mesegép szerver fut a {PORT}-as porton (tár: {LIB_DIR})")
    srv.serve_forever()


if __name__ == "__main__":
    main()
