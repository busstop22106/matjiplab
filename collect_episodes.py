#!/usr/bin/env python3
"""Collect 또간집 episode list + comment counts from 스튜디오 수제 channel."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.home() / "workspace/custom-connectors/custom.youtube/bin"))
from yt_api import call

CHANNEL_ID = "UC4ZA57iJrf73bJlApKFeLRw"  # 스튜디오 수제
DATA = Path(__file__).parent / "data"


def main():
    ch = call("channels", {"part": "contentDetails,statistics,snippet", "id": CHANNEL_ID})
    item = ch["items"][0]
    uploads = item["contentDetails"]["relatedPlaylists"]["uploads"]
    stats = item["statistics"]
    print(f"채널: {item['snippet']['title']} / 구독자 {stats.get('subscriberCount')} / 전체 영상 {stats.get('videoCount')}")

    videos = []
    page = None
    while True:
        params = {"part": "snippet", "playlistId": uploads, "maxResults": 50}
        if page:
            params["pageToken"] = page
        res = call("playlistItems", params)
        for it in res["items"]:
            sn = it["snippet"]
            videos.append({
                "videoId": sn["resourceId"]["videoId"],
                "title": sn["title"],
                "publishedAt": sn["publishedAt"],
            })
        page = res.get("nextPageToken")
        if not page:
            break
    print(f"업로드 영상 수집: {len(videos)}개")

    episodes = [v for v in videos if "또간집" in v["title"]]
    print(f"제목에 '또간집' 포함: {len(episodes)}개")

    # statistics in batches of 50
    by_id = {v["videoId"]: v for v in episodes}
    ids = list(by_id)
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        res = call("videos", {"part": "statistics", "id": ",".join(batch)})
        for it in res["items"]:
            st = it["statistics"]
            v = by_id[it["id"]]
            v["commentCount"] = int(st.get("commentCount", 0))
            v["viewCount"] = int(st.get("viewCount", 0))
            v["likeCount"] = int(st.get("likeCount", 0))

    episodes.sort(key=lambda v: v["publishedAt"])
    total_comments = sum(v.get("commentCount", 0) for v in episodes)
    print(f"또간집 영상 댓글 총합: {total_comments:,}개")

    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "episodes.json").write_text(
        json.dumps(episodes, ensure_ascii=False, indent=2), encoding="utf-8")
    (DATA / "all_uploads.json").write_text(
        json.dumps(videos, ensure_ascii=False, indent=2), encoding="utf-8")

    top = sorted(episodes, key=lambda v: -v.get("commentCount", 0))[:5]
    print("댓글 많은 순 TOP5:")
    for v in top:
        print(f"  {v['commentCount']:>7,}개 | {v['title'][:60]}")
    print("최신 3개:")
    for v in episodes[-3:]:
        print(f"  {v['publishedAt'][:10]} | 댓글 {v.get('commentCount', 0):,}개 | {v['title'][:60]}")


if __name__ == "__main__":
    main()
