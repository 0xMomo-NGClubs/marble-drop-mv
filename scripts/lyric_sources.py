#!/usr/bin/env python3
"""多平台找歌词，逐字歌词优先（做法参考 LDDC：https://github.com/chenmozhijin/LDDC）。

    python3 lyric_sources.py 歌名 [歌手] [--dur 秒] [-o 目录]      # 单独用：看各平台搜到了什么、存下原文

三个来源，同时搜（LDDC 还有 QQ 音乐，它的搜索接口现在不可用，没有接）：
  kg      酷狗      KRC 逐字歌词（异或 + zlib）
  ne      网易云    YRC 逐字歌词（eapi 接口，AES-ECB；没有 YRC 的歌退回逐行 LRC）
  lrclib  lrclib.net  逐行 LRC（断句带空格，适合往墙上写）

每个平台照 LDDC 的办法挑歌：按「歌手 歌名」搜（没结果再只搜歌名）→ 歌名相似度 × 0.5 + 歌手相似度 × 0.5 打分，
55 分以下不要 → 时长和音乐文件差不到 4 秒的优先。和 LDDC 不一样的地方：**时长对不上的不直接扔掉**——
用户手里的音频可能是加速版 / 剪辑版 / 现场版，所以每个平台最多拿两份（时长最接近的 + 歌名歌手最像的），
到底哪一份和这份音频合得来，由 lyrics.py 拿音频里的人声起音去判断（version_align.py）。

统一的返回格式（fetch_all 返回一个列表）：
  { src, ref, title, artist, album, dur, score, kind: 'word' | 'line' | 'text', ext, raw,
    lines: [ { t, e, text, words: [[t, e, 字]…] } ] }        # 时间单位：秒；作词作曲这类行已经去掉
"""
import argparse, base64, binascii, hashlib, html, json, random, re, secrets, string, subprocess, sys, time, urllib.parse, urllib.request, zlib
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hanzi import to_simplified

NAMES = {'kg': '酷狗', 'ne': '网易云', 'lrclib': 'lrclib'}
TOK = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]|[A-Za-z0-9À-ÿ']+")
_ROLE = (r'作?词|作?曲|编曲|编写|制作|监制|混音|录音|母带|和声|合声|和音|配唱|吉他|贝斯|鼓|键盘|钢琴|弦乐|乐队|乐手|出品|发行|统筹|企划|策划|营销|宣发|'
         r'封面|设计|演唱|原唱|翻唱|歌手|版权|工程|助理|工作室|OP|SP|ISRC|Lyric|Compos|Arrang|Produc|Written|Mix|Master|Vocal|Guitar|Bass|Drum|Piano|String|Publish|Record')
CREDIT = re.compile(rf'^\s*[^:：]{{0,14}}({_ROLE})[^:：]{{0,14}}[:：]', re.I)
NOTICE = re.compile(r'未经.{0,12}(许可|授权)|著作权|版权所有|不得翻唱|不得.{0,6}使用|仅供.{0,6}(试听|学习)')


# ------------------------------------------------------------------ 小工具

def http(url, data=None, headers=None, timeout=12):
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers or {}), timeout=timeout) as r:
        return r.read(), r


def clean_text(text):
    text = re.sub(r'[()（）【】\[\]]', ' ', text).replace('-', ' ').replace('—', ' ')
    return re.sub(r'\s+', ' ', text).strip()


def drop_credits(lines, title='', artist=''):
    """去掉作词作曲、版权声明这类行。开头那一串「xx：yy」不管认不认识都算（各平台把工作人员名单排在最前面），
    「歌名 - 歌手」那一行也去掉。"""
    out, head = [], True
    sq = lambda s: re.sub(r'\s+', '', s)
    for ln in lines:
        t = ln['text']
        if not t:
            continue
        if CREDIT.search(t) or NOTICE.search(t):
            continue
        if head and (re.match(r'^[^:：]{1,12}[:：]\s*\S', t) or (title and sq(title) in sq(t) and any(sq(a) in sq(t) for a in artist.split('/') if sq(a)))):
            continue
        head = False
        out.append(ln)
    return out


def _norm(s):
    s = s.strip().lower()
    for a, b in zip('（）：！？／＆［］【】', '():!?/&[][]'):
        s = s.replace(a, b)
    return re.sub(r'\s+', ' ', s)


def _ratio(a, b):
    return 1.0 if a == b else SequenceMatcher(lambda x: x == ' ', a, b).ratio()


def title_score(want, got):
    a, b = _norm(want), _norm(got)
    if a == b:
        return 100.0
    base = lambda t: re.sub(r'[(\[].*?[)\]]', '', t).split(' - ')[0].strip()
    tags = lambda t: sorted(x.strip() for x in re.findall(r'[(\[](.*?)[)\]]', t) if x.strip())
    s = _ratio(base(a), base(b)) * 100
    return s - (12 if tags(a) != tags(b) else 0)        # 「晴天 (Live)」对「晴天」：88 分


def artist_score(want, got):
    names = lambda s: [x for x in ({_norm(s), _norm(re.sub(r'[(（].*?[)）]', '', s))} | {_norm(x) for x in re.findall(r'[(（](.*?)[)）]', s)}) if x]
    ws = [w for w in re.split(r'[,，、/&;；]|\bfeat\.?|\bft\.?', want, flags=re.I) if w.strip()]
    gs = [n for g in got for n in names(g)]
    if not ws or not gs:
        return None
    return sum(max(_ratio(n, g) for n in names(w) for g in gs) for w in ws) / len(ws) * 100


def pick(metas, song, artist, dur, n=2):
    """照 LDDC 打分；返回最多 n 首：时长对得上的里分数最高的 + 不管时长分数最高的（版本可能不一致）。"""
    if not metas:
        return []
    simp = to_simplified('\n'.join([song, artist] + [m['title'] for m in metas] + ['/'.join(m['artists']) for m in metas]).replace('\r', ' ')).split('\n')
    if len(simp) == 2 + 2 * len(metas):
        song, artist = simp[0], simp[1]
        ts, ars = simp[2:2 + len(metas)], [s.split('/') for s in simp[2 + len(metas):]]
    else:
        ts, ars = [m['title'] for m in metas], [m['artists'] for m in metas]
    ok = []
    for m, t, ar in zip(metas, ts, ars):
        tsc = title_score(song, t)
        asc = artist_score(artist, ar) if artist else None
        sc = tsc if asc is None else tsc * 0.5 + asc * 0.5
        if tsc < 30:
            sc = max(0, sc - 35)
        m['score'], m['dd'] = round(sc, 1), abs(m['dur'] - dur) if dur else 0
        if sc > 55:
            ok.append(m)
    if not ok:
        return []
    key = lambda m: (m['score'], -m['dd'])
    near = [m for m in ok if m['dd'] <= 4]
    out = [max(near, key=key)] if near else []
    best = max(ok, key=key)
    if best not in out:
        out.append(best)
    return out[:n]


def _cand(src, m, kind, ext, raw, lines):
    lines = drop_credits([l for l in lines if l['text']], m.get('title', ''), '/'.join(m['artists']))
    return {'src': src, 'ref': f'{NAMES[src]} #{m["id"]}', 'title': m['title'], 'artist': '/'.join(m['artists']), 'album': m.get('album', ''),
            'dur': m['dur'], 'score': m.get('score', 0), 'kind': kind, 'ext': ext, 'raw': raw, 'lines': lines}


# ------------------------------------------------------------------ 解析

def parse_lrc(raw):
    """LRC / 纯文本 → [(t 或 None, text)]；去掉 [ar:] 这类标签、作词作曲行。空行保留（表示上一句结束 / 间奏）。"""
    out = []
    for ln in raw.splitlines():
        stamps = re.findall(r'\[(\d+):(\d+(?:[.:]\d+)?)\]', ln)
        text = re.sub(r'\[[^\]]*\]', '', ln)
        text = clean_text(re.sub(r'<\d+:\d+(?:\.\d+)?>', '', text))
        if CREDIT.search(text) or NOTICE.search(text) or re.match(r'^\[[a-z]+:', ln.strip(), re.I) and not stamps:
            continue
        if stamps:
            for m, s in stamps:
                out.append((int(m) * 60 + float(s.replace(':', '.')), text))
        elif text:
            out.append((None, text))
    if any(t is not None for t, _ in out):
        out = sorted([o for o in out if o[0] is not None], key=lambda o: o[0])
    return out


def lrc_lines(parsed, dur=None):
    """parse_lrc 的结果 → 统一格式的行（e = 下一个时间戳，空行也算）。"""
    out = []
    for i, (t, text) in enumerate(parsed):
        if not text:
            continue
        nxt = next((p[0] for p in parsed[i + 1:] if p[0] is not None and (t is None or p[0] > t)), None)
        e = None if t is None else min(nxt if nxt is not None else t + 12, t + 15, dur or 1e9)
        out.append({'t': t, 'e': e, 'text': text, 'words': []})
    return out


def _word_line(t0, d, words):
    """words = [(起点毫秒, 时长毫秒, 文字)]（绝对时间）"""
    ws = [[a / 1000, (a + b) / 1000, s] for a, b, s in words if s and s != '\r']
    return {'t': t0 / 1000, 'e': (t0 + d) / 1000, 'text': clean_text(''.join(w[2] for w in ws)), 'words': ws}


def parse_krc(text):
    out = []
    for ln in text.splitlines():
        lm = re.match(r'^\[(\d+),(\d+)\](.*)$', ln.strip())
        if lm:
            t0 = int(lm[1])
            ws = [(t0 + int(a), int(b), s) for a, b, s in re.findall(r'<(\d+),(\d+),\d+>((?:.(?!\d+,\d+,\d+>))*)', lm[3])]
            out.append(_word_line(t0, int(lm[2]), ws))
    return 'word', out


def parse_yrc(text):
    out = []
    for ln in text.splitlines():
        lm = re.match(r'^\[(\d+),(\d+)\](.*)$', ln.strip())      # {"t":0,"c":[…]} 这种 JSON 行是作词作曲，跳过
        if lm:
            ws = [(int(a), int(b), s) for a, b, s in re.findall(r'\((\d+),(\d+),\d+\)((?:.(?!\d+,\d+,\d+\)))*)', lm[3])]
            out.append(_word_line(int(lm[1]), int(lm[2]), ws))
    return 'word', out


def word_tokens(line):
    """一行逐字歌词 → [(t, e, 单位)]：汉字 / 假名一个字一个单位，拉丁字母按单词；一个时间块里有好几个字就平均分。"""
    out = []
    for a, b, s in line['words']:
        ts = TOK.findall(s)
        for k, tok in enumerate(ts):
            out.append((a + (b - a) * k / len(ts), a + (b - a) * (k + 1) / len(ts), tok))
    return out


# ------------------------------------------------------------------ lrclib

def src_lrclib(song, artist, dur, pick_id=None, log=print):
    ua = {'User-Agent': 'ball-drop-video/1.0 (personal use)'}
    get = lambda u: json.loads(http(u, headers=ua, timeout=25)[0].decode('utf-8', 'replace'))
    if pick_id:
        res = [get(f'https://lrclib.net/api/get/{pick_id}')]
    else:
        res = []
        for q in ({'track_name': song, 'artist_name': artist}, {'q': f'{song} {artist}'.strip()}):
            res = get('https://lrclib.net/api/search?' + urllib.parse.urlencode({k: v for k, v in q.items() if v}))
            res = [r for r in res if (r.get('syncedLyrics') or r.get('plainLyrics')) and not r.get('instrumental')]
            if res:
                break
    if not res:
        return []
    # 带时间轴的优先，其次时长最接近
    best = min(res, key=lambda r: (0 if r.get('syncedLyrics') else 1000) + abs((r.get('duration') or 0) - dur))
    raw = best.get('syncedLyrics') or best.get('plainLyrics')
    p = parse_lrc(raw)
    m = {'id': best['id'], 'title': best.get('trackName') or song, 'artists': [best.get('artistName') or ''], 'album': best.get('albumName') or '', 'dur': best.get('duration') or 0, 'score': 100}
    log(f'  lrclib：{m["title"]} — {m["artists"][0]}（{m["album"]}，{m["dur"]:.0f}s，#{m["id"]}，共 {len(res)} 个版本）')
    return [_cand('lrclib', m, 'line' if any(t is not None for t, _ in p) else 'text', 'lrc', raw, lrc_lines(p, dur))]


# ------------------------------------------------------------------ 酷狗

KRC_KEY = b'@Gaw^2tGQ61-\xce\xd2ni'
KG_SALT = 'LnT6xpN3khm36zse0QzvmgTZ3waWdRSA'


def src_kg(song, artist, dur, log=print):
    def req(url, params, module, headers=None):
        mid = hashlib.md5(str(int(time.time() * 1000)).encode()).hexdigest()
        h = {'User-Agent': f'Android14-1070-11070-201-0-{module}-wifi', 'KG-Rec': '1', 'KG-RC': '1', 'KG-CLIENTTIMEMS': str(int(time.time() * 1000)), 'mid': mid, **(headers or {})}
        if module == 'Lyric':
            params = {'appid': '3116', 'clientver': '11070', **params}
        else:
            params = {'userid': '0', 'appid': '3116', 'token': '', 'clienttime': int(time.time()), 'iscorrection': '1', 'uuid': '-', 'mid': mid, 'dfid': '-',
                      'clientver': '11070', 'platform': 'AndroidFilter', **params}
        params['signature'] = hashlib.md5((KG_SALT + ''.join(f'{k}={v}' for k, v in sorted(params.items())) + KG_SALT).encode()).hexdigest()
        d = json.loads(http(url + '?' + urllib.parse.urlencode(params), headers=h)[0])
        if d.get('error_code', 0) not in (0, 200):
            raise RuntimeError(f'错误码 {d.get("error_code")} {d.get("error_msg", "")}')
        return d

    chosen = []
    for kw in ([f'{artist} - {song}'] if artist else []) + [song]:
        d = req('http://complexsearch.kugou.com/v2/search/song', {'sorttype': '0', 'keyword': kw, 'pagesize': 20, 'page': 1}, 'SearchSong', {'x-router': 'complexsearch.kugou.com'})
        metas = [{'id': i['ID'], 'hash': i['FileHash'], 'title': i['SongName'], 'artists': [s['name'] for s in i['Singers'] if s['name']], 'album': i.get('AlbumName') or '', 'dur': i['Duration']}
                 for i in (d['data'].get('lists') or []) if (i.get('trans_param') or {}).get('language') not in ('伴奏', '纯音乐')]
        chosen = pick(metas, song, artist, dur)
        if chosen:
            break
    # 酷狗一首歌有好几份用户上传的 KRC，敲得有好有坏：每首歌最多拿 3 份不一样的，再加上按「歌手 - 歌名 + 时长」直接搜歌词库的结果，
    # 哪一份和这份音频合得来由 lyrics.py 去判断
    out, seen = [], set()

    def grab(m, c, tag):
        r = req('http://lyrics.kugou.com/download', {'accesskey': c['accesskey'], 'charset': 'utf8', 'client': 'mobi', 'fmt': 'krc', 'id': c['id'], 'ver': '1'}, 'Lyric')
        data = base64.b64decode(r['content'])
        m = {**m, 'id': f'{m["id"]}/{c["id"]}'}
        if r.get('contenttype') == 2:       # 这一份只有纯文本歌词
            if tag:
                return
            raw = data.decode('utf-8', 'replace')
            p = parse_lrc(raw)
            kind, ext, lines = ('line' if any(t is not None for t, _ in p) else 'text'), 'lrc', lrc_lines(p)
        else:
            raw = zlib.decompress(bytes(b ^ KRC_KEY[i % 16] for i, b in enumerate(data[4:]))).decode('utf-8', 'replace')
            (kind, lines), ext = parse_krc(raw), 'krc'
        sig = json.dumps([[l['t'], l['words']] for l in lines], ensure_ascii=False)
        if sig not in seen and lines:
            seen.add(sig)
            out.append(_cand('kg', m, kind, ext, raw, lines))

    for m in chosen:
        cs = req('https://lyrics.kugou.com/v1/search', {'album_audio_id': m['id'], 'duration': m['dur'] * 1000, 'hash': m['hash'],
                                                        'keyword': f'{"、".join(m["artists"])} - {m["title"]}', 'lrctxt': '1', 'man': 'yes'}, 'Lyric').get('candidates') or []
        n0 = len(out)
        for c in cs[:6]:
            if len(out) - n0 >= 3:
                break
            try:
                grab(m, c, len(out) > n0)
            except Exception:
                pass
    if chosen and dur:
        try:
            m = chosen[0]
            q = urllib.parse.urlencode({'ver': 1, 'man': 'yes', 'client': 'mobi', 'keyword': f'{artist} - {song}' if artist else song, 'duration': int(dur * 1000), 'hash': ''})
            cs = json.loads(http('https://krcs.kugou.com/search?' + q, headers={'User-Agent': 'Mozilla/5.0'})[0]).get('candidates') or []
            cs = sorted((c for c in cs if abs(c.get('duration', 0) / 1000 - dur) < 4), key=lambda c: abs(c['duration'] / 1000 - dur) - c.get('score', 0) / 1000)
            n0 = len(out)
            for c in cs[:4]:
                if len(out) - n0 >= 2:
                    break
                grab({**m, 'dur': c['duration'] / 1000}, c, True)
        except Exception:
            pass
    return out


# ------------------------------------------------------------------ 网易云

NE_KEY = b'e82ckenh8dichen8'
NE_DEVICES = ['85530C2D7F213CEB2D6BABCEE91C19CDC1ABE562C6B92B2C3F0C', '606E155DC61301B1C6D4D35D7B7B60F8B7959BE3C35C18124F85', '8502932B4355A674F0038D2489919507C186E8BC39156710106C',
              '6AF79C72C653FDBFA917D44B004BD315C470780029F06450583F', '980808E8744653D2DF6CACE7B89B2D8BA9CCBA6A48020F4BC15D', 'D3AE2BD7B7C2F7FF617DDD80D6EB551191585EE788FCB63D7C96',
              '2D38B34D961BF9F8B1D4B8A53A7491D849276B2C13EA18B9CD19', 'A0760988FF3358DE0A45FCDE522F2BBF71CB2FC89C5BF008750D', '6284962FC18AC0E9C69CA2D1B2F42ABF299FE8331DC113F392B9',
              'E22346CDD1A471D5823688D4E6C1D7B1CF86A7B9310410A3C139', '1B9827C26304A65B79AFDAC0F4C11619D6677B98D70C4082F44F', '711CA28B9221062F86A9CBD7BA3FAD2FFBCE10A0957F0B772FE2']


_SBOX = None


def _aes_tables():
    """AES 的 S 盒和它的逆（现算，省得贴 512 个数）。"""
    global _SBOX
    if _SBOX is None:
        p = q = 1
        sb = [0] * 256
        while True:
            p = p ^ ((p << 1) & 0xff) ^ (0x1b if p & 0x80 else 0)       # p × 3
            q ^= q << 1; q ^= q << 2; q ^= q << 4; q &= 0xff             # q ÷ 3
            if q & 0x80:
                q ^= 0x09
            x = q ^ (q << 1 | q >> 7) & 0xff ^ (q << 2 | q >> 6) & 0xff ^ (q << 3 | q >> 5) & 0xff ^ (q << 4 | q >> 4) & 0xff
            sb[p] = (x ^ 0x63) & 0xff
            if p == 1:
                break
        sb[0] = 0x63
        inv = [0] * 256
        for i, v in enumerate(sb):
            inv[v] = i
        _SBOX = (sb, inv)
    return _SBOX


def _aes(data, key, dec=False):
    """AES-128-ECB + PKCS7，纯 Python（网易云的接口要用；数据只有几 KB，慢一点无所谓），不依赖 cryptography 或 openssl。"""
    sb, inv = _aes_tables()
    xt = lambda a: ((a << 1) ^ 0x1b) & 0xff if a & 0x80 else a << 1

    def mul(a, b):
        r = 0
        while b:
            if b & 1:
                r ^= a
            a, b = xt(a), b >> 1
        return r

    w = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rc = 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = [sb[t[1]] ^ rc, sb[t[2]], sb[t[3]], sb[t[0]]]
            rc = xt(rc)
        w.append([a ^ b for a, b in zip(w[i - 4], t)])
    rk = [sum(w[r * 4:r * 4 + 4], []) for r in range(11)]
    SH = [0, 5, 10, 15, 4, 9, 14, 3, 8, 13, 2, 7, 12, 1, 6, 11]
    ISH = [SH.index(i) for i in range(16)]

    def enc(b):
        s = [x ^ k for x, k in zip(b, rk[0])]
        for r in range(1, 11):
            s = [sb[s[SH[i]]] for i in range(16)]
            if r < 10:
                o = []
                for c in range(0, 16, 4):
                    a = s[c:c + 4]
                    o += [xt(a[0]) ^ xt(a[1]) ^ a[1] ^ a[2] ^ a[3], a[0] ^ xt(a[1]) ^ xt(a[2]) ^ a[2] ^ a[3],
                          a[0] ^ a[1] ^ xt(a[2]) ^ xt(a[3]) ^ a[3], xt(a[0]) ^ a[0] ^ a[1] ^ a[2] ^ xt(a[3])]
                s = o
            s = [x ^ k for x, k in zip(s, rk[r])]
        return bytes(s)

    def decb(b):
        s = [x ^ k for x, k in zip(b, rk[10])]
        for r in range(9, -1, -1):
            s = [inv[s[ISH[i]]] for i in range(16)]
            s = [x ^ k for x, k in zip(s, rk[r])]
            if r > 0:
                o = []
                for c in range(0, 16, 4):
                    a = s[c:c + 4]
                    o += [mul(a[0], 14) ^ mul(a[1], 11) ^ mul(a[2], 13) ^ mul(a[3], 9), mul(a[0], 9) ^ mul(a[1], 14) ^ mul(a[2], 11) ^ mul(a[3], 13),
                          mul(a[0], 13) ^ mul(a[1], 9) ^ mul(a[2], 14) ^ mul(a[3], 11), mul(a[0], 11) ^ mul(a[1], 13) ^ mul(a[2], 9) ^ mul(a[3], 14)]
                s = o
        return bytes(s)

    if dec:
        out = b''.join(decb(data[i:i + 16]) for i in range(0, len(data) - len(data) % 16, 16))
        return out[:-out[-1]] if out and 1 <= out[-1] <= 16 else out
    pad = 16 - len(data) % 16
    data = data + bytes([pad]) * pad
    return b''.join(enc(data[i:i + 16]) for i in range(0, len(data), 16))


def src_ne(song, artist, dur, log=print):
    dev = random.choice(NE_DEVICES)
    mac = ':'.join(f'{secrets.randbelow(255):02X}' for _ in range(6))
    ck = {'os': 'pc', 'deviceId': dev, 'osver': f'Microsoft-Windows-10--build-{random.randint(200, 300)}00-64bit',
          'clientSign': f'{mac}@@@{"".join(secrets.choice(string.ascii_uppercase) for _ in range(8))}@@@@@@{secrets.token_hex(32)}',
          'channel': 'netease', 'mode': 'MSI MAG B550 TOMAHAWK', 'appver': '3.1.3.203419'}

    def post(path, params):
        params = {**params, 'e_r': True, 'header': json.dumps({k: ck[k] for k in ('clientSign', 'os', 'appver', 'deviceId')} | {'requestId': 0, 'osver': ck['osver']}, ensure_ascii=False, separators=(',', ':'))}
        api = path.replace('eapi', 'api').encode()
        pb = json.dumps(params, separators=(',', ':')).encode()
        sign = hashlib.md5(b'nobody' + api + b'use' + pb + b'md5forencrypt').hexdigest().encode()
        body = b'params=' + binascii.hexlify(_aes(api + b'-36cd479b6b5-' + pb + b'-36cd479b6b5-' + sign, NE_KEY)).upper()
        h = {'accept': '*/*', 'content-type': 'application/x-www-form-urlencoded', 'cookie': '; '.join(f'{k}={v}' for k, v in ck.items()),
             'mconfig-info': '{"IuRPVVmc3WWul9fT":{"version":733184,"appver":"3.1.3.203419"}}', 'origin': 'orpheus://orpheus',
             'user-agent': 'Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) Safari/537.36 Chrome/91.0.4472.164 NeteaseMusicDesktop/3.1.3.203419'}
        data, r = http('https://interface.music.163.com' + path, body, h)
        return json.loads(_aes(data, NE_KEY, True)), r

    # 游客登录（拿 cookie；失败也能搜，只是容易被限流）
    xk = '3go8&$8*3*3h0k(2)2'
    x = ''.join(chr(ord(c) ^ ord(xk[i % len(xk)])) for i, c in enumerate(dev))
    user = base64.b64encode(f'{dev} {base64.b64encode(hashlib.md5(x.encode()).digest()).decode()}'.encode()).decode()
    try:
        _, r = post('/eapi/register/anonimous', {'username': user})
        got = dict(h.split(';')[0].split('=', 1) for h in (r.headers.get_all('Set-Cookie') or []) if '=' in h.split(';')[0])
        ck.update({'WEVNSM': '1.0.0', **{k: got[k] for k in ('NMTID', 'MUSIC_A', '__csrf') if got.get(k)}})
    except Exception:
        pass
    chosen = []
    for kw in ([f'{artist} {song}'] if artist else []) + [song]:
        d, _ = post('/eapi/search/song/list/page', {'limit': '20', 'offset': '0', 'keyword': kw, 'scene': 'NORMAL', 'needCorrect': 'true'})
        res = [s['baseInfo']['simpleSongData'] for s in (d.get('data') or {}).get('resources') or []]
        metas = [{'id': s['id'], 'title': s['name'], 'artists': [a['name'] for a in s['ar'] if a['name']], 'album': (s.get('al') or {}).get('name') or '', 'dur': s['dt'] / 1000} for s in res]
        chosen = pick(metas, song, artist, dur)
        if chosen:
            break
    out = []
    for m in chosen:
        d, _ = post('/eapi/song/lyric/v1', {'id': int(m['id']), 'lv': '-1', 'tv': '-1', 'rv': '-1', 'yv': '-1'})
        yrc, lrc = (d.get('yrc') or {}).get('lyric') or '', (d.get('lrc') or {}).get('lyric') or ''
        if yrc.strip():
            kind, lines = parse_yrc(yrc)
            out.append(_cand('ne', m, kind, 'yrc', yrc, lines))
        elif lrc.strip():
            p = parse_lrc(lrc)
            out.append(_cand('ne', m, 'line' if any(t is not None for t, _ in p) else 'text', 'lrc', lrc, lrc_lines(p, m['dur'])))
    return out


# ------------------------------------------------------------------ 一起搜

SOURCES = {'lrclib': src_lrclib, 'kg': src_kg, 'ne': src_ne}


def fetch_all(song, artist, dur, sources=('lrclib', 'kg', 'ne'), lrclib_id=None, log=print):
    """三个来源同时搜。返回候选列表（顺序：lrclib、酷狗、网易云；内容完全一样的只留一份）。"""
    def one(s):
        err = ''
        for attempt in range(2):        # 网络抖一下就超时的情况不少，失败了隔一秒再试一次
            try:
                return SOURCES[s](song, artist, dur, **({'pick_id': lrclib_id} if s == 'lrclib' and lrclib_id else {}), log=lambda *a: None), ''
            except Exception as e:
                err = f'{type(e).__name__}: {e}'[:80]
                time.sleep(1)
        return [], err

    with ThreadPoolExecutor(len(sources)) as ex:
        res = list(ex.map(one, sources))
    out, seen = [], {}
    for s, (cs, err) in zip(sources, res):
        if err:
            log(f'  {NAMES[s]}：没拿到（{err}）')
        elif not cs:
            log(f'  {NAMES[s]}：没有搜到对得上的歌')
        for c in cs:
            if not c['lines']:
                continue
            n = sum(len(word_tokens(l)) for l in c['lines']) if c['kind'] == 'word' else 0
            sig = hashlib.md5(json.dumps([[l['t'], l['text'], l['words']] for l in c['lines']], ensure_ascii=False).encode()).hexdigest()
            what = {'word': f'逐字，{len(c["lines"])} 句 {n} 个字', 'line': f'逐行，{len(c["lines"])} 句', 'text': f'纯文本，{len(c["lines"])} 句'}[c['kind']]
            dd = f'，时长差 {abs(c["dur"] - dur):.0f}s' if dur and c['dur'] and abs(c['dur'] - dur) > 4 else ''
            if sig in seen:
                log(f'  {c["ref"]}：{c["title"]} — {c["artist"]}（{what}；内容和 {seen[sig]} 一样，不重复用）')
                continue
            seen[sig] = c['ref']
            log(f'  {c["ref"]}：{c["title"]} — {c["artist"]}（{c["album"] or "?"}，{c["dur"]:.0f}s{dd}；{what}）')
            out.append(c)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('song')
    ap.add_argument('artist', nargs='?', default='')
    ap.add_argument('--dur', type=float, default=0, help='音乐文件的时长（秒），用来挑版本')
    ap.add_argument('-o', '--out', default='', help='把各平台的歌词原文存到这个目录')
    a = ap.parse_args()
    print(f'搜歌词：{a.song} — {a.artist or "?"}')
    cs = fetch_all(a.song, a.artist, a.dur)
    for c in cs:
        print(f'\n== {c["ref"]}（{c["kind"]}）')
        for l in c['lines'][:6]:
            print(f'  {l["t"] if l["t"] is None else round(l["t"], 2)}  {l["text"]}' + (f'   ← {" ".join(f"{w[2]}@{w[0]:.2f}" for w in l["words"][:6])}…' if l['words'] else ''))
        if a.out:
            p = Path(a.out) / f'{c["src"]}_{c["ref"].split("#")[-1]}.{c["ext"]}'
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(c['raw'])
            print(f'  → {p}')
    if not cs:
        sys.exit('三个来源都没搜到')


if __name__ == '__main__':
    main()
