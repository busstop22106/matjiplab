#!/usr/bin/env python3
"""Sample measurement for stage-2 extraction.

Loads all collected comments, draws a random sample, applies a keyword
pattern filter for 'looks like a restaurant recommendation', and reports
the pass rate + examples + token-size estimate for LLM extraction.
Does NOT call any LLM.
"""
import json
import random
import re
import statistics
from pathlib import Path

DATA = Path(__file__).parent / "data"
COMMENTS = DATA / "comments"
SAMPLE_N = 2000
SEED = 42

# Recommendation-signal patterns. A comment passes if any matches.
PATTERNS = [
    r"추천", r"강추", r"찐맛집", r"인생맛집", r"맛집이에요", r"맛집입니다",
    r"가보세요", r"가보셔", r"가봐요", r"가보길", r"꼭\s*가", r"여기\s*가",
    r"가세요", r"가셔요", r"오세요", r"오셔요", r"들러보", r"들려보",
    r"방문해\s*보", r"드셔보", r"드셔\s*보", r"먹어보세요", r"먹어봐",
    r"맛있", r"맛잇", r"존맛", r"꿀맛", r"JMT", r"jmt",
    r"가봐야", r"먹으러\s*가", r"꼭\s*드셔", r"꼭\s*먹어", r"한\s*번\s*가보",
    r"단골", r"또\s*가고\s*싶", r"재방문", r"웨이팅",
    r"여기\s*(진짜|정말|완전)?\s*(맛|좋|괜찮)", r"맛도리",
]
FILTER = re.compile("|".join(PATTERNS))

# Pure requests ("find me a place in X") carry no specific place to extract.
REQUEST = re.compile(r"(맛집|식당|카페|집)\s*(좀\s*)?(찾아|추천해|알려|소개해)\s*(줘|주세요|주세여|주세요요|바랍니다)")
REQUEST2 = re.compile(r"(와주세요|와주세여|해주세요|해줘요?)\s*$")

# Suspicious-reject detector: mentions a place-ish noun + positive word
# but did not pass the filter -> potential false negatives to eyeball.
PLACEISH = re.compile(r"(동|역|시장|거리|골목|식당|카페|집|당|관|원|점)\b|에서|에\s*있는")
POSITIVE = re.compile(r"맛있|좋아|좋음|괜찮|유명|최고|대박|짱")


def is_list_comment(text: str) -> bool:
    """Place-list comments ('-라키\\n-골목안채...') often have no keywords
    but are high-value; pass them regardless."""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    dash = [l for l in lines if l.startswith(("-", "•", "·", "*"))]
    return len(dash) >= 3


def passes(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 4:
        return False
    if is_list_comment(t):
        return True
    if not FILTER.search(t):
        return False
    # Drop pure requests with no other recommendation signal beyond 추천해/찾아줘
    if REQUEST.search(t) and not re.search(r"가보|드셔|먹어|맛있|단골|존맛|강추", t):
        return False
    return True


def main():
    files = sorted(COMMENTS.glob("*.jsonl"))
    per_video = {}
    rows = []
    for f in files:
        n = 0
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                r = json.loads(line)
                rows.append(r)
                n += 1
        per_video[f.stem] = n

    empty = [v for v, n in per_video.items() if n == 0]
    counts = sorted(per_video.values())
    print(f"영상 파일: {len(files)}개, 빈 파일: {len(empty)}개 {empty}")
    print(f"총 댓글: {len(rows):,}개")
    if counts:
        print(f"영상별 댓글: 최소 {counts[0]:,}, 중앙값 {statistics.median(counts):,.0f}, "
              f"평균 {statistics.mean(counts):,.0f}, 최대 {counts[-1]:,}")
        top = max(per_video, key=per_video.get)
        bottom = min((v for v in per_video if per_video[v] > 0), key=per_video.get, default=None)
        print(f"최다 영상: {top} ({per_video[top]:,}개), 최소(비어있지 않음): {bottom} ({per_video[bottom]:,}개)")

    lens = [len(r.get("text") or "") for r in rows]
    print(f"댓글 길이(자): 평균 {statistics.mean(lens):.1f}, 중앙값 {statistics.median(lens):.0f}, "
          f"90백분위 {sorted(lens)[int(len(lens)*0.9)]}")

    random.seed(SEED)
    sample = random.sample(rows, min(SAMPLE_N, len(rows)))
    passed = [r for r in sample if passes(r.get("text"))]
    rejected = [r for r in sample if not passes(r.get("text"))]
    rate = len(passed) / len(sample)
    print(f"\n샘플 {len(sample):,}개 중 필터 통과 {len(passed):,}개 ({rate:.1%})")

    plen = [len(r.get("text") or "") for r in passed]
    if plen:
        print(f"통과 댓글 평균 길이: {statistics.mean(plen):.1f}자")
    est_n = rate * len(rows)
    est_chars = est_n * (statistics.mean(plen) if plen else 0)
    # Korean text ~1.5-2.5 chars/token for typical tokenizers; report a range.
    print(f"전체 적용 시 예상 통과: 약 {est_n:,.0f}개, 본문 약 {est_chars:,.0f}자")
    print(f"입력 토큰 추정(본문만): 약 {est_chars/2.5:,.0f}~{est_chars/1.5:,.0f} 토큰 "
          f"(프롬프트/메타데이터 오버헤드 별도, 배치당 시스템 프롬프트 반복 포함 시 증가)")

    print("\n--- 통과 샘플 10개 ---")
    for r in passed[:10]:
        print(f"[{r['videoId']}] 좋아요 {r.get('likeCount',0)} | {(r.get('text') or '')[:160]!r}")

    suspicious = [r for r in rejected
                  if PLACEISH.search(r.get("text") or "") and POSITIVE.search(r.get("text") or "")
                  and len(r.get("text") or "") >= 10]
    print(f"\n--- 탈락 중 추천으로 보일 수 있는 후보: {len(suspicious)}개 (샘플 내 {len(suspicious)/len(sample):.1%}) ---")
    for r in suspicious[:10]:
        print(f"[{r['videoId']}] 좋아요 {r.get('likeCount',0)} | {(r.get('text') or '')[:160]!r}")


if __name__ == "__main__":
    main()
