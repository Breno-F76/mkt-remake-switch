#!/usr/bin/env python3
"""
Delta FTP uploader for build_switch/switch/mkt_remake -> Switch (192.168.18.8:5000).
Compares remote file SIZE and only uploads files that changed!
Usage: python scripts/sync_switch_ftp.py [subpath1 subpath2 ...]
"""
import ftplib
import sys
import time
from pathlib import Path

HOST = "192.168.18.8"
PORT = 5000
LOCAL_ROOT = Path(r"c:\Users\Usuario\Documents\Projetos\Port MK Remake\build_switch\switch\mkt_remake")
REMOTE_ROOT = "/switch/mkt_remake"


def sync(targets: list[str]):
    t0 = time.time()
    ftp = ftplib.FTP(encoding="utf-8")
    ftp.connect(HOST, PORT, timeout=30)
    ftp.login()
    ftp.voidcmd("TYPE I")

    files = []
    for t in targets:
        p = LOCAL_ROOT / t
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() in {".sff", ".nro", ".lua", ".ini", ".def", ".zss"}:
                    files.append(f)

    # Deduplicate
    seen = {}
    for f in files:
        seen[str(f).lower()] = f
    files = sorted(seen.values())

    uploaded = skipped = failed = 0
    up_bytes = 0
    for f in files:
        rel = f.relative_to(LOCAL_ROOT).as_posix()
        rpath = f"{REMOTE_ROOT}/{rel}"
        lsz = f.stat().st_size
        try:
            rsz = ftp.size(rpath)
        except Exception:
            rsz = -1
        if rsz == lsz:
            skipped += 1
            continue
        try:
            with open(f, "rb") as fh:
                ftp.storbinary(f"STOR {rpath}", fh, blocksize=131072)
            uploaded += 1
            up_bytes += lsz
        except Exception as e:
            failed += 1
            print(f"  [WARN] skipped {rel}: {e}")
            continue
        if uploaded % 15 == 0:
            dt = max(0.1, time.time() - t0)
            print(f"  ... uploaded {uploaded} files ({up_bytes/1e6:.1f} MB @ {up_bytes/1e6/dt:.1f} MB/s)")

    # Ensure go_stdout.log is fresh
    try:
        ftp.delete(f"{REMOTE_ROOT}/go_stdout.log")
    except Exception:
        pass
    try:
        ftp.delete(f"{REMOTE_ROOT}/args.txt")
    except Exception:
        pass
    ftp.quit()
    dt = max(0.1, time.time() - t0)
    print(f"[SYNC] Done in {dt:.1f}s | Uploaded: {uploaded} files ({up_bytes/1e6:.1f} MB @ {up_bytes/1e6/dt:.1f} MB/s) | Skipped unchanged: {skipped}")


if __name__ == "__main__":
    targets = sys.argv[1:] or ["mkt_remake.nro", "data", "stages", "chars"]
    sync(targets)
