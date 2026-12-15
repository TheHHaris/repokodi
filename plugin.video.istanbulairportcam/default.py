
# -*- coding: utf-8 -*-
import sys
import re
import os
import json
import urllib.request
import urllib.parse

import xbmc
import xbmcgui
import xbmcplugin
import xbmcaddon
import xbmcvfs


ADDON_NAME = "Istanbul Airport Live Cam"
ADDON = xbmcaddon.Addon()

# ==========================================
# VPS CONFIGURATION
# ==========================================

PROXY_KEY = "04f44e801f26e284dcd0591a7d285ed7c885c4a782b4eb78f24bfe57a607a70e"

PROXY_ROOT = f"https://istanbulcam.devisax.com/{PROXY_KEY}"

BASE = f"{PROXY_ROOT}/turistikcam"
CATALOG_URL = f"{PROXY_ROOT}/cameras.json"

PROFILE_DIR = xbmcvfs.translatePath(
    ADDON.getAddonInfo("profile")
)

CACHE_FILE = os.path.join(
    PROFILE_DIR,
    "cameras_cache.json"
)

CAMERA_PATH_RE = re.compile(
    r"[a-zA-Z0-9_-]+\.stream/playlist\.m3u8"
)

# ==========================================
# AIRPORT CONFIGURATION
# ==========================================

PLAYER_URL = (
    "https://play28.player.im/player/kamera/"
    "play.php?kamera=apron&uid=2&sid=1"
)

M3U8_RE = re.compile(
    r'(https?://[^\s"\']+?\.m3u8\?[^\s"\']*?'
    r'\banahtar=[^&"\']+&sure=\d+[^\s"\']*)',
    re.IGNORECASE
)

AIRPORT_ITEMS = [
    ("Istanbul Airport - Apron 2 (LIVE)", "airport_apron2"),
    ("Istanbul Airport - Apron (LIVE)", "airport_apron"),
    ("Istanbul Airport - ApronG (LIVE)", "airport"),
]

# ==========================================
# LOGGING
# ==========================================

def log(message, level=xbmc.LOGINFO):
    xbmc.log(f"[{ADDON_NAME}] {message}", level)


def notify(message, error=False):
    xbmcgui.Dialog().notification(
        ADDON_NAME,
        message,
        xbmcgui.NOTIFICATION_ERROR
        if error else xbmcgui.NOTIFICATION_INFO,
        4000
    )

# ==========================================
# HTTP
# ==========================================

def http_get(url, timeout=15):
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0 Safari/537.36"
        ),
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9,tr;q=0.8"
    }

    req = urllib.request.Request(
        url,
        headers=headers
    )

    with urllib.request.urlopen(
        req,
        timeout=timeout
    ) as resp:
        data = resp.read()

    return data.decode("utf-8", "ignore")

# ==========================================
# DYNAMIC IBB CAMERA CATALOG
# ==========================================

def validate_catalog(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid catalog")

    cameras = data.get("cameras")

    if not isinstance(cameras, list):
        raise ValueError("Invalid camera list")

    result = []
    seen = set()

    for camera in cameras:
        if not isinstance(camera, dict):
            continue

        camera_id = camera.get("id")
        name = camera.get("name")
        path = camera.get("path")

        if not all(
            isinstance(value, str) and value.strip()
            for value in (camera_id, name, path)
        ):
            continue

        if not re.fullmatch(
            r"[a-zA-Z0-9_-]+",
            camera_id
        ):
            continue

        if not CAMERA_PATH_RE.fullmatch(path):
            continue

        if camera_id in seen:
            continue

        seen.add(camera_id)

        result.append({
            "id": camera_id,
            "name": name,
            "path": path
        })

    if not result:
        raise ValueError("Camera catalog is empty")

    return sorted(
        result,
        key=lambda camera: camera["name"].casefold()
    )


def save_catalog_cache(cameras):
    try:
        os.makedirs(
            PROFILE_DIR,
            exist_ok=True
        )

        temp_file = CACHE_FILE + ".tmp"

        with open(
            temp_file,
            "w",
            encoding="utf-8"
        ) as file:
            json.dump(
                {"cameras": cameras},
                file,
                ensure_ascii=False,
                indent=2
            )

        os.replace(
            temp_file,
            CACHE_FILE
        )

        log("Camera catalog cached successfully")

    except Exception as exc:
        log(
            f"Cache write error: {type(exc).__name__}",
            xbmc.LOGWARNING
        )


def load_catalog_cache():
    try:
        with open(
            CACHE_FILE,
            "r",
            encoding="utf-8"
        ) as file:
            data = json.load(file)

        cameras = validate_catalog(data)

        log(
            f"Loaded {len(cameras)} cached cameras"
        )

        return cameras

    except Exception:
        return []


def get_ibb_cameras():
    try:
        response = http_get(
            CATALOG_URL,
            timeout=8
        )

        data = json.loads(response)

        cameras = validate_catalog(data)

        save_catalog_cache(cameras)

        log(
            f"Loaded {len(cameras)} cameras from VPS"
        )

        return cameras

    except Exception as exc:
        log(
            f"Catalog error: {type(exc).__name__}",
            xbmc.LOGWARNING
        )

        cameras = load_catalog_cache()

        if cameras:
            notify("Koristim posljednju sacuvanu listu kamera.")
            return cameras

        notify(
            "IBB katalog trenutno nije dostupan.",
            error=True
        )

        return []

# ==========================================
# AIRPORT STREAM
# ==========================================

def airport_variant(stream_url, mount):
    return re.sub(
        r'(https://cdn-iga\.yayin\.com\.tr/igaistanbul/)[^/]+(/)',
        r'\1' + mount + r'\2',
        stream_url
    )


def extract_m3u8(html):
    cleaned = html.replace("\\/", "/")

    match = M3U8_RE.search(cleaned)

    if match:
        return match.group(1)

    path_m = re.search(
        r'(igaistanbul/[a-zA-Z0-9_-]+/playlist\.m3u8)',
        cleaned,
        re.IGNORECASE
    )

    path = (
        path_m.group(1)
        if path_m
        else "igaistanbul/apron2/playlist.m3u8"
    )

    key_m = re.search(
        r'anahtar["\']?\s*[:=]\s*["\']?([A-Za-z0-9_-]+)',
        cleaned
    )

    sure_m = re.search(
        r'sure["\']?\s*[:=]\s*["\']?(\d+)',
        cleaned
    )

    if not (key_m and sure_m):
        key_m = key_m or re.search(
            r'anahtar=([A-Za-z0-9_-]+)',
            cleaned
        )

        sure_m = sure_m or re.search(
            r'sure=(\d+)',
            cleaned
        )

    if not (key_m and sure_m):
        return None

    anahtar = key_m.group(1)
    sure = sure_m.group(1)

    return (
        f"https://cdn-iga.yayin.com.tr/{path}"
        f"?anahtar={anahtar}&sure={sure}"
    )


def get_airport_stream_url():
    html = http_get(PLAYER_URL)
    return extract_m3u8(html)

# ==========================================
# KODI DIRECTORY
# ==========================================

def add_camera_item(handle, label, cam, path=None):
    li = xbmcgui.ListItem(label=label)

    li.setInfo(
        "video",
        {"title": label}
    )

    li.setProperty(
        "IsPlayable",
        "true"
    )

    params = {
        "action": "play",
        "cam": cam
    }

    if path:
        params["path"] = path

    url = (
        sys.argv[0]
        + "?"
        + urllib.parse.urlencode(params)
    )

    xbmcplugin.addDirectoryItem(
        handle,
        url,
        li,
        isFolder=False
    )


def list_root():
    handle = int(sys.argv[1])

    xbmcplugin.setPluginCategory(
        handle,
        ADDON_NAME
    )

    xbmcplugin.setContent(
        handle,
        "videos"
    )

    # Airport cameras
    for label, cam in AIRPORT_ITEMS:
        add_camera_item(
            handle,
            label,
            cam
        )

    # Dynamic IBB cameras
    cameras = get_ibb_cameras()

    for camera in cameras:
        label = (
            f"Istanbul - {camera['name']} "
            "(IBB LIVE)"
        )

        add_camera_item(
            handle,
            label,
            f"ibb_{camera['id']}",
            camera["path"]
        )

    xbmcplugin.endOfDirectory(
        handle,
        succeeded=True,
        cacheToDisc=False
    )

# ==========================================
# PLAYBACK
# ==========================================

def play_ibb(handle, cam, path):
    if not CAMERA_PATH_RE.fullmatch(path or ""):
        notify(
            "Neispravna adresa kamere.",
            error=True
        )

        xbmcplugin.setResolvedUrl(
            handle,
            False,
            xbmcgui.ListItem()
        )

        return

    camera_id = cam.removeprefix("ibb_")
    playlist_url = f"{PROXY_ROOT}/live/{camera_id}/index.m3u8"

    log(f"Playing IBB camera: {cam}")

    li = xbmcgui.ListItem(
        path=playlist_url
    )

    li.setProperty(
        "IsPlayable",
        "true"
    )

    li.setMimeType(
        "application/vnd.apple.mpegurl"
    )

    li.setContentLookup(False)

    xbmcplugin.setResolvedUrl(
        handle,
        True,
        li
    )


def play_airport(handle, cam):
    stream_url = None

    try:
        stream_url = get_airport_stream_url()

    except Exception as exc:
        log(
            f"Airport stream error: {type(exc).__name__}",
            xbmc.LOGERROR
        )

    if not stream_url:
        notify(
            "Ne mogu pronaci airport live stream.",
            error=True
        )

        xbmcplugin.setResolvedUrl(
            handle,
            False,
            xbmcgui.ListItem()
        )

        return

    if cam == "airport_apron":
        stream_url = airport_variant(
            stream_url,
            "apron"
        )
    else:
        stream_url = airport_variant(
            stream_url,
            "apron2"
        )

    airport_headers = (
        "User-Agent=Mozilla/5.0 "
        "(Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
        "&Referer=https://play28.player.im/"
        "&Origin=https://play28.player.im"
    )

    li = xbmcgui.ListItem(
        path=stream_url + "|" + airport_headers
    )

    li.setProperty(
        "IsPlayable",
        "true"
    )

    xbmcplugin.setResolvedUrl(
        handle,
        True,
        li
    )


def play(cam, path=None):
    handle = int(sys.argv[1])

    if cam.startswith("ibb_"):
        play_ibb(
            handle,
            cam,
            path
        )
        return

    if cam in {
        "airport",
        "airport_apron",
        "airport_apron2"
    }:
        play_airport(
            handle,
            cam
        )
        return

    notify(
        "Nepoznata kamera.",
        error=True
    )

    xbmcplugin.setResolvedUrl(
        handle,
        False,
        xbmcgui.ListItem()
    )

# ==========================================
# ROUTER
# ==========================================

def router(paramstring):
    params = dict(
        urllib.parse.parse_qsl(
            paramstring.lstrip("?")
        )
    )

    if params.get("action") == "play":
        play(
            params.get("cam", "airport"),
            params.get("path")
        )
    else:
        list_root()


if __name__ == "__main__":
    router(
        sys.argv[2]
        if len(sys.argv) > 2
        else ""
    )
