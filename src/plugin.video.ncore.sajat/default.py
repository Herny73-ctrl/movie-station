# -*- coding: utf-8 -*-
"""nCore Tv +: kategóriák, keresés, lejátszás Elementummal. Belépés és lista a nyilvános Jackett ncore.yml alapján."""
import html
import http.cookiejar
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
import urllib.parse
import urllib.request

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

BASE = "https://ncore.pro/"
CATEGORIES = [
    ("Film HD (magyar)", "hd_hun"), ("Film HD (angol)", "hd"), ("Film SD (magyar)", "xvid_hun"), ("Film SD (angol)", "xvid"),
    ("Sorozat HD (magyar)", "hdser_hun"), ("Sorozat HD (angol)", "hdser"), ("Sorozat SD (magyar)", "xvidser_hun"),
    ("Sorozat SD (angol)", "xvidser"),
]
VIDEO = [c for _, c in CATEGORIES]
# a "tipus" több kód is lehet, vesszővel: a csoport a kapcsolójával együtt
EXTRA = [("Zene (magyar)", "mp3_hun,lossless_hun", "show_music"), ("Zene (külföldi)", "mp3,lossless", "show_music"),
         ("Videoklip", "clip", "show_music"), ("XXX", "xxx_hd,xxx_xvid,xxx_dvd", "show_xxx")]
RESOLUTIONS = ["", r"2160p|\b4K\b", "1080[pi]", "720p"]   # a beállítás sorrendje
HD = ("hd_hun", "hd", "hdser_hun", "hdser")   # ezekben van felbontás szerinti bontás
SPLIT = [("Mind", 0, ""), ("4K (2160p)", 1, "2160p"), ("1080p", 2, "1080p"), ("720p", 3, "720p")]
GENRES = {28: "Akció", 12: "Kaland", 16: "Animáció", 35: "Vígjáték", 80: "Bűnügyi", 99: "Dokumentum", 18: "Dráma", 10751: "Családi",
          14: "Fantasy", 36: "Történelmi", 27: "Horror", 10402: "Zenés", 9648: "Rejtély", 10749: "Romantikus", 878: "Sci-fi",
          10770: "Tévéfilm", 53: "Thriller", 10752: "Háborús", 37: "Western", 10759: "Akció és kaland", 10762: "Gyerek", 10763: "Hírek",
          10764: "Valóságshow", 10765: "Sci-fi és fantasy", 10766: "Szappanopera", 10767: "Beszélgetős", 10768: "Háború és politika"}
GENRES_EN = {"Action": "Akció", "Adventure": "Kaland", "Animation": "Animáció", "Biography": "Életrajzi", "Comedy": "Vígjáték",
             "Crime": "Bűnügyi", "Documentary": "Dokumentum", "Drama": "Dráma", "Family": "Családi", "Fantasy": "Fantasy",
             "History": "Történelmi", "Horror": "Horror", "Music": "Zenés", "Musical": "Musical", "Mystery": "Rejtély",
             "Romance": "Romantikus", "Sci-Fi": "Sci-fi", "Sport": "Sport", "Thriller": "Thriller", "War": "Háborús", "Western": "Western"}
PRESETS = [("Friss filmek (2020–2026, 1080p)", {"q": "1080p", "sort": "ctime", "since": "2020"}), ("Netflix 1080p", {"q": "NF 1080p", "sort": "ctime"})]


def clean_title(name):
    """'The.Film.2026.1080p.WEB…' → ('The Film', 2026); évszám nélkül a minőségjelzés előtti rész."""
    m = re.search(r"^(.+)[. _(\[-]+((?:19|20)\d\d)(?![\dpi])", name)
    title, year = (m.group(1), int(m.group(2))) if m else (re.split(r"[. _](?:\d{3,4}[pi])\b", name)[0], 0)
    return re.sub(r"[._]+", " ", title).strip(), year


def parse_list(page):
    """A torrentlista sorai: azonosító, név, méret, seeder, borító, IMDb. A sorrendet a lekérés adja."""
    rows = []
    for block in re.split(r'<div class="box_torrent">', page)[1:]:
        m = re.search(r'action=details&(?:amp;)?id=(\d+)"[^>]*?title="([^"]+)"', block)
        if not m:
            continue
        size = re.search(r'class="box_meret2">([^<]*)<', block)
        seed = re.search(r'class="box_s2">\s*(?:<a[^>]*>)?\s*(\d+)', block)
        poster = re.search(r"mutat\('(https?://[^']+)'", block)
        rating = re.search(r"imdb:\s*(\d+(?:\.\d+)?)", block, re.I)
        name = html.unescape(m.group(2))
        title, year = clean_title(name)
        imdb = re.search(r"imdb\.com/title/(tt\d+)", block)
        rows.append({"imdb": imdb.group(1) if imdb else "", "id": m.group(1), "name": name, "title": title, "year": year,
                     "size": size.group(1).strip() if size else "", "seed": int(seed.group(1)) if seed else 0,
                     "poster": poster.group(1) if poster else "", "rating": rating.group(1) if rating else ""})
    return rows


def keep(row, year_from, year_to, min_seed):
    """Évszám- és seeder-szűrő (0 = nincs korlát). Évszám nélküli kiadás évszűrésnél kimarad."""
    if row["seed"] < min_seed:
        return False
    if (year_from or year_to) and not row["year"]:
        return False
    return (not year_from or row["year"] >= year_from) and (not year_to or row["year"] <= year_to)


def allowed(row, resolution, banned):
    """Felbontás-szűrő és tiltólista (névrészlet vagy IMDb-azonosító, vesszővel elválasztva)."""
    if RESOLUTIONS[resolution] and not re.search(RESOLUTIONS[resolution], row["name"], re.I):
        return False
    words = [w.strip().lower() for w in banned.split(",") if w.strip()]
    return not any(w in row["name"].lower() or w == row["imdb"] for w in words)


def parse_details(page):
    """Leírás és mintaképek az adatlapról."""
    text = re.search(r'class="torrent_leiras[^"]*"[^>]*>(.*?)</div>', page, re.S)
    plot = ""
    if text:
        plot = re.sub(r"<br\s*/?>", "\n", text.group(1))
        plot = re.sub(r"\n\s*\n+", "\n", html.unescape(re.sub(r"<[^>]+>", "", plot))).strip()
    samples = []
    # a mintaképek a "fancy_groups" nagyítós linkekben vannak (a címnek nincs kiterjesztése)
    for tag in re.findall(r'<a\b[^>]*class="fancy_groups"[^>]*>', page):
        href = re.search(r'href="(https?://[^"]+)"', tag)
        if href and html.unescape(href.group(1)) not in samples:
            samples.append(html.unescape(href.group(1)))
    return plot[:1500], samples[:8]


def download_url(page, torrent_id):
    """A .torrent linkje az adatlapról (személyes kulcsot tartalmaz: nem írjuk naplóba, nem tároljuk)."""
    m = re.search(r'href="(torrents\.php\?action=download&(?:amp;)?id=%s&[^"]+)"' % re.escape(torrent_id), page)
    return BASE + html.unescape(m.group(1)) if m else None


SEASON_PACK = re.compile(r"(?i)[. _\-]S\d{1,2}(?![\dE]|[. _\-]E\d)")
SERIES = re.compile(r"(?i)\bS\d{1,2}(E\d+)?\b")
VIDEO_EXT = (".mkv", ".mp4", ".avi", ".ts", ".m4v")
AUDIO_EXT = (".mp3", ".flac", ".m4a", ".ogg", ".wav")


def bdecode(data, i=0):
    """Bencode-olvasó a .torrent fájlhoz: (érték, következő pozíció)."""
    c = data[i:i + 1]
    if c == b"i":
        end = data.index(b"e", i)
        return int(data[i + 1:end]), end + 1
    if c in (b"l", b"d"):
        i, items = i + 1, []
        while data[i:i + 1] != b"e":
            value, i = bdecode(data, i)
            items.append(value)
        return (items if c == b"l" else dict(zip(items[::2], items[1::2]))), i + 1
    colon = data.index(b":", i)
    end = colon + 1 + int(data[i:colon])
    return data[colon + 1:end], end


def episodes(torrent):
    """A torrent epizódfájljai: (évad, rész, fájlindex), sorrendben. Az index a torrent fájllistájában elfoglalt hely."""
    found = []
    for index, f in enumerate(bdecode(torrent)[0][b"info"].get(b"files", [])):
        name = f[b"path"][-1].decode("utf-8", "replace")
        m = re.search(r"(?i)S(\d{1,2})[. _\-]?E(\d{1,3})", name)
        if m and name.lower().endswith(VIDEO_EXT) and "sample" not in name.lower():
            found.append((int(m.group(1)), int(m.group(2)), index))
    return sorted(found)


def tracks(torrent):
    """Zenei torrent számai: (fájlnév, fájlindex), név szerint."""
    names = [(f[b"path"][-1].decode("utf-8", "replace"), i) for i, f in enumerate(bdecode(torrent)[0][b"info"].get(b"files", []))]
    return sorted((n, i) for n, i in names if n.lower().endswith(AUDIO_EXT))


SORTS = ["seeders", "ctime", "times_completed", "name"]   # a beállítás sorrendje


def list_query(tipus=None, search="", page=1, sort="seeders", miben=""):
    q = [("miszerint", sort), ("hogyan", "ASC" if sort == "name" else "DESC"), ("oldal", str(page))]
    codes = tipus.split(",") if tipus else VIDEO
    if search:
        miben = miben or ("imdb" if re.fullmatch(r"tt\d{6,}", search) else "name")
        q += [("mire", search), ("miben", miben)]
    if search or len(codes) > 1:
        q.append(("tipus", "kivalasztottak_kozott"))
        q += [("kivalasztott_tipus[]", c) for c in codes]
    else:
        q.append(("tipus", codes[0]))
    return "torrents.php?" + urllib.parse.urlencode(q)


# Nyilvános, kulcs nélküli szolgáltatások; csak a keresett címet vagy az IMDb-azonosítót kapják meg.
def fetch_json(url):
    """Kiegészítő adat: hiba esetén üres, a lejátszás és a lista enélkül is működik."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return {}


def imdb_search(query):
    """IMDb-címkeresés: (azonosító, cím, év, szereplők, borító)."""
    data = fetch_json("https://v3.sg.media-imdb.com/suggestion/x/%s.json" % urllib.parse.quote(query.lower(), safe=""))
    return [(d["id"], d.get("l", ""), d.get("y", ""), d.get("s", ""), d.get("i", {}).get("imageUrl", ""))
            for d in data.get("d", []) if d.get("id", "").startswith("tt")]


def tmdb_key():
    """Az addon saját TMDB-kulcsa, üresen az appé (TVision); Kodiban csak a sajátja."""
    return xbmcaddon.Addon().getSetting("tmdb_key").strip() or getattr(xbmc, "tvision_tmdb_key", lambda: "")()


def tmdb_get(path, key, **q):
    """TMDB-hívás; a v3 kulcs paraméterként, a v4 „Read Access Token” (eyJ…) Bearer-fejlécben megy."""
    bearer = key.startswith("eyJ")
    url = "https://api.themoviedb.org/3%s?%s" % (path, urllib.parse.urlencode(q if bearer else dict(q, api_key=key)))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", **({"Authorization": "Bearer " + key} if bearer else {})})
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return {}


def lang():
    """A készülék nyelve (ISO 639-1, pl. "hu"); a TVision/Kodi beállításából jön."""
    return xbmc.getLanguage(xbmc.ISO_639_1) or "hu"


def genre_names(key, series, lg):
    """{azonosító: név} a TMDB műfaj-listájából a készülék nyelvén (magyarul a beépített lista)."""
    if lg == "hu":
        return GENRES
    data = tmdb_get("/genre/%s/list" % ("tv" if series else "movie"), key, language=lg)
    return {g["id"]: g["name"] for g in data.get("genres", [])}


def summary(tt, series, key=""):
    """(műfaj, rövid leírás): TMDB-kulccsal a készülék nyelvén, anélkül a Cinemeta angol leírása magyar műfajjal."""
    if key:
        lg = lang()
        found = tmdb_get("/find/" + tt, key, external_source="imdb_id", language=lg)
        for r in (found.get("tv_results" if series else "movie_results") or [])[:1]:
            if r.get("overview"):
                names = genre_names(key, series, lg)
                return ", ".join(names[g] for g in r.get("genre_ids", []) if g in names), r["overview"]
    m = fetch_json("https://v3-cinemeta.strem.io/meta/%s/%s.json" % ("series" if series else "movie", tt)).get("meta", {})
    return ", ".join(GENRES_EN.get(g, g) for g in m.get("genres") or []), m.get("description") or ""


def summaries(store, wanted, key):
    """{tt: [műfaj, leírás]} a kért (tt, sorozat-e) párokra; párhuzamosan tölt, és megjegyzi."""
    prefix = (lang() if key else "en") + ":"
    cache = store.data.get("meta", {})
    missing = {tt: series for tt, series in wanted if tt and prefix + tt not in cache}
    if missing:
        with ThreadPoolExecutor(8) as pool:
            for tt, found in zip(missing, pool.map(lambda t: summary(t, missing[t], key), missing)):
                if any(found):
                    cache[prefix + tt] = list(found)
        store.data["meta"] = dict(list(cache.items())[-600:])
        store._save()
    return {tt: cache[prefix + tt] for tt, _ in wanted if prefix + tt in cache}


def imdb_info(tt, series):
    """Magyarul nem elérhető IMDb-adatok (Cinemeta): műfaj, rendező, szereplők, pontszám, leírás."""
    m = fetch_json("https://v3-cinemeta.strem.io/meta/%s/%s.json" % ("series" if series else "movie", tt)).get("meta", {})
    lines = [("IMDb", m.get("imdbRating")), ("Rendező", ", ".join(m.get("director") or [])),
             ("Szereplők", ", ".join(m.get("cast") or []))]
    return "\n".join("%s: %s" % (k, v) for k, v in lines if v)


EPISODE = re.compile(r"(?i)S(\d{1,2})[. _\-]?E(\d{1,3})")


def watch_key(title, episode=""):
    """'Sorozat S02' + 'S02E03' → 'sorozat|2|3' (az évad-csomag és a külön feltöltött rész kulcsa ugyanaz); film: ''."""
    m = EPISODE.search(episode or title)
    return "%s|%d|%d" % (re.split(r"(?i) S\d", title)[0].strip().lower(), int(m[1]), int(m[2])) if m else ""


def next_part(parts, seen):
    """A legutolsó látott utáni rész (parts: (évad, rész, index) sorrendben); ha nincs ilyen, None."""
    last = max((n for n, hit in enumerate(seen) if hit), default=None)
    return parts[last + 1] if last is not None and last + 1 < len(parts) else None


class Store:
    """Előzmények, könyvjelzők, figyelt sorozatok, korábbi keresések egy JSON-fájlban."""
    def __init__(self, path):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}

    def items(self, key):
        return self.data.get(key, [])

    def add(self, key, item, limit=100):
        self.data[key] = ([item] + [x for x in self.items(key) if x != item and (not isinstance(x, dict) or x.get("id") != item.get("id"))])[:limit]
        self._save()

    def set_seen(self, title, newest):
        """A figyelt sorozat legfrissebb látott torrent-azonosítója."""
        for e in self.items("follows"):
            if e["title"] == title:
                e["seen"] = newest
        self._save()

    def toggle(self, key, item):
        """True, ha bekerült; False, ha kivettük."""
        kept = [x for x in self.items(key) if x["id"] != item["id"]]
        added = len(kept) == len(self.items(key))
        self.data[key] = ([item] if added else []) + kept
        self._save()
        return added

    def _save(self):
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)
        os.replace(self.path + ".tmp", self.path)


class Site:
    def __init__(self, addon):
        self.addon = addon
        profile = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
        os.makedirs(profile, exist_ok=True)
        self.jar = http.cookiejar.LWPCookieJar(os.path.join(profile, "cookies.txt"))
        try:
            self.jar.load(ignore_discard=True)
        except OSError:
            pass
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.opener.addheaders = [("User-Agent", "Mozilla/5.0 (Android) nCore-sajat")]

    def fetch(self, url):
        with self.opener.open(url, timeout=20) as r:
            return r.read()

    def _open(self, path, data=None):
        with self.opener.open(BASE + path, data, timeout=20) as r:
            return r.read().decode("utf-8", "replace")

    def get(self, path):
        page = self._open(path)
        if "profile.php" not in page:
            self.login()
            page = self._open(path)
        return page

    def login(self):
        user, password = self.addon.getSetting("username"), self.addon.getSetting("password")
        if not user or not password:
            raise RuntimeError("Add meg az nCore felhasználónevet és jelszót az addon beállításaiban.")
        form = {"nev": user, "pass": password, "2factor": self.addon.getSetting("twofactor"),
                "ne_leptessen_ki": "1", "set_lang": "hu", "submitted": "1"}
        self._open("login.php", urllib.parse.urlencode(form).encode())
        if "profile.php" not in self._open("index.php"):
            raise RuntimeError("Az nCore belépés nem sikerült (név, jelszó vagy kétlépcsős kód).")
        self.jar.save(ignore_discard=True)


def num(addon, key):
    try:
        return int(addon.getSetting(key) or 0)
    except ValueError:
        return 0


def main(argv):
    base, handle = argv[0], int(argv[1])
    args = dict(urllib.parse.parse_qsl(argv[2][1:]))
    action = args.get("action", "")
    addon = xbmcaddon.Addon()

    def url(**kw):
        return base + "?" + urllib.parse.urlencode(kw)

    def add(label, target, folder, art=None, info=None, label2=""):
        item = xbmcgui.ListItem(label=label)
        if label2:
            item.setLabel2(label2)
        if art:
            item.setArt(art)
        if info:
            item.setInfo("video", info)
        if not folder and "action=play" in target:
            item.setProperty("IsPlayable", "true")
        xbmcplugin.addDirectoryItem(handle, target, item, isFolder=folder)

    profile = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
    os.makedirs(profile, exist_ok=True)
    store = Store(os.path.join(profile, "store.json"))

    def done(**kw):
        return xbmcplugin.endOfDirectory(handle, **kw)

    def saved_item(e):
        add(e["title"], url(action="info", id=e["id"], title=e["title"], year=e.get("year", ""), poster=e.get("poster", ""),
                            series=e.get("series", ""), imdb=e.get("imdb", "")), True, {"thumb": e.get("poster", "")})

    if not action:
        add("Keresés", url(action="searchmenu"), True)
        add("Legutóbb nézett", url(action="saved", key="history"), True)
        add("Könyvjelzők", url(action="saved", key="bookmarks"), True)
        add("Figyelt sorozatok", url(action="follows"), True)
        add("nCore könyvjelzőim", url(action="ncorebm"), True)
        for label, tipus in CATEGORIES:
            if addon.getSetting("show_" + tipus) != "false":
                add(label, url(action="list", tipus=tipus), True)
        for label, tipus, switch in EXTRA:
            if addon.getSetting(switch) == "true":
                add(label, url(action="list", tipus=tipus), True)
        return done()

    if action == "list" and args.get("tipus") in HD and "res" not in args:
        for label, res, _ in SPLIT:
            add(label, url(action="list", tipus=args["tipus"], res=res), True)
        return done()

    if action == "searchmenu":
        add("Keresés cím vagy IMDb-azonosító (tt…) szerint", url(action="search"), True)
        add("Keresés IMDb-ből (cím alapján)", url(action="imdb"), True)
        add("Keresés a leírásban (pl. színész neve)", url(action="search", miben="leiras"), True)
        for label, query in PRESETS:
            add(label, url(action="search", **query), True)
        for text in store.items("searches"):
            add("↻ " + text, url(action="search", q=text), True)
        return done()

    if action == "imdb":
        query = args.get("q") or xbmcgui.Dialog().input("Keresés az IMDb-n").strip()
        for tt, title, year, actors, poster in imdb_search(query) if query else []:
            add("%s (%s) · %s" % (title, year, actors), url(action="search", q=tt), True, {"thumb": poster})
        return done(succeeded=bool(query))

    if action == "saved":
        for e in store.items(args["key"]):
            saved_item(e)
        return done()

    if action in ("bookmarks", "follows_toggle"):
        entry = {k: args.get(k, "") for k in ("id", "title", "year", "poster", "series", "imdb")}
        key = "bookmarks" if action == "bookmarks" else "follows"
        if key == "follows":
            entry["id"] = entry["title"]
        added = store.toggle(key, entry)
        xbmcgui.Dialog().notification("nCore", "%s: %s" % ("Hozzáadva" if added else "Törölve", entry["title"]))
        return done(succeeded=False)

    site = Site(addon)

    def newest(batch):
        return max((int(r["id"]) for r in batch), default=0)

    if action == "follows":
        for n, e in enumerate(store.items("follows")):
            top = newest(parse_list(site.get(list_query(search=e["title"], sort="ctime")))) if n < 20 else 0
            fresh = bool(e.get("seen")) and top > e["seen"]
            if top and not e.get("seen"):   # első ellenőrzés: ez a kiindulópont
                store.set_seen(e["title"], top)
            add(e["title"] + ("  • ÚJ" if fresh else ""), url(action="search", q=e["title"], sort="ctime", follow=e["title"]), True,
                {"thumb": e.get("poster", "")})
        return done()

    if action == "play":
        link = download_url(site.get("torrents.php?action=details&id=" + str(int(args["id"]))), args["id"])
        if not link:
            raise RuntimeError("Nem találom a torrent letöltési linkjét az adatlapon.")
        target = "plugin://plugin.video.elementum/play?uri=" + urllib.parse.quote(link, safe="")
        if args.get("file"):
            target += "&oindex=%d" % int(args["file"])
        item = xbmcgui.ListItem(path=target)
        entry = {k: args.get(k, "") for k in ("id", "title", "year", "poster", "series", "imdb")}
        if entry["title"]:
            store.add("history", entry)
            key = watch_key(entry["title"], args.get("ep", ""))
            if key:
                store.add("watched", key, 3000)
        return xbmcplugin.setResolvedUrl(handle, True, item)

    if action == "samples":   # a lista fejlécében pörgő képek
        for sample in parse_details(site.get("torrents.php?action=details&id=" + str(int(args["id"]))))[1]:
            add("Mintakép", sample, False, {"fanart": sample})
        return xbmcplugin.endOfDirectory(handle)

    if action == "info":
        poster = args.get("poster", "")
        page = site.get("torrents.php?action=details&id=" + str(int(args["id"])))
        plot, samples = parse_details(page)
        xbmc.log("[nCore Tv +] adatlap: %d mintakép, leírás %d karakter" % (len(samples), len(plot)), xbmc.LOGINFO)
        tt = args.get("imdb") or (re.search(r"imdb\.com/title/(tt\d+)", page) or ["", ""])[1]
        entry = {"id": args["id"], "title": args.get("title", ""), "year": args.get("year", ""), "poster": poster,
                 "series": args.get("series", ""), "imdb": tt}
        if tt and addon.getSetting("imdb_info") != "false":
            head = summaries(store, [(tt, bool(entry["series"]))], tmdb_key()).get(tt, [])
            plot = "\n\n".join(x for x in ("\n".join(x for x in head if x), plot, imdb_info(tt, entry["series"])) if x)
        play = url(action="play", **entry)
        info = {"title": args.get("title", ""), "year": args.get("year", ""), "plot": plot}
        xbmcplugin.setContent(handle, "plex-samples")
        art = {"thumb": poster, "fanart": samples[0] if samples else poster}
        parts = []
        main_info = dict(info, samples="\n".join(samples))
        songs = []
        if args.get("series") or args.get("music"):
            link = download_url(page, args["id"])
            torrent = site.fetch(link) if link else b""
            if torrent:
                parts, songs = (episodes(torrent), []) if args.get("series") else ([], tracks(torrent))
        watched = set(store.items("watched"))
        show = re.split(r"(?i) S\d", args.get("title", ""))[0]
        codes = ["S%02dE%02d" % (season, number) for season, number, _ in parts]
        seen = [watch_key(entry["title"], code) in watched for code in codes]
        upcoming = next_part(parts, seen)
        # a felirat a sorozat nevével kezdődik, mert az app ebből keresi a következő részt
        if upcoming:
            code = codes[parts.index(upcoming)]
            add("%s %s · következő ▶" % (show, code), url(action="play", file=upcoming[2], ep=code, **entry), False, art, main_info)
        for (season, number, index), code, hit in zip(parts, codes, seen):
            add("%s %s%s" % (show, code, "  ✔" if hit else ""), url(action="play", file=index, ep=code, **entry), False, art, main_info)
        for name, index in songs:
            add(os.path.splitext(name)[0], url(action="play", file=index, **entry), False, art, main_info)
        if parts:
            first = upcoming or parts[0]
            play = url(action="play", file=first[2], ep=codes[parts.index(first)], **entry)
        elif songs:
            play = url(action="play", file=songs[0][1], **entry)
        else:
            add("▶ Lejátszás", play, False, art, main_info)
        add("★ Könyvjelző be/ki", url(action="bookmarks", **entry), False, {"thumb": poster}, info)
        if args.get("series"):
            name = re.split(r"(?i) S\d{1,2}", entry["title"])[0]
            add("👁 Sorozat figyelése be/ki", url(action="follows_toggle", **dict(entry, title=name)), False, {"thumb": poster}, info)
        for n, sample in enumerate(samples, 1):
            add("Mintakép %d" % n, play, False, {"thumb": sample, "fanart": sample}, info)
        return xbmcplugin.endOfDirectory(handle)

    search = args.get("q", "")
    miben = args.get("miben", "")
    if action == "search" and not search:
        search = xbmcgui.Dialog().input("Keresés az nCore-on").strip()
        if not search:
            return done(succeeded=False)
        store.add("searches", search, 10)

    years = (num(addon, "year_from"), num(addon, "year_to"))
    min_seed = num(addon, "min_seed")
    sort = args.get("sort") or SORTS[num(addon, "sort") % len(SORTS)]
    since = int(args.get("since") or 0)
    if since:
        years = (max(years[0], since), years[1])
    resolution, banned = num(addon, "resolution") % len(RESOLUTIONS), addon.getSetting("banned")
    music = args.get("tipus", "").startswith(("mp3", "lossless"))
    within = SPLIT[int(args.get("res") or 0)][2]   # a kategórián belül az nCore névkeresése válogat
    resolution = int(args.get("res") or 0) or resolution
    page = int(args.get("page", 1))
    rows, fetched = [], 0
    # szűrésnél egy oldal kevés lehet: legfeljebb 5 oldalt olvasunk, amíg összejön egy képernyőnyi
    if action == "ncorebm":
        batch = []
        rows = parse_list(site.get("bookmarks.php"))
        xbmc.log("[nCore Tv +] könyvjelzők: %d" % len(rows), xbmc.LOGINFO)
        fetched = 5
    while fetched < 5 and len(rows) < 20:
        batch = parse_list(site.get(list_query(args.get("tipus"), search or within, page + fetched, sort, miben)))
        fetched += 1
        if args.get("follow") and fetched == 1 and page == 1 and batch:
            store.set_seen(args["follow"], newest(batch))
        # zenénél a videós szűrők (év, felbontás) nem értelmesek
        rows += [r for r in batch if keep(r, *((0, 0) if music else years), min_seed)
                 and allowed(r, 0 if music else resolution, banned)]
        if not batch:
            break

    detail = addon.getSetting("show_detail") != "false"
    xbmcplugin.setContent(handle, "plex")
    watched = set(store.items("watched"))
    described = {}
    if addon.getSetting("imdb_info") != "false" and not music:
        described = summaries(store, [(r["imdb"], bool(SERIES.search(r["name"]))) for r in rows], tmdb_key())
    for r in rows:
        label = "%s (%d)" % (r["title"], r["year"]) if r["year"] else r["title"]
        facts = "%s · %d seed" % (r["size"], r["seed"])
        pack = bool(SEASON_PACK.search(r["name"]))
        single = EPISODE.search(r["name"])   # "Show.2019.S02E03": az évszámmal együtt a rész is leesne a címről
        if single and not EPISODE.search(r["title"]):
            r["title"] = "%s S%02dE%02d" % (r["title"], int(single[1]), int(single[2]))
            label = "%s (%d)" % (r["title"], r["year"]) if r["year"] else r["title"]
        if pack:   # az évad-csomagból mindig az epizódlista jön, különben nincs mit választani
            label = r["title"] = "%s %s" % (SEASON_PACK.split(r["title"] + " ")[0].strip(), SEASON_PACK.search(r["name"]).group(0)[1:].upper())
        page_first = detail or pack or music
        target = url(action="info", id=r["id"], title=r["title"], year=r["year"] or "", poster=r["poster"],
                     series="1" if SERIES.search(r["name"]) else "", music="1" if music else "", imdb=r["imdb"]) if page_first else url(
                         action="play", id=r["id"], title=r["title"], year=r["year"] or "", poster=r["poster"], imdb=r["imdb"])
        if watch_key(r["title"]) in watched:
            label += "  ✔"
        add(label, target, page_first, {"thumb": r["poster"], "poster": r["poster"]},
            {"title": r["title"], "year": r["year"] or "", "rating": r["rating"],
             "genre": described.get(r["imdb"], ["", ""])[0],
             "plot": "\n".join(x for x in described.get(r["imdb"], []) if x) or r["name"],
             "samples": url(action="samples", id=r["id"])}, facts)
    if batch:
        more = {"action": action, "page": page + fetched}
        more.update({k: args[k] for k in ("tipus", "miben", "sort", "since", "res") if args.get(k)})
        if search:
            more["q"] = search
        add("Következő oldal ›", url(**more), True)
    elif not rows:
        add("Nincs találat (nézd meg a szűrőket a beállításokban)", base, True)
    xbmcplugin.endOfDirectory(handle)


if __name__ == "__main__":
    main(sys.argv)
