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
    name = f"{aid}-{ver}.zip"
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
        data = pack(files)
        upload(aid, ver, data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        a = ET.fromstring(z.read(aid + "/addon.xml"))
    assert a.get("version") == ver, "az addon.xml verziója nem egyezik a kiadással"
    return a


def burst():
    """Elementum Burst (keresőszolgáltatók): a hivatalos kiadás zipje változtatás nélkül; az Elementum függősége, így vele települ."""
    rel = json.loads(get("https://api.github.com/repos/elgatito/script.elementum.burst/releases/latest"))
    aid, ver = "script.elementum.burst", rel["tag_name"].lstrip("v")
    name = f"{aid}-{ver}.zip"
    if published(aid, name):
        data = get(f"{DATA}{aid}/{name}")
    else:
        asset = next(a for a in rel["assets"] if a["name"] == name)
        data = get(asset["browser_download_url"])
        assert asset["digest"] == "sha256:" + hashlib.sha256(data).hexdigest(), "hibás ellenőrzőösszeg: " + name
        upload(aid, ver, data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        a = ET.fromstring(z.read(aid + "/addon.xml"))
    assert a.get("version") == ver, "az addon.xml verziója nem egyezik a kiadással"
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
