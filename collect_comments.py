#!/usr/bin/env python3
"""Collect all top-level comments (+ up to 5 preview replies each)
for every 또간집 episode. Resumable: skips videos already collected.
Output: data/comments/<videoId>.jsonl, one comment per line.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path.home() / "workspace/custom-connectors/custom.youtube/bin"))
from yt_api import call

DATA = Path(__file__).parent / "data"
OUT = DATA / "comments"
OUT.mkdir(parents=True, exist_ok=True)


def slim(snippet, video_id, parent_id=None):
    return {
        "videoId": video_id,
        "parentId": parent_id,
        "author": snippet.get("authorDisplayName"),
        "authorChannelId": (snippet.get("authorChannelId") or {}).get("value"),
        "text": snippet.get("textOriginal"),
        "likeCount": snippet.get("likeCount", 0),
        "publishedAt": snippet.get("publishedAt"),
        "updatedAt": snippet.get("updatedAt"),
    }


def collect_video(video_id):
    rows = []
    page = None
    pages = 0
    while True:
        params = {
            "part": "snippet,replies",
            "videoId": video_id,
            "maxResults": 100,
            "order": "time",
            "textFormat": "plainText",
        }
        if page:
            params["pageToken"] = page
        res = call("commentThreads", params)
        pages += 1
        for thread in res.get("items", []):
            top = thread["snippet"]["topLevelComment"]
            row = slim(top["snippet"], video_id)
            row["commentId"] = top["id"]
            row["totalReplyCount"] = thread["snippet"].get("totalReplyCount", 0)
            rows.append(row)
            for reply in (thread.get("replies") or {}).get("comments", []):
                r = slim(reply["snippet"], video_id, parent_id=top["id"])
                r["commentId"] = reply["id"]
                rows.append(r)
        page = res.get("nextPageToken")
        if not page:
            break
        time.sleep(0.05)
    return rows, pages


def main():
    episodes = json.loads((DATA / "episodes.json").read_text(encoding="utf-8"))
    total_pages = 0
    total_rows = 0
    done = 0
    for ep in episodes:
        vid = ep["videoId"]
        out = OUT / f"{vid}.jsonl"
        if out.exists():
            done += 1
            continue
        try:
            rows, pages = collect_video(vid)
        except RuntimeError as e:
            msg = str(e)
            if "commentsDisabled" in msg or "disabled" in msg.lower():
                print(f"[댓글 꺼짐] {ep['title'][:50]}", flush=True)
                out.write_text("", encoding="utf-8")
                done += 1
                continue
            print(f"[오류] {vid} {ep['title'][:50]}: {msg[:300]}", flush=True)
            raise
        with out.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        total_pages += pages
        total_rows += len(rows)
        done += 1
        print(f"[{done}/{len(episodes)}] {ep['title'][:45]} | 수집 {len(rows):,}개 (페이지 {pages}) 누적 {total_rows:,}개", flush=True)
    print(f"완료: 영상 {done}개, 이번 실행 수집 {total_rows:,}개, API 페이지 {total_pages} (쿼터 약 {total_pages}유닛)")


if __name__ == "__main__":
    main()
