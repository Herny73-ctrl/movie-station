#!/usr/bin/env python3
"""Movie Station repó: a src/ addonjaiból, a repository csomagból és a legfrissebb Elementumból (GitHub-kiadás, arm + arm64)
kész addons.xml(.md5). A csomagok a tároló kiadásaiban vannak (címke = addon-azonosító), így a git-történet nem hízik."""
import datetime, hashlib, io, json, os, subprocess, urllib.request, zipfile
import xml.etree.ElementTree as ET

REPO = "Herny73-ctrl/movie-station"
INFO = f"https://raw.githubusercontent.com/{REPO}/main/"
DATA = f"https://github.com/{REPO}/releases/download/"
REPO_ID = "repository.moviestation"
REPO_XML = f"""<addon id="{REPO_ID}" name="Movie Station" version="1.0.0" provider-name="Haikoto">
  <extension point="xbmc.addon.repository">
    <dir><info>{INFO}addons.xml</info><checksum>{INFO}addons.xml.md5</checksum><datadir zip="true">{DATA}</datadir></dir>
  </extension>
  <extension point="xbmc.addon.metadata"><summary lang="hu">Movie Station addon-tároló</summary><platform>all</platform></extension>
</addon>"""


def gh(*args):
    return subprocess.run(["gh", *args], capture_output=True, text=True)


def published(aid, name):
    r = gh("release", "view", aid, "-R", REPO, "--json", "assets")
    return r.returncode == 0 and name in [a["name"] for a in json.loads(r.stdout)["assets"]]


def upload(aid, ver, data):
    name = f"{aid}-{ver}.zip"
    os.makedirs("out", exist_ok=True)
    open("out/" + name, "wb").write(data)
    if gh("release", "view", aid, "-R", REPO).returncode:
        assert gh("release", "create", aid, "-R", REPO, "--title", aid, "--notes", "Kodi-csomag").returncode == 0, aid
    r = gh("release", "upload", aid, "out/" + name, "--clobber", "-R", REPO)
    assert r.returncode == 0, r.stderr
    print("feltöltve:", name)


PLUS = ".4"   # a hivatalos verzió + ez: a mi módosításunk újabb, így a frissítés lecseréli a hivatalosat


def edit(files, path, old, new):
    data = files[path].decode("utf8")
    assert data.count(old) == 1, (path, old)
    files[path] = data.replace(old, new).encode("utf8")


def plus_elementum(files, ver):
    """Elementum +: a hivatalos csomag, hosszabb időtúllépésekkel és keresés-gyorsítótárral (lassú torrentnél ne szakadjon meg)."""
    a, s = "plugin.video.elementum/addon.xml", "plugin.video.elementum/resources/settings.xml"
    edit(files, a, 'name="Elementum" version="%s"' % ver, 'name="Elementum +" version="%s%s"' % (ver, PLUS))
    edit(files, s, 'id="buffer_timeout" label="30088" type="slider" option="int" range="10,5,600" default="60"',
         'id="buffer_timeout" label="30088" type="slider" option="int" range="10,5,600" default="120"')
    edit(files, s, 'id="magnet_resolve_timeout" label="30610" type="slider" option="int" range="1,1,600" default="60"',
         'id="magnet_resolve_timeout" label="30610" type="slider" option="int" range="1,1,600" default="90"')
    edit(files, s, 'id="use_cache_search" label="30389" type="bool" default="false"',
         'id="use_cache_search" label="30389" type="bool" default="true"')
    # a Burst nélkül nincs forrás („no links”): függőségként települjön vele együtt
    edit(files, a, '<import addon="script.module.kodi-six" />', '<import addon="script.module.kodi-six" />\n        <import addon="script.elementum.burst" />')
    # a motor letöltése csak akkor kell, ha nincs bináris: a verzióösszehasonlítás a „+” verziószámmal minden indításkor újraletöltené a 48 MB-ot
    edit(files, "plugin.video.elementum/resources/site-packages/elementum/daemon.py",
         "if not os.path.exists(binary_path) or not installed_version or version_tuple(ADDON_VERSION) > version_tuple(installed_version):",
         "if not os.path.exists(binary_path) or not installed_version:")
    # az addon a motort elavultnak hiszi, ha a verziója nagyobb a bin/*/version fájlénál, és mást tölt le: a mellékelt motor verziója az addoné legyen
    for n in files:
        if n.startswith("plugin.video.elementum/resources/bin/") and n.endswith("/version"):
            files[n] = ("v%s%s\n" % (ver, PLUS)).encode()


def plus_burst(files, ver):
    """Burst +: a „Kiegyensúlyozott” rendezés streamelésre: seed ≤60, 15 GB fölött a méret osztja a pontot, a REMUX felez."""
    edit(files, "script.elementum.burst/addon.xml", 'version="%s"' % ver, 'version="%s%s"' % (ver, PLUS))
    edit(files, "script.elementum.burst/addon.xml", "Burst[/COLOR]\"", "Burst[/COLOR] +\"")
    p = "script.elementum.burst/burst/provider.py"
    edit(files, p, "from .utils import ADDON_PATH, get_int, clean_size,", "from .utils import ADDON_PATH, get_int, size_int, clean_size,")
    edit(files, p, "sort_balance = (sort_seeds + 1) * 3 * sort_resolution",
         "sort_balance = (min(sort_seeds, 60) + 1) * 3 * sort_resolution / (1 + max(0.0, size_int(size) / 1e9 - 15) / 5) "
         "/ (2 if 'remux' in name.lower() else 1)  # Movie Station")


def pack(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if "/resources/bin/" in name else 0o644) << 16
            z.writestr(info, data)
    return buf.getvalue()


def local(files):
    """Saját addon: csak akkor töltjük fel, ha ez a verzió még nincs fent (javítás után emeld a verziót)."""
    xml = next(d for n, d in files.items() if n.count("/") == 1 and n.endswith("/addon.xml"))
    a = ET.fromstring(xml)
    if not published(a.get("id"), f'{a.get("id")}-{a.get("version")}.zip'):
        upload(a.get("id"), a.get("version"), pack(files))
    return a


def get(url):
    headers = {"User-Agent": "movie-station"}
    if url.startswith("https://api.github.com/") and os.environ.get("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=300).read()


def elementum():
    rel = json.loads(get("https://api.github.com/repos/elgatito/plugin.video.elementum/releases/latest"))
    aid, ver = "plugin.video.elementum", rel["tag_name"].lstrip("v")
    name = f"{aid}-{ver}{PLUS}.zip"
    if published(aid, name):
        data = get(f"{DATA}{aid}/{name}")
    else:
        files = {}
        for abi in ("android_arm", "android_arm64"):
            asset = next(a for a in rel["assets"] if a["name"] == f"{aid}-{ver}.{abi}.zip")
            raw = get(asset["browser_download_url"])
            assert asset["digest"] == "sha256:" + hashlib.sha256(raw).hexdigest(), "hibás ellenőrzőösszeg: " + asset["name"]
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                files.update({n: z.read(n) for n in z.namelist() if not n.endswith("/")})
        plus_elementum(files, ver)
        data = pack(files)
        upload(aid, ver + PLUS, data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        a = ET.fromstring(z.read(aid + "/addon.xml"))
    assert a.get("version") == ver + PLUS, "az addon.xml verziója nem egyezik a kiadással"
    return a


def burst():
    """Elementum Burst (keresőszolgáltatók): a hivatalos kiadás zipje változtatás nélkül; az Elementum függősége, így vele települ."""
    rel = json.loads(get("https://api.github.com/repos/elgatito/script.elementum.burst/releases/latest"))
    aid, ver = "script.elementum.burst", rel["tag_name"].lstrip("v")
    name = f"{aid}-{ver}{PLUS}.zip"
    if published(aid, name):
        data = get(f"{DATA}{aid}/{name}")
    else:
        src = f"{aid}-{ver}.zip"
        asset = next(a for a in rel["assets"] if a["name"] == src)
        raw = get(asset["browser_download_url"])
        assert asset["digest"] == "sha256:" + hashlib.sha256(raw).hexdigest(), "hibás ellenőrzőösszeg: " + src
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            files = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
        plus_burst(files, ver)
        data = pack(files)
        upload(aid, ver + PLUS, data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        a = ET.fromstring(z.read(aid + "/addon.xml"))
    assert a.get("version") == ver + PLUS, "az addon.xml verziója nem egyezik a kiadással"
    return a


def main():
    entries = []
    for aid in sorted(os.listdir("src")):
        files = {}
        for dp, _, names in os.walk(os.path.join("src", aid)):
            for n in names:
                if not n.startswith(".") and not n.endswith(".pyc"):
                    p = os.path.join(dp, n)
                    files[os.path.relpath(p, "src").replace(os.sep, "/")] = open(p, "rb").read()
        entries.append(local(files))
    entries.append(elementum())
    entries.append(burst())
    repo_files = {f"{REPO_ID}/addon.xml": REPO_XML.encode()}
    entries.append(local(repo_files))
    root = ET.Element("addons")
    root.extend(entries)
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    open("addons.xml", "wb").write(data)
    open("addons.xml.md5", "w").write(hashlib.md5(data).hexdigest())
    # a dátum miatt minden futásnak van commitja: a GitHub 60 nap mozdulatlanság után leállítaná az ütemezést
    open("last_check.txt", "w").write(datetime.date.today().isoformat() + "\n")
    for a in entries:
        print(a.get("id"), a.get("version"))


if __name__ == "__main__":
    main()
