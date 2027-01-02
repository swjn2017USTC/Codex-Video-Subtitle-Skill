#!/usr/bin/env python3
"""Local, resumable screen text sampling and OCR. Run --help for entry points."""
from __future__ import annotations
import argparse
from collections import deque
import hashlib
import json
import os
import sys
from pathlib import Path
import re
import subprocess as sp
import threading
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw

W, H = 192, 144
cv2.setNumThreads(1)


def dump(path, items):
    tmp = path.with_suffix(path.suffix + ".partial")
    with tmp.open("w", encoding="utf-8") as f:
        for item in items:
            print(json.dumps(item, ensure_ascii=False), file=f)
    tmp.replace(path)


def load(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def read_output(p, stamps, errors):
    for raw in p.stderr:
        line = raw.decode("utf-8", "replace").rstrip()
        m = re.search(r"showinfo.*\bn:\s*(\d+)\s+pts:\s*-?\d+\s+pts_time:\s*(\S+)", line)
        if m:
            stamps.append((int(m[1]), round(1000 * float(m[2]))))
        elif "showinfo" not in line:
            errors.append(line)


def measure(video, out, fast_av1=False):
    """Analyze every decoded frame, reading display timestamps from the same decode."""
    stamps, errors = [], deque(maxlen=20)
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-threads", "5", "-copyts", "-i", str(video),
            "-map", "0:v:0", "-an", "-vf", f"scale={W}:{H}:flags=area,format=gray,showinfo=checksum=0",
            "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"]
    if fast_av1:
        at = args.index("-i")
        args[at:at] = ["-hwaccel", "videotoolbox", "-c:v", "av1"]
    p = sp.Popen(args, stdout=sp.PIPE, stderr=sp.PIPE, bufsize=W*H*8)
    monitor = threading.Thread(target=read_output, args=(p, stamps, errors))
    monitor.start()
    prev = None
    hist = deque(maxlen=8)
    stats = []
    start = time.monotonic()
    try:
        while True:
            raw = p.stdout.read(W*H)
            if not raw:
                break
            frame = np.frombuffer(raw, dtype=np.uint8).reshape(H, W)
            if prev is None:
                prev = frame
            change = cv2.absdiff(frame, prev)
            mae = cv2.mean(change)[0]
            grid = cv2.resize(change, (12, 9), interpolation=cv2.INTER_AREA)
            maxcell = int(grid.max())
            lap = cv2.Laplacian(frame, cv2.CV_16S)
            sharp = cv2.meanStdDev(lap)[1][0, 0]
            # Compare local change over a longer window. Rank bright areas and
            # horizontally clustered strokes to retain letters, placards and signs.
            if len(stats) % 4 == 0:
                delta = cv2.absdiff(frame, hist[0] if hist else frame)
                grid2 = cv2.resize(delta, (12, 9), interpolation=cv2.INTER_AREA)
                loc = float(grid2.max()) - cv2.mean(delta)[0]
                dark_strokes = cv2.morphologyEx(frame, cv2.MORPH_BLACKHAT, np.ones((4, 3), np.uint8))
                light_strokes = cv2.morphologyEx(frame, cv2.MORPH_TOPHAT, np.ones((4, 3), np.uint8))
                strokes = cv2.max(dark_strokes, light_strokes)
                text = cv2.boxFilter((strokes > 40).astype(np.uint8), cv2.CV_16U,
                                     (29, 9), normalize=False).max()
                white = cv2.boxFilter((frame > 196).astype(np.uint8), cv2.CV_16U,
                                      (29, 24), normalize=False)
                paper = cv2.countNonZero((white > 450).astype(np.uint8))
                hist.append(frame)
            else:
                loc = paper = text = 0
            stats.append((mae, maxcell, sharp, loc, paper, text))
            prev = frame
            if len(stats) % 10000 == 0:
                print(f"measured {len(stats)} frames in {time.monotonic()-start:.1f}s", flush=True)
    finally:
        p.stdout.close()
        monitor.join()
        p.stderr.close()
        p.wait()
    if p.returncode or not stats or len(stamps) != len(stats):
        raise RuntimeError((p.returncode, len(stamps), len(stats), list(errors)))
    if any(i != j for j, (i, _) in enumerate(stamps)):
        raise ValueError("ffmpeg frame order changed")
    times = np.array([t for _, t in stamps], np.int64)
    if np.any(np.diff(times) <= 0):
        raise ValueError("non-monotone timestamps")
    np.savez_compressed(out / "metrics.npz", ms=times, metrics=np.array(stats, dtype=np.float32))
    print(f"measured {len(stats)} frames, last frame {times[-1]}ms", flush=True)


def choose(out, interval, head, tail, extra):
    """Pick clear frames per shot plus time and content based safeguards."""
    z = np.load(out / "metrics.npz")
    t = z["ms"]
    d = z["metrics"]
    mae, peak, sharp, loc, paper, txt = d.T
    prev = np.r_[0, mae[:-1]]
    nxt = np.r_[mae[1:], 0]
    jump = ((mae >= 15) & (mae > (prev + nxt) * .9)) | (mae > 40)
    cuts = [0]
    for j in np.nonzero(jump)[0]:
        if t[j] - t[cuts[-1]] >= 280:
            cuts.append(int(j))
        elif cuts[-1] and mae[j] > mae[cuts[-1]]:
            cuts[-1] = int(j)
    picks = {}
    def add(i, tag):
        picks.setdefault(int(i), set()).add(tag)
    for a, b in zip(cuts, cuts[1:] + [len(t)]):
        # Prefer a stable, sharp frame near the middle of each shot.
        l, r = a+(b-a)//4, b-(b-a)//4
        best = l + np.argmax(sharp[l:r] - np.minimum(mae[l:r], 10) * .4)
        add(best, "shot")
    # Wall-clock cadence avoids drift on variable frame-rate material.
    for n in range(0, int(t[-1]) + 1, interval):
        lo, hi = np.searchsorted(t, [n, n+interval])
        if hi <= lo:
            continue
        middle = (lo + hi) // 2
        window = max(1, (hi-lo)//10)
        lo = max(lo, middle-window)
        hi = min(hi, middle+window+1)
        add(lo + np.argmax(sharp[lo:hi] - mae[lo:hi] * .25), "clock")
    for n in range(0, int(t[-1]) + 1, 760):
        if n <= head or t[-1] - n <= tail:
            add(np.searchsorted(t, n), "credits")
    # Dense stratified control windows independent of the text detector.
    for middle in np.linspace(.05, .95, 12):
        left = max(0, int(middle*t[-1])-5000)
        for n in range(left, min(int(t[-1])+1, left+10000), 1000):
            add(np.searchsorted(t, n), "control")
    for metric, tag, percentile, minimum, span in [
            (loc, "local", 97, 100, 1400), (paper, "paper", 94, 1400, 2000),
            (txt, "strokes", 97, 70, 1400)]:
        threshold = max(minimum, np.percentile(metric[::4], percentile))
        high = np.flatnonzero(metric >= threshold)
        for block in np.unique(t[high] // span):
            sub = high[t[high] // span == block]
            add(sub[np.argmax(metric[sub])], tag)
    for n in extra:
        if not (0 <= n <= t[-1]):
            raise ValueError(f"out of range {n}")
        add(np.argmin(np.abs(t - n)), "manual")
    group = np.searchsorted(cuts, np.arange(len(t)), side="right")
    final = {}
    order = sorted(picks, key=lambda i: (
        not ("manual" in picks[i]), not ("shot" in picks[i]),
        not ("clock" in picks[i]), not ("control" in picks[i]),
        -sharp[i], i))
    # Only suppress close neighbours inside a shot. Keep the selected evidence.
    for i in order:
        near = [j for j in final if abs(t[i]-t[j]) < 420 and group[i] == group[j]]
        if near and "manual" not in picks[i]:
            final[min(near, key=lambda j: abs(t[i]-t[j]))].update(picks[i])
        else:
            final[i] = picks[i]
    dump(out / "shots.jsonl", ({"shot": n, "frame": i, "ms": int(t[i]),
                               "change": round(float(mae[i]), 2)} for n, i in enumerate(cuts, 1)))
    dump(out / "frames.jsonl", (
        {"frame": i, "ms": int(t[i]), "shot": int(group[i]), "reasons": sorted(final[i]),
         "file": f"work/screen/full/{t[i]:09d}.jpg"}
        for i in sorted(final)))
    print(f"{len(cuts)} shots, {len(picks)} raw candidates, {len(final)} selected")


def extract_vt(film, video, out, info):
    """Use the Apple AV1 decoder for the same source frames, checking every selected PTS."""
    frames = [r for r in load(out / "frames.jsonl") if not (film / r["file"]).is_file()]
    if not frames:
        return
    (out / "full").mkdir(exist_ok=True)
    def predicate(rows):
        if len(rows) == 1:
            return f"eq(n,{rows[0]['frame']})"
        i = len(rows)//2
        return f"if(lt(n,{rows[i]['frame']}),{predicate(rows[:i])},{predicate(rows[i:])})"
    filters = out / "pick-av1.filter"
    filters.write_text("select='" + predicate(frames) + "',showinfo=checksum=0,format=bgr24")
    args = ["ffmpeg","-nostdin","-nostats","-hide_banner","-xerror","-copyts",
            "-hwaccel","videotoolbox","-c:v","av1","-i",str(video),
            "-map","0:v:0","-an","-/vf",str(filters),"-fps_mode","passthrough",
            "-f","rawvideo","pipe:1"]
    stamps, errors = [], deque(maxlen=18)
    p = sp.Popen(args, stdout=sp.PIPE, stderr=sp.PIPE, bufsize=2**20)
    monitor = threading.Thread(target=read_output, args=(p, stamps, errors))
    monitor.start()
    shape = (info["height"], info["width"], 3)
    size = int(np.prod(shape))
    partial = []
    try:
        for j, row in enumerate(frames, 1):
            raw = p.stdout.read(size)
            if len(raw) != size:
                raise ValueError((j, "incomplete AV1 extraction", list(errors)))
            frame = np.frombuffer(raw, dtype=np.uint8).reshape(shape)
            path = film / row["file"]
            tmp = path.with_suffix(".partial.jpg")
            if not cv2.imwrite(str(tmp), frame, [cv2.IMWRITE_JPEG_QUALITY, 93]):
                raise OSError(tmp)
            partial.append((tmp, path))
            if j % 200 == 0:
                print(f"decoded {j}/{len(frames)}", flush=True)
        if p.stdout.read(1):
            raise ValueError("extra frame")
    finally:
        p.stdout.close()
        monitor.join()
        p.stderr.close()
        p.wait()
    if p.returncode or len(stamps) != len(frames):
        raise RuntimeError((p.returncode,len(stamps),len(frames),list(errors)))
    for i, ((n, ms), row) in enumerate(zip(stamps, frames)):
        if i != n or abs(ms-row["ms"]) > 3:
            raise ValueError(("frame/PTS disagreement",i,n,ms,row))
    for tmp, path in partial:
        tmp.replace(path)
    print(f"saved {len(frames)} frames")

def extract(film, video, out):
    # Decode sequentially and keep only selected frames at the source resolution.
    frames = [r for r in load(out / "frames.jsonl") if not (film / r["file"]).is_file()]
    if not frames:
        return
    (out / "full").mkdir(exist_ok=True)
    timeline_start = int(np.load(out / "metrics.npz")["ms"][0])
    cap = cv2.VideoCapture(str(video), cv2.CAP_FFMPEG)
    if not cap.isOpened():
        raise RuntimeError(f"cannot open {video}")
    try:
        n = -1
        first = None
        for j, row in enumerate(frames, 1):
            while n < row["frame"]:
                if not cap.grab():
                    raise RuntimeError(f"frame {row['frame']} missing")
                n += 1
                if first is None:
                    first = cap.get(cv2.CAP_PROP_POS_MSEC)
            ok, frame = cap.retrieve()
            ms = cap.get(cv2.CAP_PROP_POS_MSEC) - first + timeline_start
            if not ok or abs(ms - row["ms"]) > 3:
                raise RuntimeError(f"frame/PTS disagreement {n}, {ms} vs {row['ms']}")
            path = film / row["file"]
            tmp = path.with_suffix(".partial.jpg")
            if not cv2.imwrite(str(tmp), frame, [cv2.IMWRITE_JPEG_QUALITY, 93]):
                raise OSError(path)
            tmp.replace(path)
            if j % 200 == 0:
                print(f"saved {j}/{len(frames)}", flush=True)
    finally:
        cap.release()
    print(f"saved {len(frames)} frames")



def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024**2), b""):
            h.update(block)
    return h.hexdigest()


def ocr(film, out, langs):
    source = Path(__file__).resolve().with_name("ScreenVision.swift")
    build = out / "build"
    build.mkdir(exist_ok=True)
    executable = build / "ScreenVision"
    if not executable.exists() or executable.stat().st_mtime < source.stat().st_mtime:
        sp.run(["swiftc", "-O", str(source), "-o", str(executable)], check=True)
    # Require the primary language even if the supplementary language is available.
    sp.run([str(executable), langs[0]], input=b"", check=True)
    rows = list(load(out / "frames.jsonl"))
    manifest = out / "vision.jsonl"
    cache = {r["file"]: r for r in load(manifest)} if manifest.exists() else {}
    fingerprint = f"{digest(source)}:{','.join(langs)}"
    p = sp.Popen([str(executable), *langs], cwd=film, stdin=sp.PIPE, stdout=sp.PIPE,
                 text=True, encoding="utf-8", bufsize=1)
    try:
        with manifest.open("a", encoding="utf-8") as stream:
            for j, r in enumerate(rows, 1):
                path = r["file"]
                sha = digest(film / path)
                old = cache.get(path)
                if old and old.get("sha256") == sha and old.get("engine") == fingerprint and not old.get("error"):
                    continue
                print(path, file=p.stdin, flush=True)
                result = p.stdout.readline()
                if not result:
                    raise RuntimeError(f"OCR failed for {path}")
                record = json.loads(result)
                if record.get("file") != path:
                    raise RuntimeError("Vision response out of order")
                record.update(ms=r["ms"], sha256=sha, engine=fingerprint)
                cache[path] = record
                print(json.dumps(record, ensure_ascii=False), file=stream, flush=True)
                if j % 200 == 0:
                    print(f"recognized {j}/{len(rows)}", flush=True)
    finally:
        p.stdin.close()
        p.wait()
    if p.returncode:
        raise RuntimeError(f"Vision returned {p.returncode}")
    dump(manifest, (cache[r["file"]] for r in rows))
    errors = [r for r in rows if cache[r["file"]].get("error")]
    if errors:
        raise RuntimeError(f"OCR failed on {len(errors)} frames. Rerun after correcting errors.")
    print(f"{len(rows)} frames, {sum(bool(cache[r['file']]['hits']) for r in rows)} with detections")


def contact(film, out, subset, size):
    rows = list(load(out / "frames.jsonl"))
    selected = {}
    if (out / "vision.jsonl").exists():
        selected = {r["ms"]: r["hits"] for r in load(out / "vision.jsonl")}
    rows = [r for r in rows if subset == "all" or subset in r["reasons"]
            or (subset == "hits" and selected.get(r["ms"]))
            or (subset == "miss" and r["ms"] in selected and not selected[r["ms"]])]
    area = out / "sheets"
    area.mkdir(exist_ok=True)
    w = size
    h = int(size * .75)
    cols = max(1, 1200 // w)
    nr = max(1, 1040 // (h+14))
    n = cols * nr
    index = []
    for j in range(0, len(rows), n):
        group = rows[j:j+n]
        sheet = Image.new("RGB", (w*cols, (h+14)*((len(group)+cols-1)//cols)))
        draw = ImageDraw.Draw(sheet)
        path = area / f"{subset}-{j//n+1:02}.jpg"
        for k, row in enumerate(group):
            x, y = (k%cols)*w, (k//cols)*(h+14)
            with Image.open(film / row["file"]) as im:
                im.draft("RGB", (w, h))
                im.thumbnail((w, h))
                sheet.paste(im, (x+(w-im.width)//2,y+(h-im.height)//2))
            ms = row['ms']
            text = f"{ms//60000:02}:{ms//1000%60:02}.{ms%1000//10:02} #{row['shot']}"
            draw.text((x+1, y+h), text, fill="#ffff55" if selected.get(ms) else "#eeeeee")
            index.append({"sheet": path.name, "row": k//cols+1, "col": k%cols+1, **row})
        sheet.save(path, quality=90)
    dump(area / f"{subset}.jsonl", index)
    print(f"wrote {len(index)} images, {(len(rows)+n-1)//n} sheets")



def audit(film, out, video):
    """Check researcher decisions against all selected frames. Never auto-accept a translation."""
    sampled = list(load(out / "frames.jsonl"))
    reco = list(load(out / "vision.jsonl"))
    seen = list(load(out / "decisions.jsonl"))
    events = list(load(out / "events.jsonl"))
    if not sampled or not len(sampled) == len(reco) == len(seen):
        raise ValueError("Missing sample/OCR/decision rows")
    by_id = {}
    ms = np.load(out / "metrics.npz")["ms"]
    duration = int(ms[-1] + (np.median(np.diff(ms)) if len(ms)>1 else 40))
    path = film / "manifest.json"
    sha = digest(video)
    if path.exists():
        info = json.loads(path.read_text())["video"]
        if info.get("sha256") and info["sha256"] != sha:
            raise ValueError("Manifest video hash differs")
        duration = info.get("ms", duration)
    last = 0
    def asset(name):
        p = (film / name).resolve()
        if film not in p.parents or not p.is_file():
            raise ValueError(f"Missing or out-of-directory evidence {name}")
        return p
    for e in events:
        k = e["id"]
        if not re.fullmatch(r"V[0-9]{4,}", k) or k in by_id:
            raise ValueError(f"Unexpected or duplicate id {k}")
        if not (type(e["start"]) is type(e["end"]) is int and last <= e["start"] < e["end"] <= duration):
            raise ValueError(f"Bad interval or screen overlap {k}")
        last = e["end"]
        if (not e["zh"].strip() or not e["ru"].strip() or e["pos"] not in ("top", "mid", "bottom")
                or not isinstance(e["doubt"], str) or not isinstance(e.get("side", False), bool)):
            raise ValueError(f"Bad screen content {k}")
        by_id[k] = digest(asset(e["evidence"]))
    linked = set()
    windows = {e["id"]: (e["start"], e["end"]) for e in events}
    for r, v, d in zip(sampled, reco, seen):
        if (not r["file"] == v["file"] == d["file"] or v.get("error")
                or not (type(r["frame"]) is type(d.get("frame")) is int and 0 <= d["frame"] == r["frame"] < len(ms))
                or not r["ms"] == v["ms"] == d["ms"] == ms[r["frame"]]
                or not v["sha256"] == d["sha256"] == digest(asset(r["file"]))
                or not d["decision"].strip() or d["hits"] != len(v["hits"])
                or not set(d["events"]).issubset(by_id)):
            raise ValueError(f"Candidate review or evidence mismatch at {r['ms']}")
        linked.update(k for k in d["events"] if windows[k][0] <= r["ms"] < windows[k][1])
    if linked != by_id.keys():
        raise ValueError(f"Events without an in-interval frame in decisions: {by_id.keys()-linked}")
    report = {"video_sha256": sha, "decoded": len(ms), "last_frame_ms": int(ms[-1]),
              "sampled": len(sampled), "biggest_gap_ms": max([int(v) for v in np.diff(
                  [0] + [r['ms'] for r in sampled] + [duration])]),
              "frames_with_hits": sum(bool(r["hits"]) for r in reco),
              "hits": sum(len(r["hits"]) for r in reco), "decisions": len(seen),
              "event_count": len(events), "flagged": [e["id"] for e in events if e["doubt"]],
              "evidence_sha256": by_id, "files": {f:digest(out / f) for f in
                  ("metrics.npz", "shots.jsonl", "frames.jsonl", "vision.jsonl", "decisions.jsonl", "events.jsonl")}}
    (out / "audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(f"{len(seen)} candidate decisions, {len(events)} events, all evidence present")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("film", type=Path, help="film directory")
    ap.add_argument("stage", choices=["scan", "choose", "extract", "ocr", "sheets", "audit"])
    ap.add_argument("--languages", default=["ru-RU", "en-US"], nargs="+", help="Apple Vision languages")
    ap.add_argument("--subset", default="all", choices=["all", "hits", "miss", "shot", "clock", "local", "paper", "control", "manual", "credits", "strokes"])
    ap.add_argument("--size", type=int, default=120, help="contact sheet image width")
    ap.add_argument("--interval", type=int, default=3600, help="cadence in ms")
    ap.add_argument("--head", type=int, default=180000, help="opening credits window in ms")
    ap.add_argument("--tail", type=int, default=120000, help="closing credits window in ms")
    ap.add_argument("--extra", type=int, nargs="*", default=[], help="force evidence at given timestamps in ms")
    ap.add_argument("--video", type=Path,
                    help="path relative to film directory")
    args = ap.parse_args()
    film = args.film.resolve()
    manifest = film / "manifest.json"
    info = json.loads(manifest.read_text())["video"] if manifest.exists() else {}
    fast_av1 = (sys.platform == "darwin" and os.environ.get("FILM_AV1_VT") == "1"
                and not args.video and info.get("codec_name") == "av1")
    if not args.video and not info.get("path"):
        ap.error("Register the film first or specify --video")
    video = (film / (args.video or info["path"])).resolve()
    if args.interval <= 0 or args.size <= 0 or min(args.head, args.tail) < 0:
        ap.error("expected a positive interval and image size, nonnegative credits windows")
    out = film / "work/screen"
    out.mkdir(parents=True, exist_ok=True)
    if args.stage == "scan":
        sha = digest(video)
        if info.get("sha256") and info["sha256"] != sha:
            raise ValueError("Manifest video hash differs. Check the source before scanning.")
        marker = out / "source.sha256"
        if marker.exists() and marker.read_text().strip() != sha:
            raise ValueError("Use an empty work/screen directory for a different source")
        marker.write_text(sha+"\n", encoding="utf-8")
        measure(video, out, fast_av1)
    elif args.stage == "choose":
        choose(out, args.interval, args.head, args.tail, args.extra)
    elif args.stage == "extract":
        if fast_av1:
            extract_vt(film, video, out, info)
        else:
            extract(film, video, out)
    elif args.stage == "ocr":
        ocr(film, out, args.languages)
    elif args.stage == "sheets":
        contact(film, out, args.subset, args.size)
    elif args.stage == "audit":
        audit(film, out, video)


if __name__ == "__main__":
    main()
