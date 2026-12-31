"""Extract small local listening and picture packets from the selected original streams."""
from fractions import Fraction
from pathlib import Path
import subprocess
import tempfile
import wave

import numpy as np
from PIL import Image, ImageDraw
from film import probe, sha
from checks import pts
from cues import clock


def origin(path):
    return float(probe(path)['format'].get('start_time', 0))


def extract(path, index, at, *args):
    # -ss is relative to the container start. Keep absolute PTS for frame selection.
    cmd = ['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-y', '-threads', '2',
           '-filter_threads', '1', '-copyts', '-ss', f'{max(0, at):.6f}', '-i', path,
           '-map', f'0:{index}', '-map_metadata', '-1']
    subprocess.run([*cmd, *args], check=True)


def listening(path, index, item, out, start):
    lo = max(0, item['start'] / 1000 - 1.7)
    hi = item['end'] / 1000 + 1.7
    raw, slow = out / 'raw.wav', out / 'slow.wav'
    extract(path, index, lo - start - .06, '-vn', '-af',
            f'atrim=start={lo:.6f}:end={hi:.6f},asetpts=PTS-STARTPTS',
            '-ar', '24000', '-ac', '1', '-c:a', 'pcm_s16le', raw)
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', raw, '-af',
                    'atempo=0.75', '-c:a', 'pcm_s16le', slow], check=True)
    for f in (raw, slow):
        with wave.open(str(f)) as w:
            if w.getnframes() <= 0 or w.getframerate() != 24000:
                raise ValueError(f'未取到原声，请检查音轨与时钟 {f}')
    return [('原声', raw), ('慢放 0.75×', slow)]


def sample_indices(times, item, voice):
    """Use distinct frames before/inside/after; clamp at the actual first and last frames."""
    a, b = item['start'] / 1000, item['end'] / 1000
    n = len(times)
    def near(t):
        k = min(n - 1, int(times.searchsorted(t)))
        return k - 1 if k and abs(times[k-1] - t) < abs(times[k] - t) else k
    middle = near((a + b) / 2)
    picks = {near(x) for x in np.linspace(a, b, 7 if voice else 5)}
    picks.update([int(times.searchsorted(a)) - 1, int(times.searchsorted(b)),
                  middle - 1, middle, middle + 1])
    return sorted(k for k in picks if 0 <= k < n)


def pictures(path, spec, times, item, out, voice, start):
    if not len(times):
        raise ValueError('视频轨没有可用的时间戳')
    picks = sample_indices(times, item, voice)
    tick = float(Fraction(spec['time_base']))
    groups = []
    for k in picks:
        if not groups or times[k] - times[groups[-1][0]] > 5:
            groups.append([])
        groups[-1].append(k)
    paths = []
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        for j, group in enumerate(groups):
            targets = [round(times[k] / tick) for k in group]
            choose = '+'.join(f'eq(pts,{t})' for t in targets)
            folder = Path(scratch)
            # A demuxer may change its filter time base. Compare against absolute time then.
            for attempt in range(2):
                if attempt:
                    choose = '+'.join(f'lt(abs(t-{times[k]:.6f}),0.000003)' for k in group)
                prefix = f'{j}-{attempt}-'
                extract(path, spec['index'], times[group[0]] - start - (.5 if attempt else .02),
                        '-an', '-vf', f"select='{choose}'", '-frames:v', str(len(group)),
                        '-t', f'{times[group[-1]] + .5:.6f}', '-fps_mode', 'passthrough',
                        '-threads', '2', '-compression_level', '2', folder / (prefix + '%02d.png'))
                frames = sorted(folder.glob(prefix + '*.png'))
                if len(frames) == len(group):
                    break
            if len(frames) != len(group):
                raise ValueError(f"{item['id']} 取帧不足，检查所选流的时间基与起点")
            paths.extend(frames)
        with Image.open(paths[0]) as img:
            w = min(img.width, 540)
            h = round(w * img.height / img.width)
        cols = min(3, len(paths))
        sheet = Image.new('RGB', (cols*w, ((len(paths)+cols-1)//cols)*(h+24)), '#121719')
        draw = ImageDraw.Draw(sheet)
        assets = [('口型与动作' if voice else '前后帧对照', out/'frames.jpg')]
        for i, (k, path) in enumerate(zip(picks, paths, strict=True)):
            x, y = i % cols * w, i // cols * (h+24)
            label = clock(round(times[k]*1000))
            with Image.open(path) as im:
                sheet.paste(im.resize((w, h), Image.Resampling.LANCZOS), (x,y))
            draw.text((x+6,y+h+3), label, fill='#ffe2a1', font_size=15)
            if not voice:
                dst = out / f'frame-{k}.png'
                path.replace(dst)
                assets.append(('原帧 '+label, dst))
        sheet.save(assets[0][1], quality=94, subsampling=0)
    return assets, [round(float(times[k])*1000) for k in picks]


def packets(m, video, audio, tasks, base):
    """Run only for new items. An interrupted packet is rebuilt without touching finished items."""
    if not tasks:
        return
    times = pts(video, m['video']['index'])
    v0, a0 = origin(video), origin(audio)
    for item, voice in tasks:
        out = base/'media'/item['id']
        out.mkdir(parents=True, exist_ok=True)
        files, stamps = pictures(video, m['video'], times, item, out, voice, v0)
        if voice:
            files += listening(audio, m['audio']['index'], item, out, a0)
        assets = [dict(label=label, file=f.relative_to(base).as_posix(), sha256=sha(f))
                  for label, f in files]
        yield item, stamps, assets
