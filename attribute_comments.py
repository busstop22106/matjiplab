#!/usr/bin/env python3
"""Build data/episodes_master.json and attribute per-episode YouTube comments to comment_places.json."""

import argparse
import collections
import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EPISODES_PATH = ROOT / "data" / "episodes.json"
SHOW_PATH = ROOT / "data" / "show_places.json"
COMMENT_PATH = ROOT / "data" / "comment_places.json"
NAMU_PATH = ROOT / "data" / "namu_metadata.json"
MASTER_PATH = ROOT / "data" / "episodes_master.json"
DEFAULT_RAW_DIR = Path(
    "/Users/jino/.gemini/antigravity/brain/f7eb535f-f424-44a5-b2df-2202ea4fd0cb/scratch/comments_raw"
)

GENERIC_STOPWORDS = {
    "순대", "국밥", "칼국수", "짬뽕", "고기", "피자", "떡볶이", "식당", "카페", "집", "맛집",
    "빵집", "중국집", "치킨", "돈까스", "돈가스", "김밥", "분식", "냉면", "밀면", "우동", "소바",
    "초밥", "한식", "양식", "중식", "일식", "라면", "만두", "족발", "보쌈", "통닭", "곱창",
    "막창", "전골", "찌개", "갈비", "삼겹살", "구이", "회", "횟집", "본점", "지점", "직영점",
    "1호점", "2호점", "떡산", "미가", "가원", "부엌", "우정", "한성", "송정", "장터", "큰집",
}
# Note: 2-char distinctive restaurant names (e.g. 예돈, 담택, 코랏, 정각, 미가, 가원, 부엌)
# are still matched inside their OWN ttRegion using strict word-boundary patterns, whereas
# ultra-generic food category words like '순대' are skipped when isolated.
PURE_FOOD_WORDS = {
    "순대", "국밥", "칼국수", "짬뽕", "고기", "피자", "떡볶이", "식당", "카페", "집", "맛집",
    "빵집", "중국집", "치킨", "돈까스", "돈가스", "김밥", "분식", "냉면", "밀면", "우동", "소바",
    "초밥", "한식", "양식", "중식", "일식", "라면", "만두", "족발", "보쌈", "통닭", "곱창",
    "막창", "전골", "찌개", "갈비", "삼겹살", "구이", "회", "횟집", "본점", "지점", "직영점",
}

BRANCH_RE = re.compile(
    r"\s+(?:본점|직영점|지점|\d+호점|[가-힣A-Za-z0-9]{1,8}(?:본점|역점|구청점|점))$"
)
PAREN_RE = re.compile(r"\s*[\(\[（].*?[\)\]）]")
POSTPOSITIONS = (
    r"(?:은|는|이|가|을|를|에|서|에서|도|만|까지|부터|보다|으로|로|이랑|랑|하고|와|과|야|아|요|네|"
    r"집|점|본점|지점|직영점|추천|강추|진짜|존맛|최고|맛집)"
)

WITHDRAWN_EP_NOTES = {
    66: ("withdrawn", "🔒 1등 비공개", "1등 선정 후 업주 사양으로 비공개"),
    75: ("withdrawn", "⚠️ 1등 취소", "추천인 논란으로 1등 선정 취소 (EP.79 안양 재촬영)"),
}

SIDO_REGION_MAP = {
    "서울특별시": "서울",
    "경기도": "경기·인천",
    "인천광역시": "경기·인천",
    "강원특별자치도": "강원",
    "충청북도": "충청·대전·세종",
    "충청남도": "충청·대전·세종",
    "대전광역시": "충청·대전·세종",
    "세종특별자치시": "충청·대전·세종",
    "전북특별자치도": "전라·광주",
    "전라남도": "전라·광주",
    "광주광역시": "전라·광주",
    "전남광주통합특별시": "전라·광주",
    "경상북도": "경상·부산·대구·울산",
    "경상남도": "경상·부산·대구·울산",
    "부산광역시": "경상·부산·대구·울산",
    "대구광역시": "경상·부산·대구·울산",
    "울산광역시": "경상·부산·대구·울산",
    "제주특별자치도": "제주",
}


def load_classify_regions():
    spec = importlib.util.spec_from_file_location("classify_regions", ROOT / "classify_regions.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def strip_branch(name: str, region_stem_counts: dict[str, int]) -> str | None:
    no_paren = PAREN_RE.sub("", name).strip()
    m = BRANCH_RE.sub("", no_paren).strip()
    if m and m != no_paren and len(m.replace(" ", "")) >= 2 and m not in PURE_FOOD_WORDS:
        if region_stem_counts.get(m, 0) <= 1 or len(m.replace(" ", "")) >= 3:
            return m
    if no_paren != name and len(no_paren.replace(" ", "")) >= 2 and no_paren not in PURE_FOOD_WORDS:
        return no_paren
    return None


def compile_term_pattern(term: str, strict_right: bool = False) -> re.Pattern | None:
    clean = re.sub(r"\s+", " ", term or "").strip()
    compact_len = len(clean.replace(" ", ""))
    if compact_len <= 1 or clean in PURE_FOOD_WORDS:
        return None
    parts = [re.escape(tok) for tok in clean.split(" ")]
    body = r"\s*".join(parts)
    if compact_len == 2 or strict_right:
        # Strict left and Korean particle/punctuation right boundary
        pat = rf"(?<![가-힣A-Za-z0-9]){body}(?=$|[^가-힣A-Za-z0-9]|{POSTPOSITIONS})"
    elif compact_len == 3:
        pat = rf"(?<![가-힣A-Za-z0-9]){body}(?=$|[^가-힣A-Za-z0-9]|{POSTPOSITIONS}|[가-힣]{{1,2}}(?:$|[^가-힣]))"
    else:
        pat = rf"(?<![가-힣A-Za-z0-9]){body}"
    return re.compile(pat, re.IGNORECASE)


def build_place_matchers(places: list[dict], strict_short: bool = False) -> dict[int, list[re.Pattern]]:
    stem_counts_by_region: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for cp in places:
        reg = cp.get("ttRegion") or ""
        no_paren = PAREN_RE.sub("", cp["name"]).strip()
        stem = BRANCH_RE.sub("", no_paren).strip() or no_paren
        stem_counts_by_region[reg][stem] += 1

    matchers: dict[int, list[re.Pattern]] = {}
    for cp in places:
        reg = cp.get("ttRegion") or ""
        terms = [cp["name"]] + list(cp.get("aliases") or [])
        stripped = strip_branch(cp["name"], stem_counts_by_region[reg])
        if stripped:
            terms.append(stripped)
        # Dedup while preserving order
        seen_t = set()
        pats = []
        for t in terms:
            norm_t = re.sub(r"\s+", " ", (t or "")).strip()
            if not norm_t or norm_t.lower() in seen_t:
                continue
            seen_t.add(norm_t.lower())
            p = compile_term_pattern(norm_t, strict_right=strict_short)
            if p is not None:
                pats.append(p)
        matchers[cp["rank"]] = pats
    return matchers


def norm_quote(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def load_raw_comments(raw_dir: Path) -> dict[int, list[dict]]:
    by_ep: dict[int, list[dict]] = {}
    if not raw_dir.exists():
        return by_ep
    for path in sorted(raw_dir.glob("EP*_*.jsonl")):
        m = re.match(r"EP(\d+)_([A-Za-z0-9_-]+)\.jsonl$", path.name)
        if not m:
            continue
        ep = int(m.group(1))
        rows = []
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rows.append(json.loads(line))
        by_ep[ep] = rows
    return by_ep


def match_comments_to_candidates(
    comments: list[dict],
    cands: list[dict],
    matchers: dict[int, list[re.Pattern]],
) -> dict[int, tuple[int, int]]:
    """Return {rank: (mentions, unique_authors)} for comments matching cands."""
    counts: dict[int, list] = {cp["rank"]: [0, set()] for cp in cands}
    for c in comments:
        text = c.get("text") or ""
        if not text:
            continue
        author_key = c.get("author_id") or c.get("author") or c.get("id")
        for cp in cands:
            pats = matchers.get(cp["rank"], [])
            if any(p.search(text) for p in pats):
                counts[cp["rank"]][0] += 1
                counts[cp["rank"]][1].add(author_key)
    return {r: (m, len(auths)) for r, (m, auths) in counts.items() if m > 0}


def derive_hold_note(sp_list: list[dict]) -> str:
    for sp in sp_list:
        note = (sp.get("note") or "").strip()
        if note:
            first = note.split(",")[0].split(";")[0].strip()
            if len(first) <= 45:
                return first
            return "또간집 기준 미달 또는 재방문 예정으로 1등 보류"
    return "또간집 기준 미달로 1등 선정 보류"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build episodes_master.json & attribute comments per episode")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    args = parser.parse_args()

    cr = load_classify_regions()
    ep_to_region: dict[int, tuple[str, str]] = cr.EP_TO_REGION
    overseas_group: dict[int, str] = cr.OVERSEAS_EP_GROUP

    episodes_raw = json.loads(EPISODES_PATH.read_text(encoding="utf-8"))
    ep_by_vid = {e["videoId"]: e for e in episodes_raw}

    show_doc = json.loads(SHOW_PATH.read_text(encoding="utf-8"))
    comment_doc = json.loads(COMMENT_PATH.read_text(encoding="utf-8"))
    namu_meta = json.loads(NAMU_PATH.read_text(encoding="utf-8")) if NAMU_PATH.exists() else {}
    namu_eps = namu_meta.get("episodes") or {}
    show_places = show_doc["places"]
    comment_places = comment_doc["places"]

    # Group show_places by ep
    sp_by_ep: dict[int, list[dict]] = collections.defaultdict(list)
    for sp in show_places:
        sp_by_ep[int(sp["ep"])].append(sp)

    # Load collected raw comments
    raw_comments_by_ep = load_raw_comments(args.raw_dir)
    print(f"Loaded raw comment files for {len(raw_comments_by_ep)} episodes", flush=True)

    # Build matchers
    region_matchers = build_place_matchers(comment_places, strict_short=False)
    fallback_matchers = build_place_matchers(comment_places, strict_short=True)

    # Group comment_places by ttRegion and sido
    cp_by_region: dict[str, list[dict]] = collections.defaultdict(list)
    cp_by_sido: dict[str, list[dict]] = collections.defaultdict(list)
    for cp in comment_places:
        if cp.get("ttRegion"):
            cp_by_region[cp["ttRegion"]].append(cp)
        if cp.get("sido"):
            cp_by_sido[cp["sido"]].append(cp)

    # Pass 1: Match each domestic episode's comments against comment_places in that episode's ttRegion
    ep_place_stats: dict[int, dict[int, tuple[int, int]]] = collections.defaultdict(dict)
    place_ep_hits: dict[int, dict[int, tuple[int, int]]] = collections.defaultdict(dict)

    for ep in sorted(ep_to_region):
        reg, _ = ep_to_region[ep]
        comments = raw_comments_by_ep.get(ep, [])
        if not comments:
            continue
        cands = cp_by_region.get(reg, [])
        hits = match_comments_to_candidates(comments, cands, region_matchers)
        ep_place_stats[ep].update(hits)
        for rank, vals in hits.items():
            place_ep_hits[rank][ep] = vals

    # Pass 2: Quote-match + same-sido fallback ONLY for comment_places with 0 hits after Pass 1
    zero_places = [cp for cp in comment_places if not place_ep_hits.get(cp["rank"])]
    if zero_places:
        # Build normalized quote index per episode? Faster: test each zero_place quote or same-sido eps
        ep_by_broad: dict[str, list[int]] = collections.defaultdict(list)
        for ep, (reg, grp) in ep_to_region.items():
            if ep in raw_comments_by_ep:
                ep_by_broad[grp].append(ep)

        # Index normalized comment texts by ep for quote lookup
        ep_norm_texts: dict[int, list[tuple[str, str]]] = {}
        for ep, rows in raw_comments_by_ep.items():
            ep_norm_texts[ep] = [
                (norm_quote(r.get("text", "")), r.get("author_id") or r.get("author") or r.get("id"))
                for r in rows
                if r.get("text")
            ]

        for cp in zero_places:
            rank = cp["rank"]
            # 2a. Exact quote match across all collected episodes
            quotes = [norm_quote(q) for q in (cp.get("quotes") or []) if len(norm_quote(q)) >= 8]
            matched_eps_by_quote: set[int] = set()
            if quotes:
                for ep, ntexts in ep_norm_texts.items():
                    for qt in quotes:
                        if any(qt in txt for txt, _ in ntexts):
                            matched_eps_by_quote.add(ep)
                            break

            # 2b. Candidate episodes: quote-matched eps OR same broad region eps
            sido = cp.get("sido") or ""
            broad_grp = cp.get("ttGroup") or SIDO_REGION_MAP.get(sido, "")
            cand_eps = sorted(matched_eps_by_quote) if matched_eps_by_quote else ep_by_broad.get(broad_grp, [])

            for ep in cand_eps:
                comments = raw_comments_by_ep.get(ep, [])
                hits = match_comments_to_candidates(comments, [cp], fallback_matchers)
                if rank in hits:
                    ep_place_stats[ep][rank] = hits[rank]
                    place_ep_hits[rank][ep] = hits[rank]
                elif ep in matched_eps_by_quote:
                    # Quote confirmed this comment came from this episode even if place used an uncommon alias
                    ep_place_stats[ep][rank] = (1, 1)
                    place_ep_hits[rank][ep] = (1, 1)

    # Assemble canonical episodes_master.json covering EP.0..EP.115
    all_eps = sorted(set(sp_by_ep.keys()) | {0})
    master_episodes = []
    ep_meta_for_show: dict[int, dict] = {}

    for ep in all_eps:
        sps = sp_by_ep.get(ep, [])
        nm = namu_eps.get(str(ep), {})
        if ep == 0:
            vid = "KpQz81Yg7ao"
            vmeta = ep_by_vid.get(vid, {})
            tt_reg, tt_grp, overseas = "프롤로그", "서울", False
            title = vmeta.get("title") or "풍자가 각잡고 맛집 프로하면 생기는 일 | 또간집 EP.0"
            pub_date = (vmeta.get("publishedAt") or "2022-04-08")[:10]
            result, result_label, result_note = "prologue", "프롤로그", "또간집 파일럿·프롤로그 회차"
        else:
            sp0 = sps[0]
            vid = sp0["videoId"]
            vmeta = ep_by_vid.get(vid, {})
            overseas = bool(sp0.get("overseas"))
            if overseas:
                tt_reg = sp0.get("epRegion") or ""
                tt_grp = overseas_group.get(ep, "해외")
            else:
                tt_reg, tt_grp = ep_to_region[ep]
            title = sp0.get("epTitle") or vmeta.get("title") or f"또간집 EP.{ep}"
            pub_date = sp0.get("publishedAt") or (vmeta.get("publishedAt") or "")[:10]

            win_sps = [s for s in sps if s.get("role") == "winner"]
            if win_sps:
                w_names = []
                for w in win_sps:
                    if w["name"] not in w_names:
                        w_names.append(w["name"])
                result = "winner"
                result_label = "🏆 " + " · ".join(w_names)
                result_note = next((w.get("note", "") for w in win_sps if w.get("note")), "") or nm.get("namuResultNote", "")
            elif ep in WITHDRAWN_EP_NOTES:
                result, result_label, fallback_note = WITHDRAWN_EP_NOTES[ep]
                result_note = nm.get("namuResultNote") or fallback_note
            else:
                result = "hold"
                result_label = "⏸ 1등 보류"
                result_note = nm.get("namuResultNote") or derive_hold_note(sps)

        winners = [
            {
                "name": s["name"],
                "matchedName": s.get("matchedName"),
                "commentRank": s.get("commentRank"),
                "menus": s.get("menus") or [],
                "category": s.get("category") or "",
                "address": s.get("address") or "",
                "status": s.get("status") or "",
            }
            for s in sps
            if s.get("role") == "winner"
        ]
        featured = [
            {
                "name": s["name"],
                "matchedName": s.get("matchedName"),
                "commentRank": s.get("commentRank"),
                "menus": s.get("menus") or [],
                "category": s.get("category") or "",
                "address": s.get("address") or "",
                "status": s.get("status") or "",
            }
            for s in sps
            if s.get("role") != "winner"
        ]

        hits_map = ep_place_stats.get(ep, {})
        c_places_cnt = len(hits_map)
        c_mentions_total = sum(m for m, _ in hits_map.values())
        collected_cnt = len(raw_comments_by_ep.get(ep, []))
        total_yt_comments = int(vmeta.get("commentCount") or collected_cnt)

        ep_record = {
            "ep": ep,
            "epLabel": f"EP.{ep}",
            "videoId": vid,
            "title": title,
            "publishedAt": pub_date,
            "ttRegion": tt_reg,
            "ttGroup": tt_grp,
            "overseas": overseas,
            "result": result,
            "resultLabel": result_label,
            "resultNote": result_note,
            "specialTags": nm.get("specialTags") or [],
            "guest": nm.get("guest"),
            "namuCuisine": nm.get("namuCuisine"),
            "namuMenus": nm.get("namuMenus") or [],
            "winners": winners,
            "featured": featured,
            "commentCountTotal": total_yt_comments,
            "collectedComments": collected_cnt,
            "commentPlacesCount": c_places_cnt,
            "commentMentionsTotal": c_mentions_total,
        }
        master_episodes.append(ep_record)
        ep_meta_for_show[ep] = ep_record

    # Attach byEpisode & primaryEp to comment_places.json
    with_by_ep = 0
    for cp in comment_places:
        rank = cp["rank"]
        hits = place_ep_hits.get(rank, {})
        by_ep_list = []
        for ep, (mentions, authors) in hits.items():
            em = ep_meta_for_show.get(ep)
            if not em:
                continue
            by_ep_list.append({
                "ep": ep,
                "epLabel": em["epLabel"],
                "videoId": em["videoId"],
                "ttRegion": em["ttRegion"],
                "mentions": mentions,
                "authors": authors,
            })
        by_ep_list.sort(key=lambda x: (-x["mentions"], -x["authors"], x["ep"]))
        cp["byEpisode"] = by_ep_list
        cp["primaryEp"] = by_ep_list[0]["ep"] if by_ep_list else None
        if by_ep_list:
            with_by_ep += 1

    # Enrich show_places.json regions[].episodes & top-level rules
    for reg in show_doc.get("regions", []):
        for ep_item in reg.get("episodes", []):
            em = ep_meta_for_show.get(ep_item["ep"])
            if not em:
                continue
            ep_item["result"] = em["result"]
            ep_item["resultLabel"] = em["resultLabel"]
            ep_item["resultNote"] = em["resultNote"]
            ep_item["specialTags"] = em["specialTags"]
            ep_item["guest"] = em["guest"]
            ep_item["commentPlacesCount"] = em["commentPlacesCount"]
            ep_item["commentMentionsTotal"] = em["commentMentionsTotal"]

    if namu_meta.get("rules"):
        show_doc["rules"] = namu_meta["rules"]

    # Build episodes_master.json
    result_counts = collections.Counter(e["result"] for e in master_episodes)
    master_doc = {
        "meta": {
            "episodesTotal": len(master_episodes),
            "domesticRegular": sum(1 for e in master_episodes if e["ep"] > 0 and not e["overseas"]),
            "overseas": sum(1 for e in master_episodes if e["overseas"]),
            "withCommentsCollected": sum(1 for e in master_episodes if e["collectedComments"] > 0),
            "totalCollectedComments": sum(e["collectedComments"] for e in master_episodes),
            "results": dict(result_counts),
            "commentPlacesAttributed": with_by_ep,
            "commentPlacesTotal": len(comment_places),
            "namuSourceUrl": namu_meta.get("sourceUrl", ""),
        },
        "rules": namu_meta.get("rules") or [],
        "specialVideos": namu_meta.get("specialVideos") or [],
        "episodes": master_episodes,
    }

    MASTER_PATH.write_text(json.dumps(master_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    SHOW_PATH.write_text(json.dumps(show_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    COMMENT_PATH.write_text(json.dumps(comment_doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # Audit report
    print("\n=== AUDIT SUMMARY ===")
    print(f"Total episodes_master: {len(master_episodes)} (expected 116)")
    print(f"Results breakdown: {dict(result_counts)}")
    print(f"Collected top-level comments: {master_doc['meta']['totalCollectedComments']:,} across {master_doc['meta']['withCommentsCollected']} episodes")
    pct = (with_by_ep / len(comment_places) * 100) if comment_places else 0.0
    print(f"comment_places with byEpisode: {with_by_ep}/{len(comment_places)} ({pct:.1f}%)")

    spot_eps = [7, 21, 32, 35, 58, 64, 66, 75, 97, 114, 115]
    print("\nSpot-check episodes:")
    for ep in spot_eps:
        em = ep_meta_for_show.get(ep)
        if not em:
            continue
        top_hits = sorted(ep_place_stats.get(ep, {}).items(), key=lambda kv: (-kv[1][0], kv[0]))[:5]
        cp_by_r = {c["rank"]: c["name"] for c in comment_places}
        top_str = ", ".join(f"{cp_by_r[r]}({m}회)" for r, (m, _) in top_hits)
        print(
            f"  {em['epLabel']:6s} [{em['ttRegion']:5s}] {em['result']:9s} {em['resultLabel']:16s} | "
            f"collected={em['collectedComments']:4d} | matchedPlaces={em['commentPlacesCount']:3d} | top: {top_str}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
