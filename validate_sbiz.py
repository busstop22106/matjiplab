#!/usr/bin/env python3
"""Validate extracted place candidates against 소상공인 상가(상권)정보 API.

Why this design (researched 2026-12-15):
- The API (data.go.kr publicDataPk=15012005, host apis.data.go.kr) has NO
  keyword/name search. Endpoints are list queries by 행정구역
  (storeListInDong), 업종 (storeListInUpjong), 반경/상권/건물/지번 등.
- So we download the 음식점업 (indsLclsCd=I2) store list per 시도 via
  storeListInDong(divId=ctprvnCd) and match candidates locally by
  normalized 상호명 + region token found in the store address fields.
  Fetching per-시도 avoids mapping 1,000+ free-text candidate regions
  (망원동/합정/분당/영종도...) to 행정구역 codes up front; the region
  string is instead used as a scoring signal against ctprvnNm /
  signguNm / adongNm / ldongNm / rdnmAdr / lnoAdr.
- Auth: serviceKey query parameter, injected as a surrogate via the
  custom.datagokr credential (placement query_param:serviceKey).
  The real key never appears in this process, files, or logs.
- Dev-account traffic limit: 10,000 calls/day. Full nationwide I2 fetch
  is ~600-900 pages of 1,000 rows, so one day is plenty. Pages are
  cached under data/sbiz_cache/ and reused on re-run (resumable).

Usage:
    python3 validate_sbiz.py --dry-run          # URL shape + call estimate, no key needed
    python3 validate_sbiz.py --fetch            # download I2 lists for all 17 시도 (cached)
    python3 validate_sbiz.py --fetch --sido 11,26,41
    python3 validate_sbiz.py --match            # match data/candidates.jsonl against cache
    python3 validate_sbiz.py                    # fetch + match

Output: data/places_sbiz.jsonl (candidate + sbiz match + score + status)
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from functools import lru_cache
import multiprocessing as mp
import gc
from concurrent.futures import ThreadPoolExecutor, as_completed
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import url_with_surrogate_query_param  # noqa: E402

BASE = Path(__file__).parent
DATA = BASE / "data"
CACHE = DATA / "sbiz_cache"
ENDPOINT = "https://apis.data.go.kr/B553077/api/open/sdsc2/storeListInDong"
CREDENTIAL = "custom.datagokr"
ALLOWED_HOSTS = ["apis.data.go.kr"]
FOOD_LCLS = "I2"  # 음식점업 (구 분류 Q 음식; 2023 개편 후 I2)
PAGE_ROWS = 1000

# 시도 코드 (행정표준코드 앞 2자리). 강원 42->51, 전북 45->52로 바뀌었으나
# 상가정보 DB가 구 코드를 쓸 수 있어 totalCount=0이면 구 코드로 재시도한다.
SIDO = [
    ("11", "서울특별시", None), ("26", "부산광역시", None),
    ("27", "대구광역시", None), ("28", "인천광역시", None),
    ("12", "광주·전남(통합코드)", None), ("30", "대전광역시", None),
    ("31", "울산광역시", None), ("36", "세종특별자치시", None),
    ("41", "경기도", None), ("51", "강원특별자치도", "42"),
    ("43", "충청북도", None), ("44", "충청남도", None),
    ("52", "전북특별자치도", "45"),
    ("47", "경상북도", None), ("48", "경상남도", None),
    ("50", "제주특별자치도", None),
]

# 후보 region이 동네/생활권 단위일 때 주소에서 찾을 토큰으로 확장한다.
# (region 원문 토큰도 항상 함께 검사하므로, 여기 없는 지역도 동작한다.)
REGION_ALIASES = {
    "분당": ["성남시", "분당구"], "서현": ["성남시", "분당구", "서현동"],
    "정자": ["성남시", "분당구", "정자동"], "수내": ["성남시", "분당구", "수내동"],
    "야탑": ["성남시", "분당구", "야탑동"], "판교": ["성남시", "분당구", "판교"],
    "마산": ["창원시", "마산"], "진해": ["창원시", "진해구"],
    "제주도": ["제주"], "제주": ["제주"], "영종도": ["인천", "중구", "영종"],
    "합정": ["서울", "마포구", "합정동"], "망원동": ["서울", "마포구", "망원동"],
    "망원": ["서울", "마포구", "망원동"], "홍대": ["서울", "마포구", "서교동", "홍익"],
    "연남동": ["서울", "마포구", "연남동"], "연남": ["서울", "마포구", "연남동"],
    "대학로": ["서울", "종로구", "혜화동", "대학로"], "혜화": ["서울", "종로구", "혜화동"],
    "압구정": ["서울", "강남구", "압구정동"], "성수": ["서울", "성동구", "성수동"],
    "한남동": ["서울", "용산구", "한남동"], "해방촌": ["서울", "용산구", "후암동", "용산동"],
    "문래동": ["서울", "영등포구", "문래동"], "영등포": ["서울", "영등포구"],
    "종로": ["서울", "종로구"], "광장시장": ["서울", "종로구", "예지동"],
    "서면": ["부산", "부산진구", "부전동"], "송탄": ["평택시", "송탄"],
    "조치원": ["세종", "조치원읍"], "세종 조치원": ["세종", "조치원읍"],
    "선부동": ["안산시", "선부동"], "본오동": ["안산시", "본오동"],
    "고잔동": ["안산시", "고잔동"], "중앙동": ["중앙동"],
    "동탄": ["화성시", "동탄"], "2동탄": ["화성시", "동탄"],
    "서귀포": ["서귀포시"], "함덕": ["제주시", "함덕"],
    "대천": ["보령시", "대천"], "수통골": ["대전", "유성구"],
}


# 업종·메뉴를 가리키는 일반명사 단독 상호. '샛별식당' 같은 후보가
# 여수 '식당' 같은 일반 상호에 포함 관계로 병합되는 오매칭을 막는다.
GENERIC_NAMES = {
    "식당", "분식", "카페", "음식점", "맛집", "밥집", "중국집", "고깃집",
    "커피", "곱창", "술집", "푸드", "먹거리", "김밥", "치킨", "포차",
    "횟집", "돈까스", "돈가스", "안주", "칼국수", "김치찌개", "호프",
    "피자", "도시락", "술상", "파스타", "쌀국수", "국밥", "반점",
    "베이커리", "순대국", "한식", "중식", "일식", "양식", "주점",
    "제과점", "빵집", "떡집", "뷔페", "레스토랑", "키친", "다이닝",
    "디저트", "버거", "햄버거", "샌드위치", "국수", "냉면", "막국수",
    "닭갈비", "삼겹살", "족발", "보쌈", "초밥", "라멘", "떡볶이",
    "튀김", "만두", "우동", "소바", "덮밥", "카레", "마라탕", "양꼬치",
    "조개구이", "장어", "추어탕", "감자탕", "부대찌개", "된장찌개",
    "순두부", "청국장", "백반", "한정식", "해장국", "설렁탕", "갈비",
    "불고기", "평양냉면", "함흥냉면", "밀면", "콩국수", "수제비",
    "삼계탕", "갈비탕", "육개장", "비빔밥", "김밥천국",
}

_DIGIT_READING = {"0": "영", "1": "일", "2": "이", "3": "삼", "4": "사",
                  "5": "오", "6": "육", "7": "칠", "8": "팔", "9": "구"}


def norm(s: str) -> str:
    """상호명 정규화: 공백/괄호/구두점 제거, 소문자화.

    숫자 사이의 점은 보존한다 ('1.5' -> '1.5', '215'와 구분).
    점을 지우면 '1.5'가 '15'가 돼 '215'에 붙는 오매칭이 생겼다.
    """
    s = re.sub(r"\([^)]*\)", "", s or "").lower()
    s = re.sub(r"(?<=\d)\.(?=\d)", "\x00", s)  # 소수점 보호
    s = re.sub(r"[\s\-_·.,'\"&/*+]", "", s)
    return s.replace("\x00", ".")


def digit_groups(s: str) -> list[str]:
    """이름 속 숫자 덩어리 목록 (점 제거해 '6.25'와 '625'를 같게 본다)."""
    return [g.replace(".", "") for g in re.findall(r"\d+(?:\.\d+)?", s)]


def name_variants(cname: str) -> list[str]:
    """후보 상호명의 변형 목록. 소수 숫자 상호는 한글 읽기 변형을 추가한다.
    예: '1.5닭갈비' -> '일점오닭갈비' (상가정보 등록명인 경우가 많음)"""
    variants = [cname]
    m = re.search(r"(\d)\.(\d)", cname)
    if m:
        reading = (_DIGIT_READING[m.group(1)] + "점"
                   + _DIGIT_READING[m.group(2)])
        variants.append(cname[:m.start()] + reading + cname[m.end():])
    return variants


def strip_branch(store: dict) -> str:
    """bizesNm에서 지점명(brchNm) 접미사를 떼어 본 상호명을 얻는다.
    예: 장모님치킨가창점 + brchNm=가창점 -> 장모님치킨"""
    name = norm(store.get("bizesNm", ""))
    branch = norm(store.get("brchNm", ""))
    if branch and name.endswith(branch) and len(name) > len(branch):
        name = name[: -len(branch)]
    return name


def build_url(sido_code: str, page: int) -> str:
    params = {
        "divId": "ctprvnCd", "key": sido_code, "indsLclsCd": FOOD_LCLS,
        "pageNo": page, "numOfRows": PAGE_ROWS, "type": "json",
    }
    return ENDPOINT + "?" + urllib.parse.urlencode(params)


def fetch_page(sido_code: str, page: int) -> dict:
    url = url_with_surrogate_query_param(
        build_url(sido_code, page), CREDENTIAL, allowed_hosts=ALLOWED_HOSTS)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    last_err = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as e:  # transient network/5xx: retry with backoff
            last_err = e
            time.sleep(2 * (attempt + 1))
    else:
        raise last_err
    header = payload.get("header", {})
    if str(header.get("resultCode")) == "03":  # NODATA: empty region
        return {"totalCount": 0, "items": []}
    if str(header.get("resultCode")) not in ("00", "0"):
        raise RuntimeError(f"API error {header.get('resultCode')}: "
                           f"{header.get('resultMsg')}")
    return payload.get("body", {})


def fetch_sido(code: str, name: str, legacy: str | None) -> int:
    """시도 음식점 목록을 페이지 단위로 캐시하며 받는다. 반환: 총 건수."""
    CACHE.mkdir(parents=True, exist_ok=True)
    meta_path = CACHE / f"{code}_meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("complete"):
            print(f"  {name}({code}): cached {meta['total']} rows, skip")
            return meta["total"]

    use_code = code
    first = fetch_page(use_code, 1)
    total = int(first.get("totalCount") or 0)
    if total == 0 and legacy:
        print(f"  {name}: code {code} empty, retry legacy {legacy}")
        use_code = legacy
        first = fetch_page(use_code, 1)
        total = int(first.get("totalCount") or 0)
    pages = (total + PAGE_ROWS - 1) // PAGE_ROWS
    print(f"  {name}({use_code}): {total} stores, {pages} pages")

    def save_page(page: int) -> None:
        page_path = CACHE / f"{code}_p{page}.json"
        if page_path.exists():
            return
        body = first if page == 1 else fetch_page(use_code, page)
        items = body.get("items") or []
        page_path.write_text(json.dumps(items, ensure_ascii=False),
                             encoding="utf-8")

    todo = [pg for pg in range(1, pages + 1)
            if not (CACHE / f"{code}_p{pg}.json").exists()]
    done = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        futures = {ex.submit(save_page, pg): pg for pg in todo}
        for fut in as_completed(futures):
            fut.result()  # propagate errors; cached pages allow resume
            done += 1
            if done % 50 == 0:
                print(f"    {name} {done}/{len(todo)} pages fetched",
                      flush=True)
    meta_path.write_text(json.dumps(
        {"code": code, "used_code": use_code, "name": name,
         "total": total, "pages": pages, "complete": True},
        ensure_ascii=False), encoding="utf-8")
    return total


STORE_FIELDS = ("bizesId", "bizesNm", "brchNm", "indsMclsNm", "indsSclsNm",
                "ctprvnNm", "signguNm", "adongNm", "ldongNm",
                "rdnmAdr", "lnoAdr", "lon", "lat")


def load_stores() -> list[dict]:
    # 매칭에 쓰는 필드만 남긴다 (815k행 x 39필드 dict는 병렬 워커에서
    # 메모리 압박으로 워커가 죽는 원인이 됐다)
    stores = []
    for meta_path in sorted(CACHE.glob("*_meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        for page in range(1, meta["pages"] + 1):
            page_path = CACHE / f"{meta['code']}_p{page}.json"
            if page_path.exists():
                for row in json.loads(page_path.read_text(encoding="utf-8")):
                    stores.append({k: row.get(k) for k in STORE_FIELDS})
    return stores


@lru_cache(maxsize=None)
def region_tokens(region: str) -> tuple:
    tokens = [t for t in re.split(r"[\s,]+", region or "") if t]
    for alias, expanded in REGION_ALIASES.items():
        if alias in (region or ""):
            tokens.extend(expanded)
    # '군산' -> 주소의 '군산시'와도 맞도록 시/군/구 접미 변형 추가
    variants = []
    for t in tokens:
        variants.append(t)
        if len(t) >= 2 and not t.endswith(("시", "군", "구", "동", "읍", "면")):
            variants.extend([t + "시", t + "군", t + "구"])
    return tuple(dict.fromkeys(variants))


_REGION_SCORE_CACHE: dict = {}


def region_score(region: str, store: dict) -> float:
    if not region:
        return 0.5  # 지역 정보 없음: 중립
    addr = store.get("_addr")
    if addr is None:
        addr = " ".join(str(store.get(k, "")) for k in
                        ("ctprvnNm", "signguNm", "adongNm", "ldongNm",
                         "rdnmAdr", "lnoAdr"))
        store["_addr"] = addr
    cache_key = (region, addr)
    cached = _REGION_SCORE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    hits = sum(1 for t in region_tokens(region) if t and t in addr)
    score = 1.0 if hits >= 2 else (0.8 if hits == 1 else 0.0)
    if len(_REGION_SCORE_CACHE) > 200_000:
        _REGION_SCORE_CACHE.clear()
    _REGION_SCORE_CACHE[cache_key] = score
    return score


# 병렬 매칭용 전역 인덱스 (fork로 자식 프로세스와 공유)
_BY_NAME: dict = {}
_BY_BIGRAM: dict = {}
_SIM_CACHE: dict = {}


def build_index(stores: list[dict]) -> None:
    """정규화 상호명 -> 가게 목록 인덱스 (본 상호명 + 지점 포함 전체명)."""
    global _BY_NAME, _BY_BIGRAM
    by_name: dict[str, list[dict]] = defaultdict(list)
    by_bigram: dict[str, set[str]] = defaultdict(set)
    for s in stores:
        s["_addr"] = " ".join(str(s.get(k, "")) for k in
                              ("ctprvnNm", "signguNm", "adongNm", "ldongNm",
                               "rdnmAdr", "lnoAdr"))
        s["_inds_norm"] = norm(s.get("indsSclsNm", ""))
        for key in {strip_branch(s), norm(s.get("bizesNm", ""))}:
            if key:
                by_name[key].append(s)
                for i in range(len(key) - 1):
                    by_bigram[key[i:i + 2]].add(key)
    _BY_NAME, _BY_BIGRAM = dict(by_name), dict(by_bigram)


def _base_sim(cname: str, variants: list[str], key: str) -> float:
    """숫자/일반명사 캡 적용 전 상호명 유사도 (후보명 단위 캐시)."""
    cache_key = (cname, key)
    cached = _SIM_CACHE.get(cache_key)
    if cached is not None:
        return cached
    boost = False
    for v in variants:
        short, long_ = sorted((v, key), key=len)
        # 봉용 <-> 봉용불고기 같은 접미 변형: 포함 관계면 유사도 보정.
        # 접두 일치는 길이 비율이 낮아도 강한 신호다.
        # ('학곡리' -> '학곡리막국수닭갈비'가 비율 0.33이라
        #  탈락하고 '학곡리순대'에 붙던 문제)
        if (len(short) >= 2 and short in long_
                and (len(short) / len(long_) >= 0.4
                     or long_.startswith(short))):
            boost = True
            break
    sim = 0.0
    for v in variants:
        # 길이 상한이 0.6 미만이면 ratio도 0.6 미만이라 계산 생략
        upper = 2 * min(len(v), len(key)) / (len(v) + len(key))
        if upper < 0.6 and not boost:
            continue
        if boost and upper <= 0.8:
            sim = max(sim, 0.8)
            continue
        matcher = SequenceMatcher(None, v, key)
        if not boost and matcher.quick_ratio() < 0.6:
            continue
        sim = max(sim, matcher.ratio())
    if boost:
        sim = max(sim, 0.8)
    if len(_SIM_CACHE) > 300_000:
        _SIM_CACHE.clear()
    _SIM_CACHE[cache_key] = sim
    return sim


def match_one(c: dict) -> dict:
    cname = norm(c["name"])
    variants = name_variants(cname)
    pool_keys = set(variants)
    for v in variants:
        for i in range(len(v) - 1):
            pool_keys |= _BY_BIGRAM.get(v[i:i + 2], set())
    c_digits = digit_groups(cname)
    menu_tokens = [norm(m) for m in c.get("menus", []) if norm(m)]
    region = c.get("region", "")
    best, best_score, best_name_sim, best_tie = None, 0.0, 0.0, -1
    # set 순회 순서는 실행마다 달라 동점 매칭이 흔들리므로 정렬해 고정
    for key in sorted(pool_keys):
        if not key:
            continue
        # 일반명사 단독 상호는 후보와 정확히 같을 때만 후보로 둔다.
        # ('샛별식당' -> '식당' 병합 방지)
        if key in GENERIC_NAMES and key != cname:
            continue
        # 길이만으로 유사도 0.6 도달이 불가능하고 포함 보정도 없으면 제외
        possible = False
        for v in variants:
            short, long_ = sorted((v, key), key=len)
            if 2 * len(short) / (len(short) + len(long_)) >= 0.6:
                possible = True
                break
            if (len(short) >= 2 and short in long_
                    and (len(short) / len(long_) >= 0.4
                         or long_.startswith(short))):
                possible = True
                break
        if not possible:
            continue
        sim = _base_sim(cname, variants, key)
        # 숫자 상호 가드: 양쪽 숫자가 다르면 다른 가게로 본다.
        # ('1.5'->'215', '1.5닭갈비'->'5.5닭갈비' 오매칭 방지.
        #  후보에만 숫자가 있으면 약하게만 깎는다: '산울림1992'->'산울림')
        k_digits = digit_groups(key)
        if c_digits and k_digits and c_digits != k_digits:
            sim = min(sim, 0.6)
        elif (c_digits and not k_digits
                and not any(v in key or key in v for v in variants[1:])):
            # 한글 읽기 변형(일점오닭갈비)은 숫자 없음으로 깎지 않는다
            sim = min(sim, 0.75)
        # 후보 자체가 일반명사면 특정이 안 되므로 matched로 올리지 않는다
        if cname in GENERIC_NAMES:
            sim = min(sim, 0.6)
        if sim < 0.6:
            continue
        # 이 키의 가게가 낼 수 있는 최대 점수가 현재 최고를 못 넘으면 제외
        upper_score = 0.7 * sim + 0.3 * (0.5 if not region else 1.0)
        if upper_score < best_score or (upper_score == best_score
                                        and best_tie == 1):
            continue
        tie_key = any(m in key for m in menu_tokens)
        for s in _BY_NAME.get(key, ()):
            rscore = region_score(region, s)
            score = 0.7 * sim + 0.3 * rscore
            # 지역이 명시됐는데 주소와 전혀 안 맞으면 review로도
            # 붙이지 않는다. (이성당 군산 -> 서울 송파 케이스.
            #  합정->마포구 같은 생활권 별칭은 region_tokens가 흡수)
            if region and rscore == 0.0:
                score = min(score, 0.69)
            if score < best_score or (score == best_score and best_tie == 1):
                continue
            # 동점이면 후보 메뉴가 상호/업종에 들어간 가게를 우선한다.
            # ('학곡리' 춘천: 학곡리순대 vs 학곡리막국수닭갈비 동점 해소)
            tie = int(tie_key or any(m in s["_inds_norm"]
                                     for m in menu_tokens))
            if (score, tie) > (best_score, best_tie):
                best, best_score, best_name_sim, best_tie = s, score, sim, tie
    status = ("matched" if best_score >= 0.85
              else "review" if best_score >= 0.70 else "unmatched")
    return {
        **c, "status": status,
        "match_score": round(best_score, 3),
        "name_similarity": round(best_name_sim, 3),
        "sbiz": ({k: best.get(k) for k in
                  ("bizesId", "bizesNm", "brchNm", "indsMclsNm",
                   "indsSclsNm", "ctprvnNm", "signguNm", "adongNm",
                   "ldongNm", "rdnmAdr", "lnoAdr", "lon", "lat")}
                 if best else None),
    }


def match_candidates(candidates: list[dict], stores: list[dict],
                     workers: int = 1) -> list[dict]:
    build_index(stores)
    if workers > 1 and len(candidates) > 1:
        gc.collect()
        gc.freeze()  # fork 후 GC가 공유 객체를 건드려 COW 복사가 늘어나는 것 방지
        ctx = mp.get_context("fork")
        with ctx.Pool(workers) as pool:
            return pool.map(match_one, candidates, chunksize=20)
    return [match_one(c) for c in candidates]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="print request URL shape and estimate, no API call")
    ap.add_argument("--fetch", action="store_true", help="download store lists")
    ap.add_argument("--match", action="store_true", help="match candidates")
    ap.add_argument("--workers", type=int, default=1,
                    help="parallel match workers (fork)")
    ap.add_argument("--sido", default="",
                    help="comma-separated 시도 codes to fetch (default: all)")
    args = ap.parse_args()
    do_fetch = args.fetch or not (args.fetch or args.match or args.dry_run)
    do_match = args.match or not (args.fetch or args.match or args.dry_run)

    if args.dry_run:
        print("endpoint:", ENDPOINT)
        print("example :", build_url("41", 1) + "&serviceKey=<SURROGATE>")
        print("params  : divId=ctprvnCd key=<시도코드> indsLclsCd=I2(음식점업)"
              f" pageNo numOfRows={PAGE_ROWS} type=json")
        print(f"fetch   : {len(SIDO)}개 시도, 전국 음식점업 약 60~90만 행 추정"
              " -> 페이지 호출 약 600~900건 (개발계정 한도 10,000건/일 이내)")
        print("cache   :", CACHE)
        return

    if do_fetch:
        wanted = set(args.sido.split(",")) if args.sido else None
        total = 0
        for code, name, legacy in SIDO:
            if wanted and code not in wanted:
                continue
            total += fetch_sido(code, name, legacy)
        print(f"fetched/cached total: {total} stores")

    if do_match:
        candidates = [json.loads(l) for l in
                      open(DATA / "candidates.jsonl", encoding="utf-8")]
        stores = load_stores()
        print(f"matching {len(candidates)} candidates vs {len(stores)} stores")
        if not stores:
            print("cache empty: run --fetch first (needs custom.datagokr key)")
            return
        out = DATA / "places_sbiz.jsonl"
        if args.workers > 1:
            results = match_candidates(candidates, stores,
                                       workers=args.workers)
            with open(out, "w", encoding="utf-8") as f:
                for r in results:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
        else:
            # 단일 프로세스: 청크 단위로 임시 파일에 쓰며 진행률을 남긴다.
            # (병렬 fork는 인덱스 복사로 메모리 한도 6GB를 넘어 워커가
            #  OOM으로 죽는 것을 확인함. 완료 후 임시 파일을 교체한다.)
            build_index(stores)
            del stores
            gc.collect()
            tmp_out = DATA / "places_sbiz.jsonl.tmp"
            # 이전 실행이 중단됐으면 임시 파일의 유효한 앞부분부터 재개
            done = 0
            if tmp_out.exists():
                with open(tmp_out, encoding="utf-8") as f:
                    for i, line in enumerate(f):
                        try:
                            r = json.loads(line)
                        except json.JSONDecodeError:
                            break
                        if (r.get("name") != candidates[i]["name"]
                                or r.get("region") != candidates[i]["region"]):
                            break
                        done = i + 1
                if done:
                    print(f"  resuming from {done}/{len(candidates)}",
                          flush=True)
                    # 유효한 줄까지만 남기고 잘라낸다
                    lines = tmp_out.read_bytes().splitlines(keepends=True)
                    tmp_out.write_bytes(b"".join(lines[:done]))
            with open(tmp_out, "a", encoding="utf-8") as f:
                for i in range(done, len(candidates)):
                    r = match_one(candidates[i])
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
                    if (i + 1) % 1000 == 0:
                        f.flush()
                        print(f"  matched {i + 1}/{len(candidates)}",
                              flush=True)
            tmp_out.replace(out)
            results = [json.loads(l) for l in
                       open(out, encoding="utf-8")]
        from collections import Counter
        print(Counter(r["status"] for r in results), "->", out)
        matched_ids = [r["sbiz"]["bizesId"] for r in results
                       if r["status"] == "matched" and r["sbiz"]]
        print(f"matched unique stores: {len(set(matched_ids))} "
              f"(from {len(matched_ids)} candidates; duplicates merge by bizesId)")


if __name__ == "__main__":
    main()
