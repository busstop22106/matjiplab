#!/usr/bin/env python3
"""Collect top-level YouTube comments for all canonical domestic ttoganjip episodes via Agent-Reach yt-dlp."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SHOW_PLACES_PATH = ROOT / "data" / "show_places.json"
DEFAULT_OUT_DIR = Path(
    "/Users/jino/.gemini/antigravity/brain/f7eb535f-f424-44a5-b2df-2202ea4fd0cb/scratch/comments_raw"
)
AGENT_REACH_YTDLP = Path("/Users/jino/.local/share/uv/tools/agent-reach/bin/yt-dlp")


def find_ytdlp() -> str:
    if AGENT_REACH_YTDLP.exists():
        return str(AGENT_REACH_YTDLP)
    found = shutil.which("yt-dlp")
    if found:
        return found
    raise SystemExit("yt-dlp binary not found (Agent-Reach or PATH)")


def load_targets(only_eps: set[int] | None = None, include_all: bool = False) -> list[dict]:
    sp = json.loads(SHOW_PLACES_PATH.read_text(encoding="utf-8"))
    by_ep: dict[int, dict] = {}
    if include_all:
        by_ep[0] = {
            "ep": 0,
            "epLabel": "EP.0",
            "videoId": "KpQz81Yg7ao",
            "ttRegion": "프롤로그",
        }
    for p in sp["places"]:
        ep = p.get("ep")
        if ep is None or ep <= 0:
            continue
        if not include_all and p.get("overseas"):
            continue
        if ep not in by_ep:
            by_ep[ep] = {
                "ep": int(ep),
                "epLabel": p.get("epLabel") or f"EP.{ep}",
                "videoId": p["videoId"],
                "ttRegion": p.get("ttRegion") or p.get("epRegion") or "",
            }
    targets = [by_ep[k] for k in sorted(by_ep)]
    if only_eps is not None:
        targets = [t for t in targets if t["ep"] in only_eps]
    return targets


def collect_one(
    target: dict,
    out_dir: Path,
    ytdlp_bin: str,
    retries: int,
    stop_event: threading.Event,
    force: bool = False,
) -> dict:
    ep = target["ep"]
    vid = target["videoId"]
    out_path = out_dir / f"EP{ep:03d}_{vid}.jsonl"
    if not force and out_path.exists() and out_path.stat().st_size > 0:
        line_count = sum(1 for _ in out_path.open("r", encoding="utf-8"))
        return {"ep": ep, "videoId": vid, "status": "skipped", "count": line_count, "elapsed": 0.0}

    if stop_event.is_set():
        return {"ep": ep, "videoId": vid, "status": "aborted", "count": 0, "elapsed": 0.0}

    t0 = time.monotonic()
    last_err = ""
    for attempt in range(retries + 1):
        if stop_event.is_set():
            return {"ep": ep, "videoId": vid, "status": "aborted", "count": 0, "elapsed": time.monotonic() - t0}

        if attempt > 0:
            time.sleep((2**attempt) * 3)

        with tempfile.TemporaryDirectory(prefix=f"yt_{vid}_", dir=str(out_dir)) as tmpdir:
            cmd = [
                ytdlp_bin,
                "--no-update",
                "--skip-download",
                "--write-comments",
                "--extractor-args",
                "youtube:comment_sort=top;max_comments=all,all,0,0",
                "-o",
                "%(id)s",
                f"https://www.youtube.com/watch?v={vid}",
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=tmpdir,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=240,
                )
            except subprocess.TimeoutExpired:
                last_err = "timeout after 240s"
                continue

            info_path = Path(tmpdir) / f"{vid}.info.json"
            if proc.returncode != 0 or not info_path.exists():
                output_tail = (proc.stdout or "").strip().splitlines()[-5:]
                last_err = " | ".join(output_tail) or f"exit={proc.returncode}"
                if "429" in (proc.stdout or "") or "Too Many Requests" in (proc.stdout or ""):
                    if attempt == retries:
                        stop_event.set()
                        return {
                            "ep": ep,
                            "videoId": vid,
                            "status": "rate_limited",
                            "error": last_err,
                            "count": 0,
                            "elapsed": time.monotonic() - t0,
                        }
                continue

            try:
                info = json.loads(info_path.read_text(encoding="utf-8"))
            except Exception as exc:
                last_err = f"json parse error: {exc}"
                continue

            comments = info.get("comments") or []
            tmp_out = out_dir / f".tmp_EP{ep:03d}_{vid}.jsonl"
            written = 0
            with tmp_out.open("w", encoding="utf-8") as wf:
                for c in comments:
                    parent = c.get("parent")
                    if parent and parent != "root":
                        continue
                    rec = {
                        "id": c.get("id"),
                        "author_id": c.get("author_id"),
                        "author": c.get("author"),
                        "text": c.get("text") or "",
                        "like_count": int(c.get("like_count") or 0),
                        "timestamp": c.get("timestamp"),
                    }
                    wf.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    written += 1
            os.replace(tmp_out, out_path)
            return {
                "ep": ep,
                "videoId": vid,
                "status": "ok",
                "count": written,
                "elapsed": time.monotonic() - t0,
            }

    return {
        "ep": ep,
        "videoId": vid,
        "status": "failed",
        "error": last_err,
        "count": 0,
        "elapsed": time.monotonic() - t0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect per-episode YouTube comments via yt-dlp")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--ep", type=int, nargs="*", help="Optional specific episode numbers")
    parser.add_argument("--include-all", action="store_true", help="Include EP.0 and overseas episodes")
    parser.add_argument("--force", action="store_true", help="Re-collect even if .jsonl already exists")
    args = parser.parse_args()

    ytdlp_bin = find_ytdlp()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    only_eps = set(args.ep) if args.ep is not None else None
    targets = load_targets(only_eps, include_all=args.include_all)
    print(f"Loaded {len(targets)} episode targets using {ytdlp_bin}", flush=True)

    stop_event = threading.Event()
    t_start = time.monotonic()
    results = []

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {
            pool.submit(collect_one, t, args.out_dir, ytdlp_bin, args.retries, stop_event, args.force): t
            for t in targets
        }
        done_n = 0
        for fut in as_completed(futs):
            res = fut.result()
            results.append(res)
            done_n += 1
            ep = res["ep"]
            vid = res["videoId"]
            st = res["status"]
            if st in ("ok", "skipped"):
                print(
                    f"[{done_n:3d}/{len(targets)}] EP.{ep:03d} ({vid}) {st}: {res['count']} comments ({res['elapsed']:.1f}s)",
                    flush=True,
                )
            else:
                print(
                    f"[{done_n:3d}/{len(targets)}] EP.{ep:03d} ({vid}) {st}: {res.get('error', '')}",
                    flush=True,
                )

    ok_n = sum(1 for r in results if r["status"] in ("ok", "skipped"))
    fail_n = len(results) - ok_n
    total_comments = sum(r["count"] for r in results)
    elapsed_total = time.monotonic() - t_start
    print(
        f"\nSUMMARY: {ok_n}/{len(targets)} succeeded, {fail_n} failed/aborted, "
        f"total top-level comments={total_comments}, elapsed={elapsed_total:.1f}s",
        flush=True,
    )
    return 0 if fail_n == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
