#!/usr/bin/env python3
"""
Phase 3: Switch Asset Optimizer for build_switch/switch/mkt_remake/
- Resamples bloated PCM WAVs inside ElecbyteSnd (.snd) files -> 22050 Hz 16-bit mono (cuts ~65-75% size & Go heap RAM!)
- Re-encodes giant >8 MB .mp3 files -> 128 kbps stereo (preserving loopstart BGMs untouched)
- Re-encodes heavy >1280px or >3 MB .webm videos -> 720p VP8 + Vorbis (fast ARM64 CPU decode on Tegra X1)
Never modifies MKT_Remake_2026.12.16/.
"""
import concurrent.futures
import json
import os
import struct
import subprocess
import tempfile
import time
from pathlib import Path
import numpy as np

OUT = Path(r"c:\Users\Usuario\Documents\Projetos\Port MK Remake\build_switch\switch\mkt_remake")

# Never re-encode BGMs that use sample-accurate loopstart points
LOOPSTART_MP3_BASENAMES = {
    "menu.mp3",
    "mk1_goro's_lair.mp3",
}

TARGET_SND_RATE = 22050


def resample_wav_pcm(wav_bytes: bytes) -> bytes:
    """If wav_bytes is PCM WAV with sr>22050, ch>1, or bps>16, convert to 22050 Hz 16-bit mono."""
    if len(wav_bytes) < 44 or wav_bytes[:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
        return wav_bytes

    pos = 12
    fmt_info = None
    data_chunk = None
    n = len(wav_bytes)
    while pos + 8 <= n:
        cid = wav_bytes[pos:pos + 4]
        csz = struct.unpack_from("<I", wav_bytes, pos + 4)[0]
        cstart = pos + 8
        cend = min(cstart + csz, n)
        if cid == b"fmt " and cend - cstart >= 16:
            fmt_info = struct.unpack_from("<HHIIHH", wav_bytes, cstart)
        elif cid == b"data":
            data_chunk = wav_bytes[cstart:cend]
        pos = cstart + csz + (csz & 1)

    if fmt_info is None or data_chunk is None or len(data_chunk) == 0:
        return wav_bytes

    audio_fmt, channels, sample_rate, _byte_rate, _block_align, bps = fmt_info
    if audio_fmt != 1 or channels not in (1, 2) or bps not in (8, 16, 24, 32):
        return wav_bytes

    if channels == 1 and bps <= 16 and sample_rate <= TARGET_SND_RATE:
        return wav_bytes

    # Decode PCM samples into float32 [-1, 1]
    frame_bytes = channels * (bps // 8)
    valid_len = (len(data_chunk) // frame_bytes) * frame_bytes
    if valid_len == 0:
        return wav_bytes
    raw = data_chunk[:valid_len]

    if bps == 8:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif bps == 16:
        arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif bps == 24:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        # Sign-extend 24-bit little-endian to int32
        v = (b[:, 0].astype(np.int32)
             | (b[:, 1].astype(np.int32) << 8)
             | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v & 0x800000, v - 0x1000000, v)
        arr = v.astype(np.float32) / 8388608.0
    else:  # 32-bit PCM
        arr = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0

    if channels == 2:
        arr = arr.reshape(-1, 2).mean(axis=1)

    target_rate = min(sample_rate, TARGET_SND_RATE)
    if sample_rate > target_rate and len(arr) > 4:
        ratio = sample_rate / target_rate
        # Lightweight low-pass moving average before decimation to prevent aliasing
        k = max(2, int(round(ratio)))
        if k > 1 and len(arr) > k:
            kernel = np.ones(k, dtype=np.float32) / k
            arr = np.convolve(arr, kernel, mode="same")
        new_len = max(1, int(round(len(arr) / ratio)))
        x_old = np.linspace(0.0, len(arr) - 1, num=len(arr), dtype=np.float32)
        x_new = np.linspace(0.0, len(arr) - 1, num=new_len, dtype=np.float32)
        arr = np.interp(x_new, x_old, arr).astype(np.float32)

    pcm16 = np.clip(np.round(arr * 32767.0), -32768, 32767).astype("<i2").tobytes()
    data_sz = len(pcm16)
    riff_sz = 36 + data_sz
    byte_rate = target_rate * 2
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", riff_sz, b"WAVE",
        b"fmt ", 16, 1, 1, target_rate, byte_rate, 2, 16,
        b"data", data_sz,
    )
    out_wav = header + pcm16
    return out_wav if len(out_wav) < len(wav_bytes) else wav_bytes


def optimize_one_snd(snd_path: Path) -> tuple[str, int, int, int]:
    data = snd_path.read_bytes()
    orig_size = len(data)
    if orig_size < 512 or not data.startswith(b"ElecbyteSnd"):
        return (snd_path.relative_to(OUT).as_posix(), orig_size, orig_size, 0)

    header = data[:512]
    count, first_off = struct.unpack_from("<II", header, 16)
    if count == 0 or first_off < 24 or first_off >= orig_size:
        return (snd_path.relative_to(OUT).as_posix(), orig_size, orig_size, 0)

    entries = []
    off = first_off
    seen_offs = set()
    changed = 0
    for _ in range(count):
        if off == 0 or off in seen_offs or off + 16 > orig_size:
            break
        seen_offs.add(off)
        nxt, length, grp, num = struct.unpack_from("<IIii", data, off)
        payload = data[off + 16:off + 16 + length]
        new_payload = resample_wav_pcm(payload)
        if len(new_payload) < len(payload):
            changed += 1
        entries.append((grp, num, new_payload))
        off = nxt

    if changed == 0 or len(entries) == 0:
        return (snd_path.relative_to(OUT).as_posix(), orig_size, orig_size, 0)

    # Rebuild ElecbyteSnd with 512-byte header and sequential subheaders
    out_parts = []
    new_first_off = 512
    new_header = bytearray(header)
    struct.pack_into("<II", new_header, 16, len(entries), new_first_off)
    out_parts.append(bytes(new_header))

    cur_off = new_first_off
    for idx, (grp, num, payload) in enumerate(entries):
        plen = len(payload)
        # Align next offset to 4 bytes for clean memory access
        pad = (4 - (plen % 4)) % 4
        nxt_off = 0 if idx == len(entries) - 1 else (cur_off + 16 + plen + pad)
        out_parts.append(struct.pack("<IIii", nxt_off, plen, grp, num))
        out_parts.append(payload)
        if pad:
            out_parts.append(b"\x00" * pad)
        cur_off = nxt_off

    rebuilt = b"".join(out_parts)
    if len(rebuilt) < orig_size:
        snd_path.write_bytes(rebuilt)
        return (snd_path.relative_to(OUT).as_posix(), orig_size, len(rebuilt), changed)
    return (snd_path.relative_to(OUT).as_posix(), orig_size, orig_size, 0)


def optimize_all_snd():
    t0 = time.time()
    snds = sorted(OUT.rglob("*.snd"))
    # Case-insensitive glob on Windows catches .SND too, deduplicate via resolve()
    seen = {}
    for p in snds:
        seen[str(p).lower()] = p
    snds = sorted(seen.values())

    tot_before = tot_after = tot_changed_wavs = 0
    top_savings = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=os.cpu_count() or 8) as ex:
        for rel, before, after, ch in ex.map(optimize_one_snd, snds):
            tot_before += before
            tot_after += after
            tot_changed_wavs += ch
            if before > after:
                top_savings.append((before - after, rel, before, after))

    top_savings.sort(reverse=True)
    print(f"[SND] {len(snds)} files ({tot_changed_wavs} WAVs resampled) in {time.time()-t0:.1f}s: "
          f"{tot_before/1e6:.1f} MB -> {tot_after/1e6:.1f} MB (saved {(tot_before-tot_after)/1e6:.1f} MB)")
    for saved, rel, b, a in top_savings[:8]:
        print(f"      - {rel}: {b/1e6:.1f}MB -> {a/1e6:.1f}MB")


def optimize_one_mp3(mp3_path: Path) -> tuple[str, int, int]:
    orig = mp3_path.stat().st_size
    if mp3_path.name.lower() in LOOPSTART_MP3_BASENAMES or orig < 8 * 1024 * 1024:
        return (mp3_path.relative_to(OUT).as_posix(), orig, orig)

    tmp = mp3_path.with_suffix(".tmp_opt.mp3")
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(mp3_path),
        "-map", "0:a:0", "-vn",
        "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        str(tmp),
    ]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode == 0 and tmp.exists():
        new_sz = tmp.stat().st_size
        if new_sz > 0 and new_sz < orig * 0.92:
            tmp.replace(mp3_path)
            return (mp3_path.relative_to(OUT).as_posix(), orig, new_sz)
        tmp.unlink(missing_ok=True)
    else:
        tmp.unlink(missing_ok=True)
    return (mp3_path.relative_to(OUT).as_posix(), orig, orig)


def optimize_all_mp3():
    t0 = time.time()
    mp3s = sorted({str(p).lower(): p for p in OUT.rglob("*.mp3")}.values())
    big = [p for p in mp3s if p.stat().st_size >= 8 * 1024 * 1024 and p.name.lower() not in LOOPSTART_MP3_BASENAMES]
    tot_before = sum(p.stat().st_size for p in big)
    tot_after = 0
    details = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for rel, b, a in ex.map(optimize_one_mp3, big):
            tot_after += a
            if a < b:
                details.append((b - a, rel, b, a))
    details.sort(reverse=True)
    print(f"[MP3] {len(big)} heavy MP3s checked in {time.time()-t0:.1f}s: "
          f"{tot_before/1e6:.1f} MB -> {tot_after/1e6:.1f} MB (saved {(tot_before-tot_after)/1e6:.1f} MB)")
    for _, rel, b, a in details[:8]:
        print(f"      - {rel}: {b/1e6:.1f}MB -> {a/1e6:.1f}MB")


def optimize_one_webm(webm_path: Path) -> tuple[str, int, int]:
    orig = webm_path.stat().st_size
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height", "-of", "json", str(webm_path)],
        capture_output=True, text=True,
    )
    info = json.loads(probe.stdout) if probe.stdout else {}
    vstreams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    astreams = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not vstreams:
        return (webm_path.relative_to(OUT).as_posix(), orig, orig)

    w = int(vstreams[0].get("width", 0) or 0)
    h = int(vstreams[0].get("height", 0) or 0)
    # Skip tiny audio-placeholder webms (16x16) and already-small 720p webms
    if w <= 64 or (w <= 1280 and orig < 3 * 1024 * 1024):
        return (webm_path.relative_to(OUT).as_posix(), orig, orig)

    tmp = webm_path.with_suffix(".tmp_opt.webm")
    vf = "scale='min(1280,iw)':-2:flags=lanczos"
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(webm_path),
        "-vf", vf,
        "-c:v", "libvpx", "-crf", "26", "-b:v", "2000k",
        "-deadline", "good", "-cpu-used", "3", "-threads", "4",
        "-pix_fmt", "yuv420p",
    ]
    if astreams:
        cmd += ["-c:a", "libvorbis", "-b:a", "112k", "-ar", "44100"]
    else:
        cmd += ["-an"]
    cmd.append(str(tmp))

    r = subprocess.run(cmd, capture_output=True)
    if r.returncode == 0 and tmp.exists():
        new_sz = tmp.stat().st_size
        # Replace if smaller OR if we downscaled from >720p (CPU decode benefit on Switch!)
        if new_sz > 0 and (new_sz < orig or w > 1280):
            tmp.replace(webm_path)
            return (webm_path.relative_to(OUT).as_posix(), orig, new_sz)
        tmp.unlink(missing_ok=True)
    else:
        tmp.unlink(missing_ok=True)
    return (webm_path.relative_to(OUT).as_posix(), orig, orig)


def optimize_all_webm():
    t0 = time.time()
    webms = sorted({str(p).lower(): p for p in OUT.rglob("*.webm")}.values())
    tot_before = sum(p.stat().st_size for p in webms)
    tot_after = 0
    details = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        for rel, b, a in ex.map(optimize_one_webm, webms):
            tot_after += a
            if a != b:
                details.append((b - a, rel, b, a))
    details.sort(reverse=True)
    print(f"[WEBM] {len(webms)} videos processed in {time.time()-t0:.1f}s: "
          f"{tot_before/1e6:.1f} MB -> {tot_after/1e6:.1f} MB (saved {(tot_before-tot_after)/1e6:.1f} MB)")
    for _, rel, b, a in details[:10]:
        print(f"      - {rel}: {b/1e6:.1f}MB -> {a/1e6:.1f}MB")


if __name__ == "__main__":
    print("=== PHASE 3: SWITCH ASSET OPTIMIZATION ===")
    optimize_all_snd()
    optimize_all_mp3()
    optimize_all_webm()
    # Final total size
    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"\n[TOTAL] build_switch/switch/mkt_remake/ size: {total/(1024*1024):.1f} MB")
