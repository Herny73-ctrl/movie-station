# -*- coding: utf-8 -*-
"""Torrent +: keresés (Burst), magnet/.torrent megnyitás és lejátszás az Elementum motorral."""
import json, os, sys, urllib.parse
import xbmc, xbmcaddon, xbmcgui, xbmcplugin, xbmcvfs

ELEMENTUM = "plugin://plugin.video.elementum/"
ADDON = xbmcaddon.Addon()
BASE = sys.argv[0]
HANDLE = int(sys.argv[1]) if len(sys.argv) > 1 else -1
HISTORY_MAX = 30


def url(**kw):
    return BASE + "?" + urllib.parse.urlencode(kw)


def history_path():
    d = xbmcvfs.translatePath(ADDON.getAddonInfo("profile"))
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "history.json")


def history_load():
    try:
        with open(history_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def history_add(uri, title):
    items = [h for h in history_load() if h["uri"] != uri]
    items.insert(0, {"uri": uri, "title": title})
    with open(history_path(), "w", encoding="utf-8") as f:
        json.dump(items[:HISTORY_MAX], f, ensure_ascii=False)


def valid_uri(uri):
    low = uri.lower()
    return low.startswith("magnet:") or low.endswith(".torrent") or ".torrent?" in low


def play_target(uri):
    return ELEMENTUM + "play?uri=" + urllib.parse.quote(uri, safe="")


def add(label, target, folder, art=None):
    item = xbmcgui.ListItem(label=label)
    if not folder:
        item.setProperty("IsPlayable", "true")
    if art:
        item.setArt(art)
    xbmcplugin.addDirectoryItem(HANDLE, target, item, folder)


def root():
    add("Keresés (Burst)", url(action="search"), True)
    add("Magnet vagy .torrent hivatkozás megnyitása", url(action="open"), True)
    add("Torrent fájlok a mappából", url(action="folder"), True)
    add("Előzmények", url(action="history"), True)
    xbmcplugin.endOfDirectory(HANDLE)


def search():
    q = xbmcgui.Dialog().input("Mit keresel?", type=xbmcgui.INPUT_ALPHANUM).strip()
    if not q:
        return xbmcplugin.endOfDirectory(HANDLE, False)
    # az Elementum maga listázza a Burst találatait és játssza le a választottat
    add("Találatok: " + q, ELEMENTUM + "search?q=" + urllib.parse.quote(q), True)
    xbmcplugin.endOfDirectory(HANDLE)


def open_link():
    uri = xbmcgui.Dialog().input("Magnet-link vagy .torrent hivatkozás/útvonal", type=xbmcgui.INPUT_ALPHANUM).strip()
    if not uri:
        return xbmcplugin.endOfDirectory(HANDLE, False)
    if not valid_uri(uri):
        xbmcgui.Dialog().notification("Torrent +", "Ez nem magnet-link és nem .torrent fájl", xbmcgui.NOTIFICATION_ERROR)
        return xbmcplugin.endOfDirectory(HANDLE, False)
    add(uri[:80], url(action="play", uri=uri), False)
    xbmcplugin.endOfDirectory(HANDLE)


def folder():
    path = ADDON.getSetting("folder").strip()
    if not path:
        xbmcgui.Dialog().ok("Torrent +", "Add meg a .torrent fájlok mappáját a beállításokban.")
        return xbmcplugin.endOfDirectory(HANDLE, False)
    path = path if path.endswith("/") else path + "/"
    _, files = xbmcvfs.listdir(path)
    for name in sorted(f for f in files if f.lower().endswith(".torrent")):
        add(name[:-8], url(action="play", uri=path + name), False)
    xbmcplugin.endOfDirectory(HANDLE)


def history():
    for h in history_load():
        add(h["title"], url(action="play", uri=h["uri"]), False)
    xbmcplugin.endOfDirectory(HANDLE)


def play(uri):
    if not valid_uri(uri):
        return xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
    history_add(uri, urllib.parse.unquote(uri.rsplit("/", 1)[-1])[:80] if not uri.lower().startswith("magnet:") else
                (urllib.parse.parse_qs(uri[8:]).get("dn") or [uri[:60]])[0])
    xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=play_target(uri)))


def main(argv):
    args = dict(urllib.parse.parse_qsl(argv[2][1:])) if len(argv) > 2 else {}
    action = args.get("action", "")
    if action == "search": search()
    elif action == "open": open_link()
    elif action == "folder": folder()
    elif action == "history": history()
    elif action == "play": play(args.get("uri", ""))
    else: root()


if __name__ == "__main__":
    main(sys.argv)
