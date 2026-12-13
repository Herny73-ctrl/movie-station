# -*- coding: utf-8 -*-
"""DumaTV (dumatv.hu) Kodi-addon.

A katalógus (videók, sorozatok, kategóriák) nyilvános; a lejátszáshoz belépés kell
(Bearer token). Csak urllib-et használ, hogy a TVision Python-futtatóján is menjen.
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin

API = 'https://api.dumatv.hu/1.0'
ADDON = xbmcaddon.Addon()
HANDLE = int(sys.argv[1]) if len(sys.argv) > 1 else -1
BASE = sys.argv[0] if sys.argv else 'plugin://plugin.video.dumatv/'
UA = 'Mozilla/5.0 (Kodi DumaTV addon)'
LOGO = 'https://dumatv.hu/icon_512.png'     # a DumaTV-logó: a saját képet nem adó mappák/videók ezt kapják


def art_dict(cover=''):
    """Plex-szerű plakátos megjelenéshez: ugyanaz a kép thumb/poster/landscape/fanart-ként."""
    img = cover or LOGO
    return {'thumb': img, 'icon': img, 'poster': img, 'landscape': img, 'fanart': cover or LOGO}


def log(msg):
    xbmc.log('[DumaTV] %s' % msg, xbmc.LOGINFO)


class ApiError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code


def api(path, params=None, data=None, auth=False):
    url = API + path
    if params:
        url += '?' + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    headers = {'User-Agent': UA, 'Accept': 'application/json'}
    body = None
    if data is not None:
        body = json.dumps(data).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    token = ADDON.getSetting('token')
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode('utf-8') or 'null')
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode('utf-8'))
            msg = j.get('message') or str(e)
        except Exception:
            msg = str(e)
        raise ApiError(e.code, msg)
    except urllib.error.URLError as e:
        raise ApiError(0, str(e.reason))


def url_for(**kw):
    return BASE + '?' + urllib.parse.urlencode(kw)


def logged_in():
    return bool(ADDON.getSetting('token'))


def notify(msg):
    xbmcgui.Dialog().notification('DumaTV', msg, xbmcgui.NOTIFICATION_INFO, 4000)


# ---------- belépés ----------

def _save_login(resp):
    user = (resp or {}).get('user') or {}
    token = user.get('token')
    if not token:
        raise ApiError(0, 'Nem érkezett token')
    ADDON.setSetting('token', token)
    ADDON.setSetting('user_name', user.get('email') or user.get('name') or '')
    notify('Sikeres belépés')


def login_password():
    email = ADDON.getSetting('email') or xbmcgui.Dialog().input('E-mail')
    password = ADDON.getSetting('password') or xbmcgui.Dialog().input(
        'Jelszó', option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if not email or not password:
        return
    try:
        _save_login(api('/auth/login', data={'email': email, 'password': password}))
    except ApiError as e:
        xbmcgui.Dialog().ok('DumaTV', 'Sikertelen belépés: %s' % e)


def login_device():
    try:
        info = api('/requesttvqrcode')
    except ApiError as e:
        xbmcgui.Dialog().ok('DumaTV', 'Hiba: %s' % e)
        return
    code = info.get('token', '')
    text = ('Nyisd meg a telefonodon vagy gépeden: [B]dumatv.hu/tvlogin[/B]\n'
            'és add meg ezt a kódot: [B]%s[/B]\n(vagy olvasd be a QR-kódot: %s)'
            % (code, info.get('url', '')))
    dlg = xbmcgui.DialogProgress()
    dlg.create('DumaTV – belépés TV-kóddal', text)
    start = time.time()
    try:
        # Monitor nélkül: a TVision Kodi-futtatóján plugin-futásnál az abortRequested() mindig igaz, a ciklus így soha nem kérdezett volna le
        while time.time() - start < 180 and not dlg.iscanceled():
            dlg.update(int((time.time() - start) / 1.8))
            time.sleep(5)
            try:
                resp = api('/checktvlogin', data={'tvLoginToken': code})
            except ApiError as e:
                if e.code == 401:      # még nem engedélyezték
                    continue
                log('checktvlogin: %s' % e)
                continue
            if resp and resp.get('user'):
                _save_login(resp)
                return
    finally:
        dlg.close()


def logout():
    ADDON.setSetting('token', '')
    ADDON.setSetting('user_name', '')
    notify('Kijelentkezve')
    xbmc.executebuiltin('Container.Refresh')


# ---------- listák ----------

def video_item(v):
    title = v.get('name') or ''
    if v.get('season') and v.get('episode'):
        title = '%sx%02d  %s' % (v['season'], v['episode'], title)
    li = xbmcgui.ListItem(label=title)
    li.setArt(art_dict(v.get('cover') or v.get('tagCover') or ''))
    info = {'title': v.get('name') or '', 'mediatype': 'episode' if v.get('episode') else 'video',
            'duration': int(v.get('length') or 0), 'plot': v.get('tagName') or '',
            'studio': v.get('producer') or '', 'aired': v.get('releaseDate') or '',
            'year': v.get('recordedAt') or 0}
    if v.get('performers'):
        info['cast'] = [p['name'] for p in v['performers']]
    if v.get('season'):
        info['season'] = int(v['season'])
    if v.get('episode'):
        info['episode'] = int(v['episode'])
    if v.get('tagName') and v.get('episode'):
        info['tvshowtitle'] = v['tagName']
    li.setInfo('video', info)
    li.setProperty('IsPlayable', 'true')
    pct = v.get('watchedPercentage') or 0
    if pct and not v.get('isFinished'):
        li.setProperty('ResumeTime', str(int((v.get('length') or 0) * pct / 100.0)))
        li.setProperty('TotalTime', str(v.get('length') or 0))
    return url_for(action='play', id=v['id']), li


def add_videos(videos):
    for v in videos:
        u, li = video_item(v)
        xbmcplugin.addDirectoryItem(HANDLE, u, li, False)


def add_folder(label, art='', **kw):
    li = xbmcgui.ListItem(label=label)
    li.setArt(art_dict(art))
    xbmcplugin.addDirectoryItem(HANDLE, url_for(**kw), li, True)


def root():
    add_folder('Legújabb videók', action='videos', sort='releaseDate', sortDir='DESC')
    if logged_in():
        add_folder('Folytatás', action='unfinished')
        add_folder('Kedvencek', action='favourites')
    for c in sorted(api('/tagcategories').get('tagCategories', []), key=lambda c: c.get('priority', 0)):
        if c.get('visible', True):
            add_folder(c['name'], action='category', id=c['id'])
    add_folder('Előadók', action='performers')
    add_folder('Keresés', action='search')
    if logged_in():
        add_folder('Kijelentkezés (%s)' % (ADDON.getSetting('user_name') or 'belépve'), action='logout')
    else:
        add_folder('Belépés TV-kóddal', action='login_device')
        add_folder('Belépés e-maillel', action='login_password')
    xbmcplugin.endOfDirectory(HANDLE)


def category(cat_id):
    tags = api('/tags', {'tagCategoryId': cat_id, 'limit': 200}).get('tags', [])
    for t in sorted(tags, key=lambda t: t.get('priority', 0)):
        add_folder(t['name'], art=t.get('cover') or '', action='tag', id=t['id'],
                   seasons=t.get('seasons') or 1)
    xbmcplugin.setContent(HANDLE, 'tvshows')
    xbmcplugin.endOfDirectory(HANDLE)


def tag(tag_id, seasons):
    seasons = int(seasons or 1)
    if seasons > 1:
        for s in range(1, seasons + 1):
            add_folder('%d. évad' % s, action='videos', tagId=tag_id, season=s,
                       sort='episode', sortDir='ASC')
        xbmcplugin.endOfDirectory(HANDLE)
    else:
        videos(tagId=tag_id, sort='episode', sortDir='ASC', limit=100)


def videos(**kw):
    size = int(ADDON.getSetting('page_size') or 50)
    offset = int(kw.pop('offset', 0) or 0)
    limit = int(kw.pop('limit', 0) or size)
    params = dict(kw, limit=limit, offset=offset)
    data = api('/videos', params)
    add_videos(data.get('videos', []))
    if offset + limit < data.get('total', 0):
        nxt = dict(kw, action='videos', offset=offset + limit, limit=limit)
        add_folder('Következő oldal »', **nxt)
    xbmcplugin.setContent(HANDLE, 'episodes')
    xbmcplugin.endOfDirectory(HANDLE)


def add_performers(tags):
    for t in tags:
        add_folder('[%s]' % t['name'].strip(), art=t.get('cover') or '', action='performer', id=t['id'])


def _performer_videos(perf_id):
    return api('/videos', {'tagId': perf_id, 'limit': 1000, 'sort': 'releaseDate', 'sortDir': 'DESC'}).get('videos', [])


def performer(perf_id):
    """Egy előadó videói műsoronként (sorozatonként) csoportosítva, mint a weben."""
    groups = {}
    for v in _performer_videos(perf_id):
        g = groups.setdefault(v.get('tagId'), {'name': v.get('tagName') or 'Egyéb',
                                              'prio': v.get('tagPriority') or 0, 'cover': '', 'n': 0})
        g['n'] += 1
        g['cover'] = g['cover'] or v.get('tagCover') or v.get('cover') or ''
    # a weben: előbb a prioritásos műsorok (1, 2, …), utána a többi névsorban
    order = sorted(groups.items(), key=lambda kv: (kv[1]['prio'] <= 0, kv[1]['prio'], kv[1]['name'].lower()))
    for tag_id, g in order:
        add_folder('%s (%d)' % (g['name'], g['n']), art=g['cover'], action='performer_group',
                   id=perf_id, tag=tag_id)
    xbmcplugin.setContent(HANDLE, 'tvshows')
    xbmcplugin.endOfDirectory(HANDLE)


def performer_group(perf_id, tag_id):
    vids = [v for v in _performer_videos(perf_id) if str(v.get('tagId')) == str(tag_id)]
    vids.sort(key=lambda v: (v.get('season') or 0, v.get('episode') or 0, v.get('releaseDate') or '', v.get('name') or ''))
    add_videos(vids)
    xbmcplugin.setContent(HANDLE, 'episodes')
    xbmcplugin.endOfDirectory(HANDLE)


def performers():
    data = api('/tags', {'tagTypeFilter': 'performer', 'limit': 1000, 'sort': 'name', 'sortDir': 'ASC'})
    add_performers(data.get('tags', []))
    xbmcplugin.endOfDirectory(HANDLE)


def search():
    q = xbmcgui.Dialog().input('Keresés (cím vagy előadó)')
    if not q:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return
    # előadók a lista elején, utána a cím szerinti találatok
    add_performers(api('/tags', {'tagTypeFilter': 'performer', 'search': q, 'limit': 20}).get('tags', []))
    add_videos(api('/videos', {'search': q, 'limit': 100}).get('videos', []))
    xbmcplugin.setContent(HANDLE, 'episodes')
    xbmcplugin.endOfDirectory(HANDLE)


def simple_list(path, key):
    data = api(path, {'limit': 100})
    if isinstance(data, dict):
        data = data.get(key) or next((x for x in data.values() if isinstance(x, list)), [])
    add_videos(data or [])
    xbmcplugin.setContent(HANDLE, 'episodes')
    xbmcplugin.endOfDirectory(HANDLE)


# ---------- lejátszás ----------

def play(video_id, live_id=None):
    if not logged_in():
        if xbmcgui.Dialog().yesno('DumaTV', 'A lejátszáshoz be kell lépni. Belépsz most TV-kóddal?'):
            login_device()
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    try:
        s = api('/videos/%s/stream_drm' % video_id, {'liveId': live_id}, auth=True)
    except ApiError as e:
        if e.code == 401:
            ADDON.setSetting('token', '')
            xbmcgui.Dialog().ok('DumaTV', 'A belépés lejárt, lépj be újra.')
        else:
            xbmcgui.Dialog().ok('DumaTV', 'Nem indítható a lejátszás: %s' % e)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    log('stream kulcsok: %s' % sorted((s or {}).keys()))
    hls, dash = s.get('hlsUrl'), s.get('dashUrl')
    use_dash = ADDON.getSettingBool('prefer_dash') and dash
    url = dash if use_dash else (hls or dash)
    if not url:
        xbmcgui.Dialog().ok('DumaTV', 'A szerver nem adott lejátszható linket.')
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    li = xbmcgui.ListItem(path=url)
    if ADDON.getSettingBool('use_adaptive'):
        li.setProperty('inputstream', 'inputstream.adaptive')
        li.setProperty('inputstream.adaptive.manifest_type', 'mpd' if use_dash else 'hls')
        li.setMimeType('application/dash+xml' if use_dash else 'application/vnd.apple.mpegurl')
        li.setContentLookup(False)
    xbmcplugin.setResolvedUrl(HANDLE, True, li)


def router(query):
    p = dict(urllib.parse.parse_qsl(query.lstrip('?')))
    a = p.pop('action', None)
    try:
        if a is None:
            root()
        elif a == 'category':
            category(p['id'])
        elif a == 'tag':
            tag(p['id'], p.get('seasons'))
        elif a == 'videos':
            videos(**p)
        elif a == 'search':
            search()
        elif a == 'performers':
            performers()
        elif a == 'performer':
            performer(p['id'])
        elif a == 'performer_group':
            performer_group(p['id'], p['tag'])
        elif a == 'unfinished':
            simple_list('/unfinishedvideos', 'videos')
        elif a == 'favourites':
            simple_list('/favouritevideos', 'videos')
        elif a == 'play':
            play(p['id'], p.get('liveId'))
        elif a == 'login_device':
            login_device()
            xbmc.executebuiltin('Container.Refresh')
        elif a == 'login_password':
            login_password()
            xbmc.executebuiltin('Container.Refresh')
        elif a == 'logout':
            logout()
    except ApiError as e:
        log('API hiba: %s %s' % (e.code, e))
        xbmcgui.Dialog().ok('DumaTV', 'Hiba: %s' % e)
        if HANDLE >= 0 and a != 'play':
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)


if __name__ == '__main__':
    router(sys.argv[2] if len(sys.argv) > 2 else '')
