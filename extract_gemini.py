#!/usr/bin/env python3
"""Stage-2 extraction: pull restaurant mentions out of filtered comments
with Gemini 2.5 Flash-Lite.

Input : data/filtered.jsonl  (from filter_comments.py)
Output: data/extracted.jsonl (one line per comment: commentId, videoId,
        places[{name, region, menu, sentiment, quote}])
        data/extract_usage.jsonl (per-request usageMetadata + cost estimate)
        data/extract_failed.jsonl (batches that failed after retries)

Resumable: commentIds already in extracted.jsonl are skipped on re-run.

Auth: custom.gemini connector credential, injected as a surrogate header
(x-goog-api-key) on approved egress to generativelanguage.googleapis.com.
The real key never appears in this process, files, or logs.

Usage:
    python3 extract_gemini.py --dry-run          # show request shape, no call
    python3 extract_gemini.py --limit 100        # test on 100 comments
    python3 extract_gemini.py                    # full run (resumable)
    python3 extract_gemini.py --workers 2 --batch-size 20
"""
import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = Path(__file__).parent
DATA = BASE / "data"
MODEL = "gemini-3.1-flash-lite"
ENDPOINT = (f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{MODEL}:generateContent")
ALLOWED_HOSTS = ["generativelanguage.googleapis.com"]
CREDENTIAL = "custom.gemini"

# Paid-tier list price (USD per 1M tokens), checked 2026-12-14.
PRICE_IN = 0.25
PRICE_OUT = 1.50

SYSTEM_PROMPT = """너는 유튜브 맛집 프로그램 '또간집' 댓글에서 음식점 언급을 추출하는 도구다.

입력으로 회차 제목(지역 맥락)과 댓글 목록(commentId, text)이 주어진다.
댓글마다, 작성자가 직접 추천하거나 비추천하는 음식점을 모두 추출하라.

추출 규칙:
- 가게 이름이 특정되는 경우만 추출한다. '여기', '그 집'처럼 이름이 없으면 추출하지 않는다.
- name은 고유한 상호명만 허용한다. '식당', '돈가스집', '경양식집', '청국장 맛집',
  '맛집', '카페'처럼 업종·메뉴를 가리키는 일반명사는 상호명이 아니므로 절대 추출하지 않는다.
- 방송에 나온 가게에 대한 단순 감상은 제외한다. '맛있어 보인다', '가보고 싶다',
  '개맛있겠다', '달려가 보려고요', 방송 장면·풍자 표정에 대한 반응은 본인 경험이 아니다.
  작성자가 그 가게를 직접 가봤거나 단골이거나, 다른 사람에게 추천하거나, 맛을 구체적으로
  평가한 경우에만 추출한다. 애매하면 추출하지 않는다.
- 목록형 댓글(가게 이름 나열)은 나열된 가게를 전부 추출한다. 지역명이 함께 적혀 있으면
  그 지역을 region에 넣는다.
- sentiment: 추천/긍정 평가면 positive, 비추천/부정 평가면 negative,
  단순 언급이거나 판단이 어려우면 neutral.
- basis: 작성자가 직접 가봤거나 단골이면 experience, 다른 사람에게 추천하면
  recommendation, 방송을 보고 가보고 싶다/맛있어 보인다 같은 반응이면 reaction,
  그 외 단순 언급이면 mention. 목록형 나열은 recommendation으로 본다.
- region: 댓글에 적힌 지역(동네/도시)을 우선하고, 없으면 회차 제목의 지역을 쓴다.
  둘 다 모르면 빈 문자열.
- menu: 언급된 대표 메뉴가 있으면 적고, 없으면 빈 문자열.
- quote: 근거가 되는 댓글 원문 일부를 40자 이내로 짧게 인용한다.
- 해당 댓글이면 places를 빈 배열로 둔다. 모든 commentId에 대해 결과를 하나씩 반환한다.
- 가게 이름은 댓글에 적힌 표기 그대로 쓴다. 추측해서 바꾸지 않는다."""

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "results": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "commentId": {"type": "STRING"},
                    "places": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "name": {"type": "STRING"},
                                "region": {"type": "STRING"},
                                "menu": {"type": "STRING"},
                                "sentiment": {
                                    "type": "STRING",
                                    "enum": ["positive", "negative", "neutral"],
                                },
                                "quote": {"type": "STRING"},
                                "basis": {
                                    "type": "STRING",
                                    "enum": ["experience", "recommendation",
                                             "reaction", "mention"],
                                },
                            },
                            "required": ["name", "region", "menu",
                                         "sentiment", "quote", "basis"],
                        },
                    },
                },
                "required": ["commentId", "places"],
            },
        }
    },
    "required": ["results"],
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def build_request_body(batch):
    """batch: list of comment dicts sharing one videoTitle."""
    title = batch[0].get("videoTitle", "")
    comments = [{"commentId": c["commentId"], "text": c.get("text") or ""}
                for c in batch]
    user_text = (f"회차 제목: {title}\n\n댓글 목록(JSON):\n"
                 + json.dumps(comments, ensure_ascii=False))
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }


def call_gemini(body):
    """POST one generateContent request. Returns parsed response dict.
    Raises HttpError(status, body) on HTTP failure."""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        ENDPOINT, data=data,
        headers={"Content-Type": "application/json"}, method="POST")
    add_surrogate_to_request(request, CREDENTIAL, allowed_hosts=ALLOWED_HOSTS)
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=180) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as e:
        raise HttpError(e.code, e.read().decode("utf-8", "replace")) from e


class HttpError(RuntimeError):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body[:500]}")
        self.status = status
        self.body = body


def parse_results(response, batch):
    """Extract {commentId: places} from a generateContent response."""
    candidates = response.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"no candidates: {json.dumps(response)[:500]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts)
    parsed = json.loads(text)
    by_id = {}
    for item in parsed.get("results", []):
        cid = item.get("commentId")
        if cid:
            by_id[cid] = item.get("places") or []
    # Any comment the model skipped counts as no places, but flag it.
    missing = [c["commentId"] for c in batch if c["commentId"] not in by_id]
    for cid in missing:
        by_id[cid] = []
    return by_id, missing


def retry_delay(err, attempt):
    """Seconds to wait before retry. 429 (free-tier rate limit) waits longer."""
    if isinstance(err, HttpError) and err.status == 429:
        # Gemini 429 bodies carry a retryDelay like "37s"; honor it if present.
        import re
        m = re.search(r'"retryDelay":\s*"(\d+)s"', err.body)
        if m:
            delay = int(m.group(1)) + 2
            if delay > 3600:
                # Daily quota (RPD) exhausted: fail fast instead of sleeping
                # ~22h. Re-running tomorrow resumes from extracted.jsonl.
                raise RuntimeError(
                    f"daily quota exhausted, retry after {delay}s")
            return delay
        return min(30 * (2 ** attempt), 300)
    return min(5 * (2 ** attempt), 60)


_write_lock = threading.Lock()


def append_jsonl(path, rows):
    with _write_lock:
        with path.open("a", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def process_batch(batch, max_retries, depth=0):
    """Returns (rows, usage, error). rows is None on final failure."""
    body = build_request_body(batch)
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            response = call_gemini(body)
            by_id, missing = parse_results(response, batch)
            now = datetime.now(timezone.utc).isoformat()
            rows = [{
                "commentId": c["commentId"],
                "videoId": c.get("videoId"),
                "places": by_id.get(c["commentId"], []),
                "model": MODEL,
                "extractedAt": now,
            } for c in batch]
            usage = dict(response.get("usageMetadata") or {})
            if missing and depth < 2:
                # Model dropped some comments (usually output truncation on
                # long batches): reprocess just those in smaller chunks.
                print(f"  경고: 모델이 {len(missing)}개 댓글 결과 누락"
                      f" — 작은 배치로 재처리", file=sys.stderr)
                missing_set = set(missing)
                retry_comments = [c for c in batch
                                  if c["commentId"] in missing_set]
                fixed = {}
                for i in range(0, len(retry_comments), 10):
                    sub_rows, sub_usage, sub_err = process_batch(
                        retry_comments[i:i + 10], max_retries, depth + 1)
                    if sub_rows:
                        for r in sub_rows:
                            fixed[r["commentId"]] = r["places"]
                    for k, v in (sub_usage or {}).items():
                        if isinstance(v, (int, float)):
                            usage[k] = usage.get(k, 0) + v
                for r in rows:
                    if r["commentId"] in fixed:
                        r["places"] = fixed[r["commentId"]]
            elif missing:
                print(f"  경고: 모델이 {len(missing)}개 댓글 결과 누락"
                      f" (빈 배열 처리)", file=sys.stderr)
            return rows, usage, None
        except Exception as e:  # HTTP, parse, network
            last_err = e
            # Non-retryable client errors (bad request / auth) fail fast.
            if isinstance(e, HttpError) and e.status in (400, 401, 403, 404):
                break
            if attempt < max_retries:
                wait = retry_delay(e, attempt)
                print(f"  재시도 {attempt + 1}/{max_retries} "
                      f"({type(e).__name__}: {str(e)[:120]}) — {wait}초 대기",
                      file=sys.stderr)
                time.sleep(wait)
    return None, {}, last_err


def load_done_ids():
    done = set()
    path = DATA / "extracted.jsonl"
    if path.exists():
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    done.add(json.loads(line)["commentId"])
    return done


def make_batches(comments, batch_size):
    """Chunk within each video so a batch shares one episode title."""
    batches, current, current_video = [], [], None
    for c in comments:
        if c.get("videoId") != current_video or len(current) >= batch_size:
            if current:
                batches.append(current)
            current, current_video = [], c.get("videoId")
        current.append(c)
    if current:
        batches.append(current)
    return batches


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=None,
                    help="process at most N pending comments (test run)")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the first request body shape; no API call")
    ap.add_argument("--batch-size", type=int, default=20)
    ap.add_argument("--workers", type=int, default=3,
                    help="parallel requests (keep low for rate limits)")
    ap.add_argument("--max-retries", type=int, default=3)
    args = ap.parse_args()

    filtered_path = DATA / "filtered.jsonl"
    if not filtered_path.exists():
        print("data/filtered.jsonl 없음 — 먼저 filter_comments.py 실행",
              file=sys.stderr)
        return 1
    comments = []
    with filtered_path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                comments.append(json.loads(line))
    # Group by video (stable) so batches share an episode title.
    comments.sort(key=lambda c: c.get("videoId") or "")

    done = load_done_ids()
    pending = [c for c in comments if c["commentId"] not in done]
    if args.limit:
        pending = pending[:args.limit]
    batches = make_batches(pending, args.batch_size)
    print(f"필터 통과 {len(comments):,}개, 완료 {len(done):,}개, "
          f"이번 실행 대상 {len(pending):,}개 = 요청 {len(batches):,}건 "
          f"(배치 {args.batch_size}개, 병렬 {args.workers})")

    if args.dry_run:
        if not batches:
            print("대상 없음")
            return 0
        body = build_request_body(batches[0])
        preview = json.loads(json.dumps(body))
        preview["systemInstruction"]["parts"][0]["text"] = (
            SYSTEM_PROMPT[:200] + " …(생략)")
        user = preview["contents"][0]["parts"][0]["text"]
        preview["contents"][0]["parts"][0]["text"] = user[:800] + " …(생략)"
        print(f"엔드포인트: POST {ENDPOINT}")
        print(f"첫 배치: {len(batches[0])}개 댓글, "
              f"요청 본문 {len(json.dumps(body, ensure_ascii=False)):,}자")
        print(json.dumps(preview, ensure_ascii=False, indent=2))
        return 0

    if not pending:
        print("처리할 댓글 없음")
        return 0

    totals = {"promptTokenCount": 0, "candidatesTokenCount": 0,
              "thoughtsTokenCount": 0, "totalTokenCount": 0}
    done_batches = failed_batches = places_found = 0
    started = time.time()

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(process_batch, b, args.max_retries): b
                   for b in batches}
        for fut in as_completed(futures):
            batch = futures[fut]
            rows, usage, err = fut.result()
            if rows is None:
                failed_batches += 1
                append_jsonl(DATA / "extract_failed.jsonl", [{
                    "commentIds": [c["commentId"] for c in batch],
                    "videoId": batch[0].get("videoId"),
                    "error": str(err)[:1000],
                    "failedAt": datetime.now(timezone.utc).isoformat(),
                }])
                print(f"실패 배치 (댓글 {len(batch)}개): {str(err)[:200]}",
                      file=sys.stderr)
                continue
            append_jsonl(DATA / "extracted.jsonl", rows)
            append_jsonl(DATA / "extract_usage.jsonl", [{
                "at": datetime.now(timezone.utc).isoformat(),
                "comments": len(batch),
                "usageMetadata": usage,
            }])
            for k in totals:
                totals[k] += usage.get(k, 0) or 0
            places_found += sum(len(r["places"]) for r in rows)
            done_batches += 1
            if done_batches % 50 == 0 or done_batches == len(batches):
                cost = (totals["promptTokenCount"] * PRICE_IN
                        + (totals["candidatesTokenCount"]
                           + totals["thoughtsTokenCount"]) * PRICE_OUT) / 1e6
                print(f"진행 {done_batches:,}/{len(batches):,} 배치, "
                      f"가게 언급 {places_found:,}건, "
                      f"입력 {totals['promptTokenCount']:,} / "
                      f"출력 {totals['candidatesTokenCount']:,} 토큰, "
                      f"예상 비용 ${cost:.3f}, "
                      f"경과 {time.time() - started:.0f}초")

    cost = (totals["promptTokenCount"] * PRICE_IN
            + (totals["candidatesTokenCount"]
               + totals["thoughtsTokenCount"]) * PRICE_OUT) / 1e6
    print(f"\n완료: 배치 {done_batches:,}건 성공, {failed_batches:,}건 실패 "
          f"(실패분은 재실행 시 자동 재처리)")
    print(f"가게 언급 총 {places_found:,}건, 토큰 입력 "
          f"{totals['promptTokenCount']:,} / 출력 "
          f"{totals['candidatesTokenCount']:,} (+thinking "
          f"{totals['thoughtsTokenCount']:,}), 예상 비용 ${cost:.3f}")
    return 0 if failed_batches == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
