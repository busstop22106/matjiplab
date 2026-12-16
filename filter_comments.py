#!/usr/bin/env python3
"""Apply the medium recommendation-pattern filter to ALL collected comments.

Reads data/comments/<videoId>.jsonl, writes data/filtered.jsonl keeping the
original fields plus videoTitle (episode title = region context hint).
Filter logic is imported from sample_filter.py (the measured medium filter:
17.1% pass rate on a 2,000-comment sample, 2026-12-14).
"""
import json
from collections import Counter
from pathlib import Path

from sample_filter import passes

BASE = Path(__file__).parent
DATA = BASE / "data"


def main():
    episodes = {e["videoId"]: e.get("title", "")
                for e in json.loads((DATA / "episodes.json").read_text(encoding="utf-8"))}
    total = kept = dupes = 0
    seen_ids = set()
    per_video = Counter()
    chars = 0
    with (DATA / "filtered.jsonl").open("w", encoding="utf-8") as out:
        for f in sorted((DATA / "comments").glob("*.jsonl")):
            with f.open(encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    r = json.loads(line)
                    total += 1
                    if r.get("commentId") in seen_ids:
                        dupes += 1
                        continue
                    seen_ids.add(r.get("commentId"))
                    if not passes(r.get("text")):
                        continue
                    r["videoTitle"] = episodes.get(r.get("videoId"), "")
                    out.write(json.dumps(r, ensure_ascii=False) + "\n")
                    kept += 1
                    per_video[r.get("videoId")] += 1
                    chars += len(r.get("text") or "")
    print(f"전체 {total:,}개(중복 {dupes}개 제거) 중 필터 통과 {kept:,}개 "
          f"({kept/total:.1%})")
    print(f"통과 댓글 본문 총 {chars:,}자, 평균 {chars/max(kept,1):.0f}자")
    print(f"영상 {len(per_video)}개에서 통과, 영상당 평균 {kept/max(len(per_video),1):.0f}개")
    print(f"출력: {DATA / 'filtered.jsonl'}")


if __name__ == "__main__":
    main()
