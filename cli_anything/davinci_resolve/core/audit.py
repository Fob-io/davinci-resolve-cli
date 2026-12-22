"""timeline audit-cuts: heads, tails and pauses of the spoken clips of an audio track, measured on the source audio."""
import array
import math
import shutil
import subprocess

from cli_anything.davinci_resolve.core.timeline import find_timeline, is_transition, parse_track
from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError, current_project

SR = 16000
WINDOW = SR // 100  # 10 ms
CONTEXT = 0.3       # seconds read past each edge to see whether the room is quiet there


def _levels(path, start, seconds):
    """RMS level in dBFS of every 10 ms window of the source from `start`, `seconds` long (mono 16 kHz through ffmpeg)."""
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    done = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", path,
                           "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], capture_output=True)
    if done.returncode:
        raise ResolveError(f"ffmpeg failed on '{path}': {done.stderr[-200:].decode(errors='ignore').strip()}")
    samples = array.array("h")
    samples.frombytes(done.stdout[: len(done.stdout) // 2 * 2])
    out = []
    for i in range(0, len(samples) - WINDOW + 1, WINDOW):
        power = sum(s * s for s in samples[i:i + WINDOW]) / WINDOW
        out.append(10 * math.log10(power / 32768 ** 2) if power else -120.0)
    return out


def audit(resolve, timeline, track="audio:1", threshold=-45.0, min_pause=0.5, want_head=0.12, want_tail=0.20):
    """Per clip: seconds of silence at the head and tail (the voice should start ~0.06-0.3 s after the cut and end
    ≥0.12 s before it), whether the cut already sits on voice, pauses inside, and the frames to move head/tail to reach
    want_head / want_tail (positive = open the cut wider). Source audio is read through ffmpeg: speed changes are flagged.
    A clip that cannot be measured (multicam, compound, offline file) gets a flag and the report goes on."""
    _, number = parse_track(track, ("audio",))
    tl = find_timeline(current_project(resolve), timeline)
    fps = float(tl.GetSetting("timelineFrameRate"))
    base = tl.GetStartFrame()
    rows = []
    for n, x in enumerate(tl.GetItemListInTrack("audio", number) or [], 1):
        if is_transition(x):
            continue
        row = {"item": n, "name": x.GetName(), "start": x.GetStart() - base, "end": x.GetEnd() - base}
        media = x.GetMediaPoolItem()
        path = media.GetClipProperty("File Path") if media else None
        if not path:
            rows.append({**row, "flags": ["not measured: no source file (multicam, compound or generator)"]})
            continue
        s0, s1 = x.GetSourceStartTime(), x.GetSourceEndTime()
        duration = (x.GetEnd() - x.GetStart()) / fps
        pre = min(CONTEXT, s0)
        try:
            levels = _levels(path, s0 - pre, pre + (s1 - s0) + CONTEXT)
        except ResolveError as err:
            rows.append({**row, "flags": [f"not measured: {err}"]})
            continue
        a = round(pre * 100)
        b = a + round((s1 - s0) * 100)
        body = levels[a:b]
        voiced = [i for i, v in enumerate(body) if v > threshold]
        if abs((s1 - s0) - duration) > 0.1:
            row["flags"] = ["speed change: source times differ from the timeline length"]
        if not voiced:
            row.setdefault("flags", []).append("no voice above the threshold")
            rows.append(row)
            continue
        on, off = voiced[0], voiced[-1]
        lead, trail = on / 100, (len(body) - 1 - off) / 100
        before = 0
        while a - before - 1 >= 0 and levels[a - before - 1] <= threshold:
            before += 1
        after = 0
        while b + after < len(levels) and levels[b + after] <= threshold:
            after += 1
        pauses, start = [], None
        for i in range(on, off + 1):
            if body[i] <= threshold and start is None:
                start = i
            if body[i] > threshold and start is not None:
                if (i - start) / 100 >= min_pause:
                    pauses.append({"at": round(start / 100, 2), "seconds": round((i - start) / 100, 2)})
                start = None
        flags = row.get("flags", [])
        if lead < 0.06:
            flags.append(f"head tight {lead:.2f} s" + (" (cut already on voice)" if body[:3] and max(body[:3]) > threshold else ""))
        if lead > 0.30:
            flags.append(f"head long {lead:.2f} s")
        if trail < 0.12:
            flags.append(f"tail tight {trail:.2f} s" + (" (cut inside the voice)" if body[-3:] and max(body[-3:]) > threshold else ""))
        if trail > 0.45:
            flags.append(f"tail long {trail:.2f} s")
        if pauses:
            flags.append(f"{len(pauses)} inner pause(s) >= {min_pause} s")
        row.update(head_s=round(lead, 2), tail_s=round(trail, 2), quiet_before_s=round(before / 100, 2),
                   quiet_after_s=round(after / 100, 2), pauses=pauses,
                   move_head_frames=round((want_head - lead) * fps), move_tail_frames=round((want_tail - trail) * fps),
                   flags=flags)
        rows.append(row)
    if not rows:
        raise ResolveError(f"No clips on {track}", code="empty_range")
    return {"track": track, "threshold_db": threshold, "clips": rows,
            "flagged": [r["item"] for r in rows if r.get("flags")]}
