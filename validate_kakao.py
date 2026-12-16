#!/usr/bin/env python3
"""Aggregate extracted place mentions and validate them via Kakao Local API.

Prepared 2026-12-15 while Gemini extraction waits for the free-tier reset,
so validation can start immediately once extraction finishes and a Kakao
REST API key is connected as the `custom.kakao` credential
(Authorization: KakaoAK <key>, host dapi.kakao.com).

Usage:
    python3 validate_kakao.py --aggregate-only   # candidates from current data
    python3 validate_kakao.py                    # + Kakao keyword search (resumable)
    python3 validate_kakao.py --limit 20         # small test batch

Ranking basis: basis in {experience, recommendation} only.
Score: unique authors mentioning, like-weighted tiebreak; negative
mentions counted separately and subtracted from the mention count.
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request  # noqa: E402

BASE = Path(__file__).parent
DATA = BASE / "data"
ENDPOINT = "https://dapi.kakao.com/v2/local/search/keyword.json"
CREDENTIAL = "custom.kakao"
ALLOWED_HOSTS = ["dapi.kakao.com"]
RANKING_BASIS = {"experience", "recommendation"}


def norm(s: str) -> str:
    return re.sub(r"[\s\-_·.]", "", (s or "").lower())


def aggregate():
    comments = {}
    for line in open(DATA / "filtered.jsonl", encoding="utf-8"):
        c = json.loads(line)
        comments[c["commentId"]] = c

    groups = {}
    for line in open(DATA / "extracted.jsonl", encoding="utf-8"):
        row = json.loads(line)
        comment = comments.get(row["commentId"], {})
        for p in row.get("places", []):
            if p.get("basis") not in RANKING_BASIS:
                continue
            key = (norm(p["name"]), norm(p.get("region", "")))
            g = groups.setdefault(key, {
                "name": p["name"], "region": p.get("region", ""),
                "mentions": 0, "negative": 0, "authors": set(),
                "likes": 0, "menus": Counter(), "quotes": [],
                "videos": set(),
            })
            if p.get("sentiment") == "negative":
                g["negative"] += 1
                continue
            g["mentions"] += 1
            g["authors"].add(comment.get("authorChannelId") or row["commentId"])
            g["likes"] += comment.get("likeCount", 0)
            if p.get("menu"):
                g["menus"][p["menu"]] += 1
            if p.get("quote") and len(g["quotes"]) < 3:
                g["quotes"].append(p["quote"])
            g["videos"].add(row["videoId"])

    candidates = []
    for g in groups.values():
        if g["mentions"] == 0:
            continue
        candidates.append({
            "name": g["name"], "region": g["region"],
            "mentions": g["mentions"], "negative": g["negative"],
            "unique_authors": len(g["authors"]), "likes": g["likes"],
            "menus": [m for m, _ in g["menus"].most_common(3)],
            "quotes": g["quotes"], "video_count": len(g["videos"]),
            "query": f"{g['region']} {g['name']}".strip(),
        })
    candidates.sort(key=lambda c: (-c["unique_authors"], -c["mentions"], -c["likes"]))
    return candidates


def best_match(candidate, documents):
    """Pick the Kakao place whose name best matches, preferring food/cafe."""
    best, best_score = None, 0.0
    for d in documents:
        score = SequenceMatcher(None, norm(candidate["name"]), norm(d["place_name"])).ratio()
        if norm(candidate["name"]) in norm(d["place_name"]):
            score = max(score, 0.9)
        if d.get("category_group_code") in ("FD6", "CE7"):
            score += 0.05
        if score > best_score:
            best, best_score = d, score
    return best, round(best_score, 3)


def kakao_search(query):
    url = ENDPOINT + "?" + urllib.parse.urlencode({"query": query, "size": 5})
    # Stored credential value includes the "KakaoAK " prefix, so the bare
    # surrogate header swaps to the full Authorization value Kakao expects.
    request = urllib.request.Request(url)
    add_surrogate_to_request(request, CREDENTIAL, allowed_hosts=ALLOWED_HOSTS)
    with urllib.request.urlopen(request, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8")).get("documents", [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aggregate-only", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    candidates = aggregate()
    out = DATA / "candidates.jsonl"
    with open(out, "w", encoding="utf-8") as f:
        for c in candidates:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(f"candidates: {len(candidates)} -> {out}")
    for c in candidates[:10]:
        print(f"  {c['unique_authors']:>3} authors  {c['name']} ({c['region']})")
    if args.aggregate_only:
        print(f"Kakao calls needed for full validation: ~{len(candidates)} "
              f"(free quota 100,000/day for keyword search)")
        return

    done_path = DATA / "places_validated.jsonl"
    done = set()
    if done_path.exists():
        for line in open(done_path, encoding="utf-8"):
            done.add(json.loads(line)["query"])
    todo = [c for c in candidates if c["query"] not in done]
    if args.limit:
        todo = todo[: args.limit]
    print(f"validating {len(todo)} (already done: {len(done)})")
    with open(done_path, "a", encoding="utf-8") as f:
        for i, c in enumerate(todo, 1):
            docs = kakao_search(c["query"])
            match, score = best_match(c, docs)
            f.write(json.dumps({**c, "kakao": match, "match_score": score},
                               ensure_ascii=False) + "\n")
            f.flush()
            if i % 100 == 0:
                print(f"  {i}/{len(todo)}")
            time.sleep(0.05)  # stay well under rate limits
    print("done")


if __name__ == "__main__":
    main()
