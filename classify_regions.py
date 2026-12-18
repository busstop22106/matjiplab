#!/usr/bin/env python3
"""Reclassify data/show_places.json and data/comment_places.json using canonical 또간집 regions."""
import collections
import json
import math
from pathlib import Path

ROOT = Path("/Users/jino/matjiplab")
COMMENT_PATH = ROOT / "data" / "comment_places.json"
SHOW_PATH = ROOT / "data" / "show_places.json"

# Canonical 또간집 episode number -> (ttRegion, ttGroup)
EP_TO_REGION = {
    # 서울 (35개 동네/상권)
    1: ("연남동", "서울"),
    2: ("한남동", "서울"),
    3: ("광장시장", "서울"),
    4: ("성수동·서울숲", "서울"),
    5: ("신촌", "서울"),
    6: ("문래동", "서울"),
    7: ("망원동", "서울"),
    10: ("강남역", "서울"),
    11: ("을지로", "서울"),
    12: ("이태원", "서울"),
    13: ("홍대", "서울"),
    14: ("용산·삼각지", "서울"),
    16: ("잠실", "서울"),
    17: ("압구정", "서울"),
    20: ("망원동", "서울"),
    24: ("삼성동(코엑스)", "서울"),
    26: ("북촌", "서울"),
    30: ("여의도", "서울"),
    31: ("대학로", "서울"),
    35: ("건대", "서울"),
    37: ("합정", "서울"),
    40: ("구로디지털단지", "서울"),
    43: ("종로", "서울"),
    46: ("왕십리", "서울"),
    49: ("명동", "서울"),
    52: ("성수동·서울숲", "서울"),
    55: ("영등포", "서울"),
    59: ("사당", "서울"),
    62: ("연신내", "서울"),
    65: ("해방촌", "서울"),
    70: ("동대문", "서울"),
    74: ("신림", "서울"),
    86: ("남대문시장", "서울"),
    87: ("서촌", "서울"),
    91: ("망원동", "서울"),
    94: ("상암동", "서울"),
    96: ("노원", "서울"),
    112: ("신당", "서울"),
    # 경기·인천 (16개)
    15: ("수원", "경기·인천"),
    22: ("인천", "경기·인천"),
    36: ("용인", "경기·인천"),
    48: ("의정부", "경기·인천"),
    58: ("분당", "경기·인천"),
    66: ("일산", "경기·인천"),
    71: ("동탄", "경기·인천"),
    75: ("안양", "경기·인천"),
    76: ("김포", "경기·인천"),
    79: ("안양", "경기·인천"),
    82: ("파주", "경기·인천"),
    85: ("평택", "경기·인천"),
    88: ("남양주", "경기·인천"),
    90: ("안산", "경기·인천"),
    97: ("분당", "경기·인천"),
    104: ("이천", "경기·인천"),
    109: ("구리", "경기·인천"),
    114: ("영종도", "경기·인천"),
    115: ("영종도", "경기·인천"),
    # 강원 (7개)
    23: ("속초", "강원"),
    25: ("원주", "강원"),
    54: ("춘천", "강원"),
    56: ("양양", "강원"),
    57: ("강릉", "강원"),
    95: ("철원", "강원"),
    105: ("영월", "강원"),
    # 충청·대전·세종 (9개)
    21: ("대전", "충청·대전·세종"),
    47: ("충주", "충청·대전·세종"),
    53: ("청주", "충청·대전·세종"),
    60: ("천안", "충청·대전·세종"),
    61: ("대전", "충청·대전·세종"),
    89: ("서산", "충청·대전·세종"),
    102: ("공주", "충청·대전·세종"),
    103: ("논산", "충청·대전·세종"),
    106: ("세종", "충청·대전·세종"),
    # 전라·광주 (10개)
    18: ("목포", "전라·광주"),
    19: ("광주", "전라·광주"),
    32: ("전주", "전라·광주"),
    38: ("여수", "전라·광주"),
    39: ("순천", "전라·광주"),
    63: ("군산", "전라·광주"),
    64: ("전주", "전라·광주"),
    67: ("목포", "전라·광주"),
    83: ("여수", "전라·광주"),
    84: ("남원", "전라·광주"),
    92: ("해남", "전라·광주"),
    93: ("광주", "전라·광주"),
    110: ("정읍", "전라·광주"),
    111: ("익산", "전라·광주"),
    113: ("군산", "전라·광주"),
    # 경상·부산·대구·울산 (14개)
    8: ("대구", "경상·부산·대구·울산"),
    9: ("부산", "경상·부산·대구·울산"),
    33: ("경주", "경상·부산·대구·울산"),
    34: ("부산", "경상·부산·대구·울산"),
    44: ("포항", "경상·부산·대구·울산"),
    45: ("울산", "경상·부산·대구·울산"),
    50: ("대구", "경상·부산·대구·울산"),
    51: ("부산", "경상·부산·대구·울산"),
    68: ("통영", "경상·부산·대구·울산"),
    69: ("창원", "경상·부산·대구·울산"),
    72: ("마산", "경상·부산·대구·울산"),
    73: ("진해", "경상·부산·대구·울산"),
    80: ("안동", "경상·부산·대구·울산"),
    81: ("구미", "경상·부산·대구·울산"),
    98: ("김해", "경상·부산·대구·울산"),
    99: ("울산", "경상·부산·대구·울산"),
    100: ("부산", "경상·부산·대구·울산"),
    101: ("진주", "경상·부산·대구·울산"),
    107: ("부산", "경상·부산·대구·울산"),
    108: ("부산 기장", "경상·부산·대구·울산"),
    # 제주 (2개)
    27: ("제주시", "제주"),
    28: ("서귀포", "제주"),
}

OVERSEAS_EP_GROUP = {29: "해외", 41: "해외", 42: "해외", 77: "해외", 78: "해외"}

REGION_ALIASES = {
    "분당": ["성남", "정자", "서현", "야탑", "수내"],
    "일산": ["고양", "백석", "라페스타", "웨스턴돔"],
    "동탄": ["화성"],
    "영종도": ["영종", "을왕리", "운서"],
    "성수동·서울숲": ["성수", "성수동", "서울숲", "뚝섬"],
    "삼성동(코엑스)": ["코엑스", "삼성동", "삼성역"],
    "용산·삼각지": ["삼각지", "용산역", "신용산"],
    "구로디지털단지": ["구디", "구디단", "구로"],
    "부산 기장": ["기장"],
    "제주시": ["제주"],
    "해남": ["땅끝"],
    "광장시장": ["종로4가", "예지동"],
    "남대문시장": ["회현", "남창동"],
    "대학로": ["혜화"],
    "해방촌": ["신흥로"],
}

SIGUNGU_DIRECT = {
    # 경기·인천
    ("경기도", "성남시 분당구"): ("분당", "경기·인천"),
    ("경기도", "고양시 일산동구"): ("일산", "경기·인천"),
    ("경기도", "고양시 일산서구"): ("일산", "경기·인천"),
    ("경기도", "화성시 동탄구"): ("동탄", "경기·인천"),
    ("경기도", "수원시 팔달구"): ("수원", "경기·인천"),
    ("경기도", "수원시 영통구"): ("수원", "경기·인천"),
    ("경기도", "수원시 장안구"): ("수원", "경기·인천"),
    ("경기도", "수원시 권선구"): ("수원", "경기·인천"),
    ("경기도", "용인시 처인구"): ("용인", "경기·인천"),
    ("경기도", "용인시 수지구"): ("용인", "경기·인천"),
    ("경기도", "용인시 기흥구"): ("용인", "경기·인천"),
    ("경기도", "안양시 동안구"): ("안양", "경기·인천"),
    ("경기도", "안양시 만안구"): ("안양", "경기·인천"),
    ("경기도", "안산시 단원구"): ("안산", "경기·인천"),
    ("경기도", "안산시 상록구"): ("안산", "경기·인천"),
    ("경기도", "김포시"): ("김포", "경기·인천"),
    ("경기도", "파주시"): ("파주", "경기·인천"),
    ("경기도", "평택시"): ("평택", "경기·인천"),
    ("경기도", "의정부시"): ("의정부", "경기·인천"),
    ("경기도", "남양주시"): ("남양주", "경기·인천"),
    ("경기도", "이천시"): ("이천", "경기·인천"),
    ("경기도", "구리시"): ("구리", "경기·인천"),
    ("인천광역시", "영종구"): ("영종도", "경기·인천"),
    # 강원
    ("강원특별자치도", "속초시"): ("속초", "강원"),
    ("강원특별자치도", "원주시"): ("원주", "강원"),
    ("강원특별자치도", "춘천시"): ("춘천", "강원"),
    ("강원특별자치도", "양양군"): ("양양", "강원"),
    ("강원특별자치도", "강릉시"): ("강릉", "강원"),
    ("강원특별자치도", "철원군"): ("철원", "강원"),
    ("강원특별자치도", "영월군"): ("영월", "강원"),
    # 충청·대전·세종
    ("충청북도", "충주시"): ("충주", "충청·대전·세종"),
    ("충청북도", "청주시 상당구"): ("청주", "충청·대전·세종"),
    ("충청북도", "청주시 흥덕구"): ("청주", "충청·대전·세종"),
    ("충청북도", "청주시 청원구"): ("청주", "충청·대전·세종"),
    ("충청북도", "청주시 서원구"): ("청주", "충청·대전·세종"),
    ("충청남도", "천안시 동남구"): ("천안", "충청·대전·세종"),
    ("충청남도", "천안시 서북구"): ("천안", "충청·대전·세종"),
    ("충청남도", "서산시"): ("서산", "충청·대전·세종"),
    ("충청남도", "공주시"): ("공주", "충청·대전·세종"),
    ("충청남도", "논산시"): ("논산", "충청·대전·세종"),
    # 전라·광주
    ("전북특별자치도", "전주시 완산구"): ("전주", "전라·광주"),
    ("전북특별자치도", "전주시 덕진구"): ("전주", "전라·광주"),
    ("전북특별자치도", "군산시"): ("군산", "전라·광주"),
    ("전북특별자치도", "익산시"): ("익산", "전라·광주"),
    ("전북특별자치도", "정읍시"): ("정읍", "전라·광주"),
    ("전북특별자치도", "남원시"): ("남원", "전라·광주"),
    ("전남광주통합특별시", "목포시"): ("목포", "전라·광주"),
    ("전남광주통합특별시", "여수시"): ("여수", "전라·광주"),
    ("전남광주통합특별시", "순천시"): ("순천", "전라·광주"),
    ("전남광주통합특별시", "해남군"): ("해남", "전라·광주"),
    ("전남광주통합특별시", "동구"): ("광주", "전라·광주"),
    ("전남광주통합특별시", "서구"): ("광주", "전라·광주"),
    ("전남광주통합특별시", "남구"): ("광주", "전라·광주"),
    ("전남광주통합특별시", "북구"): ("광주", "전라·광주"),
    ("전남광주통합특별시", "광산구"): ("광주", "전라·광주"),
    # 경상·부산·대구·울산
    ("경상남도", "창원시 성산구"): ("창원", "경상·부산·대구·울산"),
    ("경상남도", "창원시 의창구"): ("창원", "경상·부산·대구·울산"),
    ("경상남도", "창원시 마산합포구"): ("마산", "경상·부산·대구·울산"),
    ("경상남도", "창원시 마산회원구"): ("마산", "경상·부산·대구·울산"),
    ("경상남도", "창원시 진해구"): ("진해", "경상·부산·대구·울산"),
    ("경상북도", "경주시"): ("경주", "경상·부산·대구·울산"),
    ("경상북도", "포항시 북구"): ("포항", "경상·부산·대구·울산"),
    ("경상북도", "포항시 남구"): ("포항", "경상·부산·대구·울산"),
    ("경상남도", "통영시"): ("통영", "경상·부산·대구·울산"),
    ("경상북도", "안동시"): ("안동", "경상·부산·대구·울산"),
    ("경상북도", "구미시"): ("구미", "경상·부산·대구·울산"),
    ("경상남도", "김해시"): ("김해", "경상·부산·대구·울산"),
    ("경상남도", "진주시"): ("진주", "경상·부산·대구·울산"),
    ("부산광역시", "기장군"): ("부산 기장", "경상·부산·대구·울산"),
    # 제주
    ("제주특별자치도", "제주시"): ("제주시", "제주"),
    ("제주특별자치도", "서귀포시"): ("서귀포", "제주"),
}

# Exact (sigungu, dong token) rules for Seoul
SEOUL_RULES = [
    ("마포구", ["연남"], "연남동"),
    ("마포구", ["망원"], "망원동"),
    ("마포구", ["합정"], "합정"),
    ("마포구", ["상암"], "상암동"),
    ("마포구", ["서교", "동교", "창전", "상수", "대흥", "노고산"], "홍대"),
    ("서대문구", ["신촌", "창천", "대현"], "신촌"),
    ("용산구", ["한남"], "한남동"),
    ("용산구", ["이태원"], "이태원"),
    ("용산구", ["용산2가", "용산동2가"], "해방촌"),
    ("용산구", ["한강로", "원효로"], "용산·삼각지"),
    ("성동구", ["성수"], "성수동·서울숲"),
    ("성동구", ["사근", "행당", "왕십리", "도선", "홍익"], "왕십리"),
    ("광진구", ["화양", "자양"], "건대"),
    ("중구", ["신당", "흥인", "무학"], "신당"),
    ("중구", ["을지로"], "을지로"),
    ("중구", ["명동", "충무로"], "명동"),
    ("중구", ["회현", "남창", "남대문로"], "남대문시장"),
    ("종로구", ["예지", "종로4가"], "광장시장"),
    ("종로구", ["혜화", "명륜", "이화동", "동숭"], "대학로"),
    ("종로구", ["삼청", "계동", "소격", "관훈"], "북촌"),
    ("종로구", ["사직", "체부", "누하", "적선", "당주", "내수"], "서촌"),
    ("종로구", ["종로5", "종로6"], "동대문"),
    ("종로구", ["낙원", "익선", "관수", "청진", "종로1", "종로2", "종로3"], "종로"),
    ("동대문구", ["제기", "신설", "전농"], "동대문"),
    ("강남구", ["역삼"], "강남역"),
    ("강남구", ["압구정", "신사"], "압구정"),
    ("서초구", ["잠원"], "압구정"),
    ("서초구", ["방배", "사당"], "사당"),
    ("동작구", ["사당", "남현"], "사당"),
    ("관악구", ["남현"], "사당"),
    ("관악구", ["신림", "서원", "신원", "서림", "신사"], "신림"),
    ("강남구", ["삼성", "대치"], "삼성동(코엑스)"),
    ("송파구", ["잠실", "송파", "석촌"], "잠실"),
    ("영등포구", ["여의"], "여의도"),
    ("영등포구", ["문래"], "문래동"),
    ("영등포구", ["영등포", "당산", "양평", "신길", "도림", "대림"], "영등포"),
    ("구로구", ["구로"], "구로디지털단지"),
    ("은평구", ["불광", "대조", "갈현", "연신내"], "연신내"),
    ("노원구", [""], "노원"),
]


def dist_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def classify_seoul(sigungu: str, dong: str, address: str) -> tuple[str, str] | None:
    hay = f"{dong} {address}"
    for gu, tokens, region in SEOUL_RULES:
        if sigungu != gu:
            continue
        for tok in tokens:
            if not tok or tok in hay:
                return (region, "서울")
    return None


def main():
    show_doc = json.loads(SHOW_PATH.read_text("utf-8"))
    comment_doc = json.loads(COMMENT_PATH.read_text("utf-8"))
    show_places = show_doc["places"]
    comment_places = comment_doc["places"]

    # 1. Classify all show_places and compute Seoul episode centroids
    seoul_centroids: dict[str, list[tuple[float, float]]] = collections.defaultdict(list)
    show_by_rank: dict[int, tuple[str, str]] = {}

    for sp in show_places:
        ep = sp["ep"]
        if sp.get("overseas"):
            sp["ttRegion"] = sp.get("epRegion", "")
            sp["ttGroup"] = OVERSEAS_EP_GROUP.get(ep, "해외")
            continue
        assert ep in EP_TO_REGION, f"Domestic episode {ep} ({sp.get('epRegion')}) missing from EP_TO_REGION!"
        reg, grp = EP_TO_REGION[ep]
        sp["ttRegion"] = reg
        sp["ttGroup"] = grp
        if sp.get("commentRank") is not None and sp["status"] == "mapped":
            show_by_rank[sp["commentRank"]] = (reg, grp)
        if grp == "서울" and isinstance(sp.get("lat"), (int, float)) and isinstance(sp.get("lon"), (int, float)):
            seoul_centroids[reg].append((sp["lat"], sp["lon"]))

    seoul_centers = {
        reg: (sum(x[0] for x in pts) / len(pts), sum(x[1] for x in pts) / len(pts))
        for reg, pts in seoul_centroids.items()
    }

    # 2. Classify all comment_places
    unclassified = []
    for cp in comment_places:
        sido = cp.get("sido", "")
        sigungu = cp.get("sigungu", "")
        dong = cp.get("dong", "")
        addr = cp.get("address", "")

        res = None
        if cp["rank"] in show_by_rank:
            res = show_by_rank[cp["rank"]]
        elif (sido, sigungu) in SIGUNGU_DIRECT:
            res = SIGUNGU_DIRECT[(sido, sigungu)]
        elif sido == "인천광역시":
            res = ("인천", "경기·인천")
        elif sido == "부산광역시":
            res = ("부산", "경상·부산·대구·울산")
        elif sido == "대전광역시":
            res = ("대전", "충청·대전·세종")
        elif sido == "세종특별자치시":
            res = ("세종", "충청·대전·세종")
        elif sido == "대구광역시":
            res = ("대구", "경상·부산·대구·울산")
        elif sido == "울산광역시":
            res = ("울산", "경상·부산·대구·울산")
        elif sido == "서울특별시":
            res = classify_seoul(sigungu, dong, addr)
            if not res and cp.get("lat") and cp.get("lon"):
                best = None
                best_d = 999.0
                for reg, (clat, clon) in seoul_centers.items():
                    d = dist_km(cp["lat"], cp["lon"], clat, clon)
                    if d < best_d:
                        best_d = d
                        best = reg
                if best and best_d <= 1.8:
                    res = (best, "서울")

        if res:
            cp["ttRegion"], cp["ttGroup"] = res
        else:
            cp["ttRegion"], cp["ttGroup"] = "", ""
            unclassified.append((cp["rank"], cp["name"], sido, sigungu, dong))

    # 3. Build canonical regions catalog in show_places.json
    ep_meta_map: dict[int, dict] = {}
    reg_show_places: dict[str, list[dict]] = collections.defaultdict(list)
    for sp in show_places:
        if sp.get("overseas"):
            continue
        reg = sp["ttRegion"]
        reg_show_places[reg].append(sp)
        ep = sp["ep"]
        if ep not in ep_meta_map:
            ep_meta_map[ep] = {
                "ep": ep,
                "epLabel": sp.get("epLabel") or f"EP.{ep}",
                "videoId": sp["videoId"],
                "epTitle": sp["epTitle"],
                "publishedAt": sp["publishedAt"],
                "ttRegion": reg,
                "ttGroup": sp["ttGroup"],
                "winners": [],
            }
        if sp["role"] == "winner" and sp["name"] not in ep_meta_map[ep]["winners"]:
            ep_meta_map[ep]["winners"].append(sp["name"])

    reg_comment_places: dict[str, list[dict]] = collections.defaultdict(list)
    for cp in comment_places:
        if cp["ttRegion"]:
            reg_comment_places[cp["ttRegion"]].append(cp)

    # Preserve existing enriched per-episode attributes if previously attributed
    prev_ep_extra: dict[int, dict] = {}
    for prev_reg in show_doc.get("regions", []):
        for ep_it in prev_reg.get("episodes", []):
            prev_ep_extra[int(ep_it["ep"])] = {
                k: ep_it[k]
                for k in ("result", "resultLabel", "resultNote", "specialTags", "guest", "commentPlacesCount", "commentMentionsTotal")
                if k in ep_it
            }
    master_path = ROOT / "data" / "episodes_master.json"
    if master_path.exists():
        master_doc = json.loads(master_path.read_text("utf-8"))
        for em in master_doc.get("episodes", []):
            prev_ep_extra[int(em["ep"])] = {
                k: em[k]
                for k in ("result", "resultLabel", "resultNote", "specialTags", "guest", "commentPlacesCount", "commentMentionsTotal")
                if k in em
            }

    canonical_regions = sorted({(v[0], v[1]) for v in EP_TO_REGION.values()}, key=lambda x: (x[1], x[0]))
    regions_out = []
    for reg, grp in canonical_regions:
        eps = sorted([e for e in ep_meta_map.values() if e["ttRegion"] == reg], key=lambda e: e["ep"])
        c_list = reg_comment_places.get(reg, [])
        s_list = reg_show_places.get(reg, [])
        show_only_cnt = sum(1 for s in s_list if s.get("status") == "mapped" and s.get("commentRank") is None)
        total_mentions = sum(c.get("mentions", 0) for c in c_list)
        total_authors = sum(c.get("authors", 0) for c in c_list)
        ep_items_out = []
        for e in eps:
            item = {
                "ep": e["ep"],
                "epLabel": e["epLabel"],
                "videoId": e["videoId"],
                "publishedAt": e["publishedAt"],
                "winners": e["winners"],
            }
            if e["ep"] in prev_ep_extra:
                item.update(prev_ep_extra[e["ep"]])
            ep_items_out.append(item)
        regions_out.append({
            "name": reg,
            "group": grp,
            "aliases": REGION_ALIASES.get(reg, []),
            "episodes": ep_items_out,
            "episodeCount": len(eps),
            "showCount": len(s_list),
            "commentCount": len(c_list),
            "totalPlaces": len(c_list) + show_only_cnt,
            "totalMentions": total_mentions,
            "totalAuthors": total_authors,
        })

    regions_out.sort(key=lambda r: (-r["totalMentions"], -r["commentCount"], -r["episodeCount"], r["name"]))
    show_doc["regions"] = regions_out

    SHOW_PATH.write_text(json.dumps(show_doc, ensure_ascii=False, indent=2), "utf-8")
    COMMENT_PATH.write_text(json.dumps(comment_doc, ensure_ascii=False, separators=(",", ":")), "utf-8")

    classified_cnt = sum(1 for c in comment_places if c["ttRegion"])
    print(f"Canonical domestic regions: {len(regions_out)} (total show_places mapped to regions: {sum(len(v) for v in reg_show_places.values())})")
    print(f"Comment places classified: {classified_cnt}/{len(comment_places)} ({classified_cnt/len(comment_places)*100:.1f}%), unclassified: {len(unclassified)}")
    print("Unclassified:", unclassified)
    print("\nTop 25 또간집 regions by totalMentions:")
    for i, r in enumerate(regions_out[:25], 1):
        print(f"  {i:2d}. {r['name']:12s} ({r['group']:11s}) | eps={r['episodeCount']} | comments={r['commentCount']:3d} | totalPlaces={r['totalPlaces']:3d} | mentions={r['totalMentions']:4d}")


if __name__ == "__main__":
    main()
