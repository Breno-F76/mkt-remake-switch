#!/usr/bin/env python3
"""
Phase 3B: Switch 720p/1080p SFFv2 Sprite Optimizer for build_switch/switch/mkt_remake/
Downscales oversized WebP (fmt=13) and PNG (fmt=10,11,12) sprite payloads inside SFFv2 files
while PRESERVING the exact logical (w, h, axis_x, axis_y) in the SFFv2 sprite headers.
Because OpenGL ES samples standalone streamed textures with normalized [0..1] UVs over rp.size,
every sprite renders at its EXACT original size, offset, and hitbox while cutting Switch CPU
decode time, GPU VRAM, Go heap, and SD size by 4x-16x!
Never modifies MKT_Remake_2026.12.16/.
"""
import concurrent.futures
import io
import os
import struct
import sys
import time
from pathlib import Path
from PIL import Image

OUT = Path(r"c:\Users\Usuario\Documents\Projetos\Port MK Remake\build_switch\switch\mkt_remake")

# Keep crisp menu UI / fonts untouched
SKIP_REL_PREFIXES = (
    "font/",
    "data/selecao_modo.sff",
    "data/glyphs_mk.sff",
)


def target_dims(rel_posix: str, fmt: int, w: int, h: int) -> tuple[int, int] | None:
    """Return (nw, nh) if sprite should be downscaled, else None."""
    m = max(w, h)
    if m <= 256 or w < 4 or h < 4:
        return None

    is_char = rel_posix.startswith("chars/")
    if fmt == 10:
        # Indexed PNG8: keep up to 768px for chars (8-bit is 4x smaller than RGBA, avoids NEAREST aliasing)
        cap = 768 if is_char else 1024
        if m <= cap:
            return None
        scale = cap / m
    else:
        # True-color WebP (13) or PNG24/32 (11,12)
        if is_char:
            if m <= 512:
                return None
            # Cap at 512px without needlessly halving 513..960px fighters
            scale = 512.0 / m
        else:
            if m <= 640:
                return None
            # Stages / FX / UI backgrounds: cap at 1024px (0.5x for >1280px)
            scale = min(1024.0 / m, 0.67 if m <= 1280 else 0.5)

    nw = max(2, int(round(w * scale)))
    nh = max(2, int(round(h * scale)))
    if nw >= w and nh >= h:
        return None
    return (nw, nh)


def reencode_payload(rel_posix: str, fmt: int, payload: bytes, hdr_w: int, hdr_h: int) -> tuple[bytes, bool]:
    """Re-encode SFFv2 sprite payload (4-byte uncomp size + PNG/WebP) if oversized."""
    if len(payload) <= 4 or fmt not in (10, 11, 12, 13):
        return payload, False
    img_bytes = payload[4:]
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            w, h = im.size
            # Idempotent: if already downscaled below SFFv2 header logical size, skip!
            if w < hdr_w or h < hdr_h:
                return payload, False
            dims = target_dims(rel_posix, fmt, w, h)
            if dims is None:
                return payload, False
            nw, nh = dims
            buf = io.BytesIO()
            if fmt == 10:
                if im.mode != "P":
                    return payload, False
                resized = im.resize((nw, nh), Image.Resampling.NEAREST)
                resized.save(buf, format="PNG", optimize=False, compress_level=6)
                uncomp = nw * nh
            elif fmt in (11, 12):
                resized = im.convert("RGBA" if fmt == 12 else "RGB").resize((nw, nh), Image.Resampling.LANCZOS)
                resized.save(buf, format="PNG", optimize=False, compress_level=6)
                uncomp = nw * nh * (4 if fmt == 12 else 3)
            else:  # fmt == 13 (WebP)
                resized = im.convert("RGBA").resize((nw, nh), Image.Resampling.LANCZOS)
                # Fast-decoding lossy VP8/VP8X WebP with crisp alpha
                resized.save(buf, format="WEBP", quality=82, method=2)
                uncomp = nw * nh * 4
            new_img = buf.getvalue()
            new_payload = struct.pack("<I", uncomp) + new_img
            # Accept whenever pixels were reduced (even if tiny sprite had similar compressed size,
            # smaller dimensions = huge RAM/CPU decode win on Switch!)
            return new_payload, True
    except Exception:
        return payload, False


def optimize_one_sff(sff_path: Path) -> tuple[str, int, int, int]:
    rel = sff_path.relative_to(OUT).as_posix()
    for pref in SKIP_REL_PREFIXES:
        if rel.lower().startswith(pref.lower()):
            sz = sff_path.stat().st_size
            return (rel, sz, sz, 0)

    data = sff_path.read_bytes()
    orig_sz = len(data)
    if orig_sz < 68 or not data.startswith(b"ElecbyteSpr") or data[15] != 2:
        return (rel, orig_sz, orig_sz, 0)

    spr_off, num_spr = struct.unpack_from("<II", data, 36)
    pal_off, num_pal = struct.unpack_from("<II", data, 44)
    loff, llen, toff, tlen = struct.unpack_from("<IIII", data, 52)

    if spr_off + num_spr * 28 > orig_sz or pal_off + num_pal * 16 > orig_sz:
        return (rel, orig_sz, orig_sz, 0)

    # Parse sprite nodes
    spr_nodes = []
    for i in range(num_spr):
        o = spr_off + i * 28
        spr_nodes.append(list(struct.unpack_from("<HHHHhhHBBIIHH", data, o)))

    # Quick check: does this SFF have ANY candidate sprite to downscale?
    has_candidate = False
    for node in spr_nodes:
        grp, num, w, h, x, y, link, fmt, col, doff, dlen, pal, flg = node
        if dlen > 4 and fmt in (10, 11, 12, 13) and target_dims(rel, fmt, w, h) is not None:
            has_candidate = True
            break
    if not has_candidate:
        return (rel, orig_sz, orig_sz, 0)

    # Parse palette nodes (16 bytes each: grp, num, cols, link, doff, dlen)
    pal_nodes = []
    for i in range(num_pal):
        o = pal_off + i * 16
        pal_nodes.append(list(struct.unpack_from("<HHHHII", data, o)))

    # Rebuild ldata (palettes first, then ldata sprites) and tdata (tdata sprites)
    new_ldata = bytearray()
    new_tdata = bytearray()

    # Preserve palette data in ldata (deduped by original offset/len)
    pal_map = {}
    for pnode in pal_nodes:
        pgrp, pnum, pcols, plink, pdoff, pdlen = pnode
        if pdlen == 0:
            continue
        key = (pdoff, pdlen)
        if key not in pal_map:
            new_off = len(new_ldata)
            new_ldata.extend(data[loff + pdoff:loff + pdoff + pdlen])
            # Pad to 4 bytes
            pad = (4 - (len(new_ldata) % 4)) % 4
            if pad:
                new_ldata.extend(b"\x00" * pad)
            pal_map[key] = new_off
        pnode[4] = pal_map[key]

    # Process sprites (deduped by (is_tdata, doff, dlen, fmt))
    spr_map = {}
    resized_count = 0
    for node in spr_nodes:
        grp, num, w, h, x, y, link, fmt, col, doff, dlen, pal, flg = node
        if dlen == 0:
            continue
        is_tdata = (flg & 1) != 0
        key = (is_tdata, doff, dlen, fmt)
        if key not in spr_map:
            base = toff if is_tdata else loff
            raw_payload = data[base + doff:base + doff + dlen]
            new_payload, did_resize = reencode_payload(rel, fmt, raw_payload, w, h)
            if did_resize:
                resized_count += 1
            target_buf = new_tdata if is_tdata else new_ldata
            new_off = len(target_buf)
            target_buf.extend(new_payload)
            pad = (4 - (len(target_buf) % 4)) % 4
            if pad:
                target_buf.extend(b"\x00" * pad)
            spr_map[key] = (new_off, len(new_payload))
        node[9], node[10] = spr_map[key]

    if resized_count == 0:
        return (rel, orig_sz, orig_sz, 0)

    # Assemble new SFFv2:
    # Keep bytes [0 .. min(loff, toff)] (header + sprite table + palette table), update tables & header offsets
    header_end = min(loff, toff) if tlen > 0 else loff
    if header_end < max(spr_off + num_spr * 28, pal_off + num_pal * 16):
        header_end = max(spr_off + num_spr * 28, pal_off + num_pal * 16)
    # Align ldata start to 16 bytes
    new_loff = (header_end + 15) & ~15
    prefix = bytearray(data[:header_end])
    if len(prefix) < new_loff:
        prefix.extend(b"\x00" * (new_loff - len(prefix)))

    # Write updated sprite & palette tables into prefix
    for i, node in enumerate(spr_nodes):
        struct.pack_into("<HHHHhhHBBIIHH", prefix, spr_off + i * 28, *node)
    for i, pnode in enumerate(pal_nodes):
        struct.pack_into("<HHHHII", prefix, pal_off + i * 16, *pnode)

    new_llen = len(new_ldata)
    new_toff = new_loff + new_llen
    new_tlen = len(new_tdata)
    struct.pack_into("<IIII", prefix, 52, new_loff, new_llen, new_toff, new_tlen)

    out_bytes = bytes(prefix) + bytes(new_ldata) + bytes(new_tdata)
    tmp = sff_path.with_suffix(".sff.tmp")
    tmp.write_bytes(out_bytes)
    tmp.replace(sff_path)
    return (rel, orig_sz, len(out_bytes), resized_count)


def main():
    t0 = time.time()
    if len(sys.argv) > 1:
        sffs = []
        for arg in sys.argv[1:]:
            p = OUT / arg
            if p.is_dir():
                sffs.extend({str(x).lower(): x for x in p.rglob("*.sff")}.values())
            elif p.is_file():
                sffs.append(p)
        sffs = sorted({str(x).lower(): x for x in sffs}.values(), key=lambda p: p.stat().st_size, reverse=True)
    else:
        seen = {str(p).lower(): p for p in OUT.rglob("*.sff")}
        sffs = sorted(seen.values(), key=lambda p: p.stat().st_size, reverse=True)

    print(f"=== PHASE 3B: SWITCH 720p/1080p SFFv2 OPTIMIZER ({len(sffs)} .sff files) ===")
    tot_before = tot_after = tot_resized = 0
    top = []
    workers = max(2, min(8, (os.cpu_count() or 4)))
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
        for rel, b, a, rc in ex.map(optimize_one_sff, sffs):
            tot_before += b
            tot_after += a
            tot_resized += rc
            if rc > 0:
                top.append((b - a, rel, b, a, rc))

    top.sort(reverse=True)
    print(f"[SFF] Done in {time.time()-t0:.1f}s | {tot_resized} oversized sprites optimized")
    print(f"[SFF] Total SFF size: {tot_before/1e6:.1f} MB -> {tot_after/1e6:.1f} MB (saved {(tot_before-tot_after)/1e6:.1f} MB)")
    for _, rel, b, a, rc in top[:15]:
        print(f"      - {rel}: {b/1e6:.1f}MB -> {a/1e6:.1f}MB ({rc} sprites)")


if __name__ == "__main__":
    main()
