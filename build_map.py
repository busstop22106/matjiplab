#!/usr/bin/env python3
"""Build the map app from comment_places.json + show_places.json (or places_sbiz.jsonl).

Usage:
  python3 build_map.py index.html --naver-key KEY            # runtime fetch (lightweight)
  python3 build_map.py map.html --inline --naver-key KEY     # single-file offline HTML
"""
import base64, json, sys, collections, pathlib, html as htmlmod, re, urllib.request, math, os

ROOT = pathlib.Path(__file__).parent
out = None
min_authors = 3
min_authors_set = False
note = ''
note_set = False
naver_key = (os.environ.get('NAVER_MAP_KEY') or os.environ.get('NAVER_MAP_CLIENT_ID') or '').strip()
from_html = None
sync_index = False
inline_data = False
args = sys.argv[1:]
i = 0
while i < len(args):
    a = args[i]
    if a == '--min-authors':
        min_authors = int(args[i+1]); min_authors_set = True; i += 2
    elif a == '--note':
        note = args[i+1]; note_set = True; i += 2
    elif a == '--naver-key':
        naver_key = args[i+1].strip(); i += 2
    elif a == '--from-html':
        from_html = pathlib.Path(args[i+1]); i += 2
    elif a == '--sync-index':
        sync_index = True; i += 1
    elif a == '--inline':
        inline_data = True; i += 1
    elif not a.startswith('--') and out is None:
        out = pathlib.Path(a); i += 1
    else:
        raise SystemExit(f'Unknown argument: {a}')

if out is None:
    out = ROOT / 'map.html'
if from_html is None:
    from_html = ROOT / 'map.html' if (ROOT / 'map.html').exists() else ROOT / 'index.html'

fallback_html = None
def get_fallback_html():
    global fallback_html
    if fallback_html is None:
        if not from_html.exists():
            raise SystemExit(f'Fallback HTML not found: {from_html}')
        fallback_html = from_html.read_text(encoding='utf-8')
    return fallback_html

def js_json(obj):
    # Escape </ so comment text can never break out of the inline <script>.
    return json.dumps(obj, ensure_ascii=False).replace('</', '<\\/')

def extract_js_const(html_text, name):
    m = re.search(rf'const {re.escape(name)}=([^\r\n]+);', html_text)
    if not m:
        raise SystemExit(f'Could not extract {name} from {from_html}')
    return json.loads(m.group(1))

sbiz_path = ROOT / 'data' / 'places_sbiz.jsonl'
comment_json_path = ROOT / 'data' / 'comment_places.json'
show_json_path = ROOT / 'data' / 'show_places.json'

if sbiz_path.exists():
    rows = [json.loads(l) for l in open(sbiz_path, encoding='utf-8')]

    # Manual review overrides (data/review_overrides.json): human-verified
    # decisions for review/unmatched candidates the matcher could not settle.
    # Each entry: {"name", "region", "decision": "approve"|"reject"|"hold",
    #              "sbiz": {...store snapshot...} (approve only), "reason"}.
    # Approving replaces the row's sbiz/status so it joins the map (and merges
    # with any existing matched group sharing the same bizesId). Re-running the
    # matcher does not lose these decisions; they re-apply on every build.
    overrides_path = ROOT / 'data' / 'review_overrides.json'
    if overrides_path.exists():
        overrides = json.loads(overrides_path.read_text(encoding='utf-8'))
        by_key = {(r['name'], r['region']): r for r in rows}
        applied = 0
        for o in overrides.get('decisions', []):
            row = by_key.get((o['name'], o['region']))
            if row is None:
                print(f"override target not found: {o['name']} ({o['region']})")
                continue
            if o['decision'] == 'approve' and o.get('sbiz'):
                row['sbiz'] = o['sbiz']
                row['status'] = 'matched'
                row['match_score'] = 1.0
                # Cache 상호 is sometimes a 법인명 (주나장, 밀선생 등) that users
                # would not recognize; display_name keeps the known store name.
                if o.get('display_name'):
                    row['_display_name'] = o['display_name']
                applied += 1
        print(f'review overrides applied: {applied} approved')

    matched = [r for r in rows if r.get('status') == 'matched' and r.get('sbiz')]
    by = collections.defaultdict(list)
    for r in matched:
        by[r['sbiz']['bizesId']].append(r)

    places = []
    for bid, group in by.items():
        authors = sum(g['unique_authors'] for g in group)
        if authors < min_authors:
            continue
        g0 = max(group, key=lambda g: g['unique_authors'])
        s = g0['sbiz']
        menus, quotes = [], []
        for g in sorted(group, key=lambda x: -x['unique_authors']):
            for m in g.get('menus', []):
                if m and m not in menus: menus.append(m)
            for q in g.get('quotes', []):
                if q and q not in quotes: quotes.append(q)
        display = next((g['_display_name'] for g in sorted(group, key=lambda x: -x['unique_authors'])
                        if g.get('_display_name')), None)
        places.append({
            'name': display or (s['bizesNm'] + (f" {s['brchNm']}" if s.get('brchNm') else '')),
            'aliases': sorted({g['name'] for g in group if g['name'] != s['bizesNm']}),
            'authors': authors,
            'mentions': sum(g['mentions'] for g in group),
            'negative': sum(g['negative'] for g in group),
            'menus': menus[:4],
            'quotes': quotes[:3],
            'category': s.get('indsSclsNm') or s.get('indsMclsNm') or '',
            'sido': s['ctprvnNm'], 'sigungu': s['signguNm'],
            'dong': ' '.join(x for x in dict.fromkeys(
                [s.get('adongNm') or '', s.get('ldongNm') or '']) if x),
            'address': s['rdnmAdr'] or s['lnoAdr'],
            'lat': s['lat'], 'lon': s['lon'],
        })
    places.sort(key=lambda p: -p['authors'])
    for i, p in enumerate(places):
        p['rank'] = i + 1
    meta_obj = {'minAuthors': min_authors, 'note': note, 'total': len(places)}
    menu_counts = collections.Counter(m for p in places for m in p['menus'])
    popular = [m for m, _ in menu_counts.most_common(10)]
    comment_payload = {'meta': meta_obj, 'popular': popular, 'places': places}
    comment_json_path.parent.mkdir(parents=True, exist_ok=True)
    comment_json_path.write_text(json.dumps(comment_payload, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
elif comment_json_path.exists():
    comment_payload = json.loads(comment_json_path.read_text(encoding='utf-8'))
    places = comment_payload['places']
    prev_meta = comment_payload.get('meta', {})
    popular = comment_payload.get('popular', [])
    if min_authors_set:
        places = [p for p in places if p['authors'] >= min_authors]
        for idx, p in enumerate(places):
            p['rank'] = idx + 1
    else:
        min_authors = prev_meta.get('minAuthors', min_authors)
    if not note_set:
        note = prev_meta.get('note', '')
    meta_obj = {'minAuthors': min_authors, 'note': note, 'total': len(places)}
    comment_payload = {'meta': meta_obj, 'popular': popular, 'places': places}
    print(f'loaded {len(places)} comment places from {comment_json_path}')
else:
    src_html = get_fallback_html()
    places = extract_js_const(src_html, 'PLACES')
    if places is None:
        raise SystemExit('Neither data/comment_places.json nor inline PLACES found')
    prev_meta = extract_js_const(src_html, 'META')
    popular = extract_js_const(src_html, 'POPULAR')
    if min_authors_set:
        places = [p for p in places if p['authors'] >= min_authors]
        for idx, p in enumerate(places):
            p['rank'] = idx + 1
    else:
        min_authors = prev_meta.get('minAuthors', min_authors)
    if not note_set:
        note = prev_meta.get('note', '')
    meta_obj = {'minAuthors': min_authors, 'note': note, 'total': len(places)}
    comment_payload = {'meta': meta_obj, 'popular': popular, 'places': places}
    print(f'loaded {len(places)} places from {from_html}')

if show_json_path.exists():
    show_payload = json.loads(show_json_path.read_text(encoding='utf-8'))
    print(f"loaded {len(show_payload.get('places', []))} show entries from {show_json_path}")
else:
    show_payload = {'meta': {'episodesCovered': 0, 'winners': 0, 'featured': 0, 'mapped': 0}, 'places': []}

sido_counts = collections.Counter(p['sido'] for p in places)
data = js_json(places)
sidos = js_json([{'name': k, 'count': v} for k, v in sido_counts.most_common()])
meta = js_json(meta_obj)

# Region options + note are baked into the HTML at build time so they are
# visible even if JS fails to initialize (e.g. in-app webview quirks).
sido_options = f'<option value="">전국 ({len(places)})</option>' + ''.join(
    f'<option value="{htmlmod.escape(k, quote=True)}">{htmlmod.escape(k)} ({v})</option>'
    for k, v in sido_counts.most_common())
note_html = (f'<span class="note" id="note">{htmlmod.escape(note)}</span>' if note
             else '<span class="note" id="note" hidden></span>')

# Leaflet + markercluster are inlined into the HTML: no CDN dependency.
# (In-app webviews may block/slow third-party CDN scripts, which previously
# killed the whole page init.) Assets are cached in vendor/ and downloaded
# once if missing.
VENDOR = {
    'leaflet.js': 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.js',
    'leaflet.css': 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.css',
    'markercluster.js': 'https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js',
    'MarkerCluster.css': 'https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css',
    'MarkerCluster.Default.css': 'https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css',
}
vendor_text = {}
for fname, url in VENDOR.items():
    fpath = ROOT / 'vendor' / fname
    if not fpath.exists():
        fpath.parent.mkdir(parents=True, exist_ok=True)
        print(f'downloading {url}')
        urllib.request.urlretrieve(url, fpath)
    vendor_text[fname] = fpath.read_text(encoding='utf-8')
# Leaflet CSS references sprite images we don't use (divIcon markers, no
# layers control); drop those url()s so nothing 404s.
leaflet_css = re.sub(r'url\(images/[^)]+\)', 'none', vendor_text['leaflet.css'])

# --- Korean admin-boundary vector background, inlined ---------------------
# Map tiles need network and may be blocked when the file is opened inside
# an in-app webview (grey background, markers only). So simplified 시도 +
# 시군구 boundaries (통계청 2018, via the public southkorea-maps GeoJSON)
# are baked into the page as a fallback background under the tile layer:
# tiles cover it when they load, boundaries show through when they don't.
# Rings are delta-encoded integers (coord * 10000) to keep the file small:
# prov tol ~150m, muni tol ~300m. The compact result is cached in
# vendor/kr-boundaries.json; delete it to re-download + re-simplify.
BOUNDARY_SOURCES = {
    'prov': 'https://raw.githubusercontent.com/southkorea/southkorea-maps/master/kostat/2018/json/skorea-provinces-2018-geo.json',
    'muni': 'https://raw.githubusercontent.com/southkorea/southkorea-maps/master/kostat/2018/json/skorea-municipalities-2018-geo.json',
}
# Short 시도 labels: [label, lat, lon, tier]  tier 1 = 도/제주 (always),
# tier 2 = 광역시/특별시/세종 (only when zoomed in a bit, avoids 수도권 겹침)
SIDO_LABELS = [
    ['서울', 37.5665, 126.9780, 2], ['부산', 35.1796, 129.0756, 2],
    ['대구', 35.8714, 128.6014, 2], ['인천', 37.4563, 126.7052, 2],
    ['광주', 35.1595, 126.8526, 2], ['대전', 36.3504, 127.3845, 2],
    ['울산', 35.5384, 129.3114, 2], ['세종', 36.4800, 127.2890, 2],
    ['경기', 37.6000, 127.6000, 1], ['강원', 37.8228, 128.1555, 1],
    ['충북', 36.8000, 127.7000, 1], ['충남', 36.6000, 126.7000, 1],
    ['전북', 35.7000, 127.2000, 1], ['전남', 34.9500, 126.8500, 1],
    ['경북', 36.5000, 128.8000, 1], ['경남', 35.4000, 128.2000, 1],
    ['제주', 33.3800, 126.5500, 1],
]

def _perp_dist(p, a, b):
    # lon scaled by cos(37deg) so tolerance is roughly isotropic
    ax, ay, bx, by, px, py = a[0]*0.8, a[1], b[0]*0.8, b[1], p[0]*0.8, p[1]
    if ax == bx and ay == by:
        return math.hypot(px-ax, py-ay)
    return abs((by-ay)*px - (bx-ax)*py + bx*ay - by*ax) / math.hypot(bx-ax, by-ay)

def _douglas_peucker(points, tol):
    if len(points) <= 2:
        return points
    keep = [False]*len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points)-1)]
    while stack:
        i, j = stack.pop()
        if j <= i+1:
            continue
        dmax, idx = -1, -1
        for k in range(i+1, j):
            d = _perp_dist(points[k], points[i], points[j])
            if d > dmax:
                dmax, idx = d, k
        if dmax > tol:
            keep[idx] = True
            stack.append((i, idx)); stack.append((idx, j))
    return [p for p, k in zip(points, keep) if k]

def _ring_area(r):
    return abs(sum(r[i][0]*r[i+1][1] - r[i+1][0]*r[i][1]
                   for i in range(len(r)-1)) / 2)

def _simplify_ring(r, tol, min_area):
    if len(r) < 4:
        return None
    p0 = r[0]
    far = max(range(len(r)), key=lambda i: (r[i][0]-p0[0])**2 + (r[i][1]-p0[1])**2)
    if far == 0:
        return None
    out = _douglas_peucker(r[:far+1], tol)[:-1] + _douglas_peucker(r[far:], tol)
    if len(out) < 4 or _ring_area(out) < min_area:
        return None
    rounded = []
    for x, y in out:
        pt = [round(x, 4), round(y, 4)]
        if not rounded or rounded[-1] != pt:
            rounded.append(pt)
    if rounded[0] != rounded[-1]:
        rounded.append(rounded[0][:])
    return rounded if len(rounded) >= 4 else None

def _boundary_rings(geojson, tol, min_area):
    """Flatten every polygon ring (outer + holes) to a list of rings.
    Fill colour is uniform, so holes/enclaves need no special handling:
    each ring is drawn as its own filled polygon / outline."""
    rings = []
    for f in geojson['features']:
        geom = f['geometry']
        polys = [geom['coordinates']] if geom['type'] == 'Polygon' else geom['coordinates']
        for poly in polys:
            for ri, ring in enumerate(poly):
                sr = _simplify_ring(ring, tol, min_area if ri == 0 else min_area*2)
                if sr:
                    rings.append(sr)
    return rings

def _delta_encode(rings, scale=10000):
    out = []
    for ring in rings:
        pts = ring[:-1] if ring[0] == ring[-1] else ring
        if len(pts) < 3:
            continue
        enc = [round(pts[0][0]*scale), round(pts[0][1]*scale)]
        px, py = enc
        for x, y in pts[1:]:
            ix, iy = round(x*scale), round(y*scale)
            if ix == px and iy == py:
                continue
            enc += [ix-px, iy-py]
            px, py = ix, iy
        out.append(enc)
    return out

def _muni_labels(geojson):
    """[name, lat, lon] at the centroid of each 시군구's largest polygon."""
    labels = []
    for f in geojson['features']:
        geom = f['geometry']
        polys = [geom['coordinates']] if geom['type'] == 'Polygon' else geom['coordinates']
        ring = max((p[0] for p in polys), key=_ring_area)
        a = cx = cy = 0.0
        for i in range(len(ring)-1):
            cross = ring[i][0]*ring[i+1][1] - ring[i+1][0]*ring[i][1]
            a += cross
            cx += (ring[i][0]+ring[i+1][0]) * cross
            cy += (ring[i][1]+ring[i+1][1]) * cross
        if a == 0:
            continue
        labels.append([f['properties']['name'],
                       round(cy/(3*a), 3), round(cx/(3*a), 3)])
    return labels

def load_boundaries():
    cache = ROOT / 'vendor' / 'kr-boundaries.json'
    if cache.exists():
        return json.loads(cache.read_text(encoding='utf-8'))
    raw = {}
    for key, url in BOUNDARY_SOURCES.items():
        print(f'downloading {url}')
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        raw[key] = json.loads(urllib.request.urlopen(req, timeout=120).read())
    boundaries = {
        'prov': _delta_encode(_boundary_rings(raw['prov'], tol=0.0015, min_area=2e-5)),
        'muni': _delta_encode(_boundary_rings(raw['muni'], tol=0.003, min_area=5e-6)),
        'sidoLabels': SIDO_LABELS,
        'muniLabels': _muni_labels(raw['muni']),
    }
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(boundaries, ensure_ascii=False, separators=(',', ':')),
                     encoding='utf-8')
    return boundaries

boundaries = load_boundaries()
boundaries_json = json.dumps(boundaries, ensure_ascii=False,
                             separators=(',', ':')).replace('</', '<\\/')
print(f"boundaries: prov rings={len(boundaries['prov'])} "
      f"muni rings={len(boundaries['muni'])} bytes={len(boundaries_json.encode())}")

# --- 페이지 템플릿 (map_template.html) -----------------------------------
# UI는 map_template.html에서 관리하고, 데이터/칩/라이브러리만 여기서 주입한다.
# 정적 셸(지역·카테고리 칩, 총 개수, 안내 문구)은 빌드 시 HTML에 박아
# JS가 죽어도 화면이 비지 않게 한다.
cat_counts = collections.Counter(p['category'] for p in places if p['category'])
top_cats = [(k, v) for k, v in cat_counts.most_common(12) if v >= 20]
cat_chips = '<button class="chip on" data-cat="">전체 메뉴</button>' + ''.join(
    f'<button class="chip" data-cat="{htmlmod.escape(k, quote=True)}">'
    f'{htmlmod.escape(k)}<span class="n">{v}</span></button>'
    for k, v in top_cats)
sido_chips = f'<button class="chip on" data-sido="">전국<span class="n">{len(places)}</span></button>' + ''.join(
    f'<button class="chip" data-sido="{htmlmod.escape(k, quote=True)}">'
    f'{htmlmod.escape(k)}<span class="n">{v}</span></button>'
    for k, v in sido_counts.most_common())
menu_counts = collections.Counter(m for p in places for m in p['menus'])
if sbiz_path.exists():
    popular = [m for m, _ in menu_counts.most_common(10)]
note_html = (f'<span class="note" id="note">{htmlmod.escape(note)}</span>' if note
             else '<span class="note" id="note" hidden></span>')

def load_b64_asset(file_path, regex_pattern, label):
    if file_path.exists():
        return base64.b64encode(file_path.read_bytes()).decode()
    m = re.search(regex_pattern, get_fallback_html())
    if not m:
        raise SystemExit(f'Missing {label} asset at {file_path} and fallback HTML')
    return m.group(1)

template = (ROOT / 'map_template.html').read_text(encoding='utf-8')
logo_b64 = load_b64_asset(
    ROOT / 'vendor' / 'daetganjip-logo.png',
    r'class="brand-logo"\s+src="data:image/png;base64,([A-Za-z0-9+/=]+)"',
    'logo',
)
favicon_b64 = load_b64_asset(
    ROOT / 'vendor' / 'daetganjip-favicon.png',
    r'rel="icon"[^>]*href="data:image/png;base64,([A-Za-z0-9+/=]+)"',
    'favicon',
)
page = (template.replace('__LOGO_B64__', logo_b64)
            .replace('__FAVICON_B64__', favicon_b64)
            .replace('__LEAFLET_CSS__', leaflet_css)
            .replace('__CLUSTER_CSS__', vendor_text['MarkerCluster.css'])
            .replace('__CLUSTER_DEFAULT_CSS__', vendor_text['MarkerCluster.Default.css'])
            .replace('__LEAFLET_JS__', vendor_text['leaflet.js'])
            .replace('__CLUSTER_JS__', vendor_text['markercluster.js'])
            .replace('__KR_BOUNDARIES__', boundaries_json)
            .replace('__SIDO_CHIPS__', sido_chips)
            .replace('__CAT_CHIPS__', cat_chips)
            .replace('__TOTAL__', f'{len(places):,}')
            .replace('__NOTE_HTML__', note_html)
            .replace('__POPULAR__', js_json(popular))
            .replace('__NAVER_KEY__', js_json(naver_key))
            .replace('__INLINE_COMMENT_DATA__', js_json(comment_payload) if inline_data else 'null')
            .replace('__INLINE_SHOW_DATA__', js_json(show_payload) if inline_data else 'null')
            .replace('__META__', meta))

out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(page, encoding='utf-8')
print(f"{out} mode={'inline' if inline_data else 'fetch'} comment={len(places)} show={len(show_payload.get('places', []))} bytes={out.stat().st_size} naver_key={'set' if naver_key else 'empty'}")
if sync_index and out.resolve() != (ROOT / 'index.html').resolve():
    index_out = ROOT / 'index.html'
    index_out.write_text(page, encoding='utf-8')
    print(f"{index_out} synced bytes={index_out.stat().st_size}")
