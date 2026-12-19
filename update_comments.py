#!/usr/bin/env python3
"""Zero-token periodic pipeline:
1. Collect YouTube comments via yt-dlp (collect_episode_comments.py)
2. Re-attribute comments to comment_places.json & episodes_master.json (attribute_comments.py)
3. Enrich unmatched show_places.json entries from raw comments
4. Rebuild index.html & map.html (build_map.py)
"""

import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SHOW_PATH = ROOT / "data" / "show_places.json"
COMMENT_PATH = ROOT / "data" / "comment_places.json"
DEFAULT_RAW_DIR = Path(
    "/Users/jino/.gemini/antigravity/brain/f7eb535f-f424-44a5-b2df-2202ea4fd0cb/scratch/comments_raw"
)
DEFAULT_NAVER_KEY = "c2w449v6z3"

STOPWORDS = {
    "순대", "국밥", "칼국수", "짬뽕", "고기", "피자", "떡볶이", "식당", "카페", "맛집",
    "빵집", "중국집", "치킨", "돈까스", "돈가스", "김밥", "분식", "냉면", "밀면", "우동",
    "초밥", "한식", "양식", "중식", "일식", "라면", "만두", "족발", "보쌈", "통닭", "곱창",
    "막창", "전골", "찌개", "갈비", "삼겹살", "구이", "횟집", "본점", "지점", "직영점",
    "한양", "우정", "한성", "송정", "장터", "큰집", "미가", "가원", "부엌", "이모네", "할매",
}

SPECIAL_ALIASES = {
    "돈가스갤러리": ["돈까스갤러리", "돈가스갤러리"],
    "남대문 막내회집": ["남대문막내회집", "막내회집"],
    "3시 50분 순대": ["3시50분순대", "3시50분"],
    "광평 평양냉면갈비": ["광평평양냉면갈비", "광평"],
    "원조이모네연탄불곱창": ["원조이모네연탄불곱창", "이모네연탄불곱창"],
    "대흥양다리바베큐": ["대흥양다리바베큐", "대흥양다리"],
    "원조홍두깨칼국수": ["원조홍두깨칼국수", "홍두깨"],
}


def norm(x: str) -> str:
    return "".join(ch for ch in (x or "").lower() if ch.isalnum())


def dist_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot((a[0] - b[0]) * 111.0, (a[1] - b[1]) * 88.0)


def build_stems(name: str) -> list[str]:
    if name in SPECIAL_ALIASES:
        return SPECIAL_ALIASES[name]
    clean = re.sub(r"\s*[\(\[].*?[\)\]]", "", name).strip()
    nospace = clean.replace(" ", "")
    stems: list[str] = []
    if len(nospace) >= 2 and nospace not in STOPWORDS:
        stems.append(nospace)
    for suf in ("본점", "직영점", "지점", "포차", "회집", "횟집", "식당", "부대찌개", "양곱창", "버거", "레스토랑"):
        if clean.endswith(suf):
            stem = clean[: -len(suf)].strip().replace(" ", "")
            if len(stem) >= 3 and stem not in STOPWORDS and stem not in stems:
                stems.append(stem)
    return stems


def enrich_show_places(raw_dir: Path) -> int:
    s_data = json.loads(SHOW_PATH.read_text(encoding="utf-8"))
    c_data = json.loads(COMMENT_PATH.read_text(encoding="utf-8"))
    comments_places = c_data["places"]

    raw_by_ep: dict[int, list[dict]] = {}
    for p in sorted(raw_dir.glob("EP*_*.jsonl")):
        ep = int(p.name[2:5])
        raw_by_ep[ep] = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]

    updated = 0
    for sp in s_data["places"]:
        if sp.get("overseas") or not isinstance(sp.get("lat"), (int, float)):
            continue
        wn = norm(sp["name"])
        matched = False
        for cp in comments_places:
            cn = norm(cp["name"])
            d = dist_km((sp["lat"], sp["lon"]), (cp["lat"], cp["lon"]))
            if (cn == wn and d < 0.25) or (len(wn) >= 4 and len(cn) >= 4 and (wn in cn or cn in wn) and d < 0.5):
                matched = True
                break
        if matched:
            for k in ("authors", "mentions", "quotes", "byEpisode", "primaryEp"):
                sp.pop(k, None)
            continue

        ep = sp.get("ep")
        rows = raw_by_ep.get(ep, [])
        stems = build_stems(sp["name"])
        if not stems or not rows:
            continue
        authors = set()
        mentions = 0
        quotes: list[str] = []
        for r in rows:
            raw_txt = (r.get("text") or "").strip()
            compact = raw_txt.replace(" ", "")
            if any(st in compact for st in stems):
                mentions += 1
                authors.add(r.get("author") or r.get("author_id") or str(mentions))
                if len(quotes) < 3 and 8 <= len(raw_txt) <= 180 and raw_txt not in quotes:
                    quotes.append(raw_txt)
        if len(authors) >= 3:
            sp["authors"] = len(authors)
            sp["mentions"] = mentions
            sp["quotes"] = quotes
            sp["primaryEp"] = ep
            sp["byEpisode"] = [{
                "ep": ep,
                "epLabel": sp.get("epLabel") or f"EP.{ep}",
                "ttRegion": sp.get("ttRegion") or sp.get("epRegion") or "",
                "authors": len(authors),
                "mentions": mentions,
            }]
            updated += 1

    SHOW_PATH.write_text(json.dumps(s_data, ensure_ascii=False, indent=2), encoding="utf-8")
    return updated


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Zero-token YouTube comment refresh & map rebuild")
    ap.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--ep", type=int, nargs="*", help="Only re-collect specific episode numbers")
    ap.add_argument("--skip-collect", action="store_true", help="Skip yt-dlp download and only re-aggregate/rebuild")
    ap.add_argument("--no-force", action="store_true", help="Only collect episodes not yet in raw-dir")
    ap.add_argument("--naver-key", default=DEFAULT_NAVER_KEY)
    args = ap.parse_args()

    if not args.skip_collect:
        cmd = [
            sys.executable, "collect_episode_comments.py",
            "--out-dir", str(args.raw_dir),
            "--workers", str(args.workers),
        ]
        if not args.no_force:
            cmd.append("--force")
        if args.ep:
            cmd.extend(["--ep", *[str(e) for e in args.ep]])
        run(cmd)

    run([sys.executable, "attribute_comments.py", "--raw-dir", str(args.raw_dir)])
    enriched = enrich_show_places(args.raw_dir)
    print(f"Enriched {enriched} unmatched show_places entries from raw comments")

    run([sys.executable, "build_map.py", "map.html", "--inline", "--naver-key", args.naver_key])
    run([sys.executable, "build_map.py", "index.html", "--naver-key", args.naver_key])
    print("Done! Commit and push data/comment_places.json, data/episodes_master.json, data/show_places.json, index.html, map.html to deploy.")


if __name__ == "__main__":
    main()
