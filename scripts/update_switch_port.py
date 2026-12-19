#!/usr/bin/env python3
"""
Mortal Kombat Trilogy Remake - Nintendo Switch Port
Pipeline Unificado de Atualizacao Incremental + Overrides + FTP Sync + Patch Export
Criador do Port Switch: Breno

Exemplos de uso:
  # 1. Atualizar a partir de uma nova versao oficial de PC (otimiza so o que mudou):
  python scripts/update_switch_port.py --src "MKT_Remake_2027.01.10"

  # 2. Aplicar apenas seus arquivos customizados de overrides/ e mandar pro Switch via FTP:
  python scripts/update_switch_port.py --overrides-only --ftp 192.168.18.8

  # 3. Exportar um pacote .zip leve de atualizacao (para GitHub Releases / amigos):
  python scripts/update_switch_port.py --export-patch dist/mkt_remake_switch_patch.zip
"""
import argparse
import ftplib
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRC = ROOT / "MKT_Remake_2026.12.16"
OUT = ROOT / "build_switch" / "switch" / "mkt_remake"
OVERRIDES = ROOT / "overrides"
NRO_SRC = ROOT / "ikemen-nx" / "out" / "mkt_remake.nro"
STOCK_ZSS_DIR = ROOT / "ikemen-nx" / "ikemen" / "data"
MANIFEST_PATH = ROOT / "scripts" / ".cache" / "update_manifest.json"

EXCLUDE_DIRS = {"lib", "hdr", "lut", "_backup_0.2.1", "cyrax3d"}
EXCLUDE_EXTS = {".exe", ".dll", ".bat", ".pdb", ".glb"}
EXCLUDE_SUBSTRINGS = (".antes_", ".bak", "backup")

TOWER_ST_FILES = [
    "data/Fatality.st",
    "data/MKP/Fatality.st",
    "data/MKP/go.st",
    "data/MKP_1080/Fatality.st",
    "data/MKP_1080/Fatality_2.st",
    "data/classico/MKP/Go.st",
    "data/classico/MKP_1080/Go.st",
    "data/classico/MKP_1080/Go_2.st",
]

STAGE_VIDEO_SCALES = {
    "stages/UMK3/The_Waterfront_HD.def": ("Waterfront_ceu_v3.webm", "2, 2"),
    "stages/bank.def": ("rof5.webm", "1.5, 1.5"),
    "stages/MK3/bank2.def": ("rof5.webm", "1.5, 1.5"),
    "stages/rooftop.def": ("rof3.webm", "1.5, 1.5"),
    "stages/Reptile_Lair/Reptile_Lair_Intro.def": ("reptile_intro.webm", "1.6667, 1.6667"),
    "stages/blue_portal_movie.def": ("bluePort.webm", "2.25, 2.25"),
}


def file_sig(p: Path) -> str:
    st = p.stat()
    return f"{st.st_size}:{int(st.st_mtime)}"


def sha256_short(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def should_skip(rel_posix: str) -> bool:
    low = rel_posix.lower()
    parts = low.split("/")
    if any(p in EXCLUDE_DIRS for p in parts):
        return True
    ext = Path(low).suffix
    if ext in EXCLUDE_EXTS:
        return True
    if any(sub in low for sub in EXCLUDE_SUBSTRINGS):
        return True
    return False


def optimize_sff_file(src: Path, dst: Path, rel_posix: str):
    """Auto-crop padded transparent canvases (chars) & cap to Switch 720p/1080p budget."""
    if rel_posix.lower().startswith(("font/", "data/selecao_modo.sff", "data/glyphs_mk.sff")):
        shutil.copy2(src, dst)
        return

    data = src.read_bytes()
    if len(data) < 68 or not data.startswith(b"ElecbyteSpr") or data[15] != 2:
        shutil.copy2(src, dst)
        return

    is_char = rel_posix.startswith("chars/")
    is_living_forest = rel_posix.lower() == "stages/mk2/living_forest.sff"

    spr_off, num_spr = struct.unpack_from("<II", data, 36)
    pal_off, num_pal = struct.unpack_from("<II", data, 44)
    loff, llen, toff, tlen = struct.unpack_from("<IIII", data, 52)
    nodes = [list(struct.unpack_from("<HHHHhhHBBIIHH", data, spr_off + i * 28)) for i in range(num_spr)]
    pals = [list(struct.unpack_from("<HHHHII", data, pal_off + i * 16)) for i in range(num_pal)]

    shifts = {}
    nld, ntd = bytearray(), bytearray()

    for i, nd in enumerate(nodes):
        g, n, w, h, ax, ay, link, fmt, cd, doff, dlen, pal, flags = nd
        if dlen == 0:
            continue
        is_t = bool(flags & 1)
        base = toff if is_t else loff
        pl = data[base + doff : base + doff + dlen]
        new_pl = pl

        if dlen > 4 and fmt in (10, 11, 12, 13):
            try:
                with Image.open(io.BytesIO(pl[4:])) as im:
                    iw, ih = im.size
                    if is_living_forest and g in (1, 2, 3, 4) and fmt == 13:
                        m = max(iw, ih)
                        if m > 320:
                            sc = 320.0 / m
                            nw, nh = max(2, int(round(iw * sc))), max(2, int(round(ih * sc)))
                            buf = io.BytesIO()
                            im.convert("RGBA").resize((nw, nh), Image.Resampling.LANCZOS).save(buf, format="WEBP", quality=80, method=2)
                            new_pl = struct.pack("<I", nw * nh * 4) + buf.getvalue()
                    elif fmt == 10 and im.mode == "P":
                        im_w = im
                        bw, bh = iw, ih
                        if is_char and g < 9000 and max(iw, ih) > 600:
                            bbox = im.point(lambda v: 0 if v == 0 else 255, "L").getbbox()
                            if bbox:
                                x0, y0, x1, y1 = bbox
                                cbw, cbh = x1 - x0, y1 - y0
                                if (cbw * cbh) < (iw * ih) * 0.85:
                                    im_w = im.crop(bbox)
                                    bw, bh = cbw, cbh
                                    nd[2], nd[3] = bw, bh
                                    nd[4], nd[5] = ax - x0, ay - y0
                                    shifts[i] = (x0, y0, bw, bh)
                        cap = 768 if is_char else 1024
                        m = max(bw, bh)
                        if m > cap:
                            sc = cap / m
                            im_w = im_w.resize((max(2, int(round(bw * sc))), max(2, int(round(bh * sc)))), Image.Resampling.NEAREST)
                        if im_w is not im:
                            buf = io.BytesIO()
                            im_w.save(buf, format="PNG", optimize=False, compress_level=6)
                            rw, rh = im_w.size
                            new_pl = struct.pack("<I", rw * rh) + buf.getvalue()
                    elif fmt in (11, 12, 13):
                        rgba = im.convert("RGBA")
                        im_w = rgba
                        bw, bh = iw, ih
                        changed = False
                        if is_char and g < 9000 and max(iw, ih) > 700:
                            bbox = rgba.getchannel("A").getbbox()
                            if bbox:
                                x0, y0, x1, y1 = bbox
                                cbw, cbh = x1 - x0, y1 - y0
                                if (cbw * cbh) < (iw * ih) * 0.85:
                                    im_w = rgba.crop(bbox)
                                    bw, bh = cbw, cbh
                                    nd[2], nd[3] = bw, bh
                                    nd[4], nd[5] = ax - x0, ay - y0
                                    shifts[i] = (x0, y0, bw, bh)
                                    changed = True
                        cap = 512 if is_char else 1024
                        m = max(bw, bh)
                        if m > cap:
                            sc = cap / m
                            im_w = im_w.resize((max(2, int(round(bw * sc))), max(2, int(round(bh * sc)))), Image.Resampling.LANCZOS)
                            changed = True
                        if changed:
                            buf = io.BytesIO()
                            rw, rh = im_w.size
                            if fmt == 13:
                                im_w.save(buf, format="WEBP", quality=84, method=2)
                                uncomp = rw * rh * 4
                            elif fmt == 12:
                                im_w.save(buf, format="PNG", optimize=False, compress_level=6)
                                uncomp = rw * rh * 4
                            else:
                                im_w.convert("RGB").save(buf, format="PNG", optimize=False, compress_level=6)
                                uncomp = rw * rh * 3
                            new_pl = struct.pack("<I", uncomp) + buf.getvalue()
            except Exception:
                pass

        if is_t:
            nd[9], nd[10] = len(ntd), len(new_pl)
            ntd.extend(new_pl)
        else:
            nd[9], nd[10] = len(nld), len(new_pl)
            nld.extend(new_pl)

    for nd in nodes:
        if nd[10] == 0:
            cur = nd[6]
            seen = set()
            while cur < len(nodes) and nodes[cur][10] == 0 and cur not in seen:
                seen.add(cur)
                cur = nodes[cur][6]
            if cur in shifts:
                x0, y0, bw, bh = shifts[cur]
                nd[2], nd[3] = bw, bh
                nd[4] -= x0
                nd[5] -= y0

    for pnd in pals:
        if pnd[5] > 0:
            pb = data[loff + pnd[4] : loff + pnd[4] + pnd[5]]
            pnd[4] = len(nld)
            nld.extend(pb)

    out = bytearray(data[:spr_off])
    for nd in nodes:
        out.extend(struct.pack("<HHHHhhHBBIIHH", *nd))
    npo = len(out)
    for pnd in pals:
        out.extend(struct.pack("<HHHHII", *pnd))
    nlo = len(out)
    out.extend(nld)
    nto = len(out)
    out.extend(ntd)
    struct.pack_into("<II", out, 36, spr_off, num_spr)
    struct.pack_into("<II", out, 44, npo, num_pal)
    struct.pack_into("<IIII", out, 52, nlo, len(nld), nto, len(ntd))
    dst.write_bytes(out)


def apply_switch_patches(changed_rel: set[str]):
    """Re-apply Switch-specific patches idempotently onto build_switch/switch/mkt_remake/."""
    # 1. Copy latest compiled .nro
    if NRO_SRC.exists():
        dst_nro = OUT / "mkt_remake.nro"
        if not dst_nro.exists() or file_sig(NRO_SRC) != file_sig(dst_nro):
            shutil.copy2(NRO_SRC, dst_nro)
            changed_rel.add("mkt_remake.nro")

    # 2. Stock Ikemen GO v1.0.0 ZSS files
    for zname in ("system.zss", "guardbreak.zss"):
        src_z = STOCK_ZSS_DIR / zname
        dst_z = OUT / "data" / zname
        if src_z.exists() and (not dst_z.exists() or sha256_short(src_z) != sha256_short(dst_z)):
            shutil.copy2(src_z, dst_z)
            changed_rel.add(f"data/{zname}")

    # 3. Disable broken BattleplanIntro.def (BattleplanIntro.sff missing in PC mod)
    for p in OUT.glob("chars/*/*.def"):
        raw = p.read_bytes()
        new = re.sub(rb"(?im)^(\s*intro\.storyboard\s*=\s*BattleplanIntro\.def\b)", rb";\1 ; disabled: BattleplanIntro.sff missing", raw)
        if new != raw:
            p.write_bytes(new)
            changed_rel.add(p.relative_to(OUT).as_posix())

    # 4. Fix Tower portrait scale in the 8 .st files
    new_sc = b"scale = ifelse(localcoord x > 400, .216*(localcoord x/400.0), .26), ifelse(localcoord x > 400, .216*(localcoord x/400.0), .26)"
    for rel in TOWER_ST_FILES:
        p = OUT / rel
        if not p.exists():
            continue
        raw = p.read_bytes()
        # Replace original hardcoded .26,.26 near anim = 9100
        def repl_block(m):
            blk = m.group(0)
            if b"ifelse(localcoord" in blk:
                return blk
            return re.sub(rb"scale\s*=\s*\.26\s*,\s*\.26", new_sc, blk)
        new = re.sub(rb"anim\s*=\s*9100[\s\S]{0,300}?scale\s*=\s*\.26\s*,\s*\.26", repl_block, raw)
        if new != raw:
            p.write_bytes(new)
            changed_rel.add(rel)

    # 5. Fix Kabal back-dash giant Explod
    kabal_sp = OUT / "chars/Kabal/Sp.st"
    if kabal_sp.exists():
        txt = kabal_sp.read_text(errors="replace")
        pat = r"(\[State 0, Explod\]\s*type = Explod\s*trigger1 = time = 0\s*anim = 1400\s*pos = 0,0\s*postype = p1\s*facing = -1\s*)(bindtime = 1)"
        new_txt = re.sub(pat, r"\1scale = const(size.xscale),const(size.yscale)\n\2", txt)
        if new_txt != txt:
            kabal_sp.write_text(new_txt, encoding="utf-8")
            changed_rel.add("chars/Kabal/Sp.st")

    # 6. Arcade tower RNG re-roll fix
    arcade_lua = OUT / "external/script/arcade.lua"
    if arcade_lua.exists():
        txt = arcade_lua.read_text(errors="replace")
        if "and rt== nill" in txt:
            old_blk = re.search(r"if not continued\(\) and r1== nill[\s\S]*?stg4= math\.random\(1,5\) end", txt)
            if old_blk:
                rep = (
                    "if not continued() then\n"
                    "\t\tr1= math.random(1,7)\n\t\tr2= math.random(1,11)\n\t\tr3= math.random(1,13)\n"
                    "\t\tr4= math.random(1,15)\n\t\trt= math.random(1,24)\n"
                    "\t\tstg1= math.random(1,6)\n\t\tstg2= math.random(1,6)\n\t\tstg3= math.random(1,9)\n\t\tstg4= math.random(1,5)\n\tend"
                )
                arcade_lua.write_text(txt[:old_blk.start()] + rep + txt[old_blk.end():], encoding="utf-8")
                changed_rel.add("external/script/arcade.lua")

    # 7. WaterfrontFX rain volume & tower thunder gate
    wf = OUT / "stages/UMK3/WaterfrontFX.cns"
    if wf.exists():
        txt = wf.read_text(errors="replace")
        nt = txt.replace(
            "value = 1,0\nchannel = 10\nvolumescale = 50",
            "value = 1,0\nchannel = 10\nvolumescale = 30",
        )
        nt = nt.replace(
            "trigger1 = !ishelper && (var(3) > 0 && gametime = var(3) && var(4) = 0)",
            "trigger1 = !ishelper && (roundstate = 2 || roundstate = 3) && (var(3) > 0 && gametime = var(3) && var(4) = 0)",
        )
        nt = nt.replace(
            "trigger1 = !ishelper && (var(3) > 0 && gametime = var(3) && var(4) = 1)",
            "trigger1 = !ishelper && (roundstate = 2 || roundstate = 3) && (var(3) > 0 && gametime = var(3) && var(4) = 1)",
        )
        if nt != txt:
            wf.write_text(nt, encoding="utf-8")
            changed_rel.add("stages/UMK3/WaterfrontFX.cns")


def apply_overrides(changed_rel: set[str]):
    """Copy every file in overrides/ onto build_switch/switch/mkt_remake/ (highest priority)."""
    if not OVERRIDES.exists():
        return
    count = 0
    for p in OVERRIDES.rglob("*"):
        if not p.is_file() or p.name.lower() == "readme.txt":
            continue
        rel = p.relative_to(OVERRIDES).as_posix()
        dst = OUT / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists() or sha256_short(p) != sha256_short(dst):
            shutil.copy2(p, dst)
            changed_rel.add(rel)
            count += 1
    print(f"[overrides] Applied {count} custom override file(s).")


def sync_ftp(host: str, port: int, rel_files: list[str]):
    if not rel_files:
        print("[ftp] Nothing changed to upload.")
        return
    ftp = ftplib.FTP()
    ftp.encoding = "utf-8"
    ftp.connect(host, port, timeout=25)
    ftp.login()
    print(f"[ftp] Connected to {host}:{port} -> uploading {len(rel_files)} file(s)...")
    t0 = time.time()
    for rel in sorted(rel_files):
        loc = OUT / rel
        if not loc.exists():
            continue
        rem = "/switch/mkt_remake/" + rel
        # Ensure parent dirs exist on Switch SD
        parts = rel.split("/")[:-1]
        cur = "/switch/mkt_remake"
        for part in parts:
            cur += "/" + part
            try:
                ftp.mkd(cur)
            except Exception:
                pass
        with loc.open("rb") as f:
            ftp.storbinary("STOR " + rem, f, blocksize=65536)
        print(f"  OK {rel} ({loc.stat().st_size/1e6:.2f} MB)")
    ftp.quit()
    print(f"[ftp] Done in {time.time()-t0:.2f}s.")


def export_patch_zip(zip_out: Path):
    """Export lightweight Switch update patch (.nro + Switch scripts/configs/glyphs + overrides/)."""
    zip_out.parent.mkdir(parents=True, exist_ok=True)
    patch_rels = [
        "mkt_remake.nro",
        "save/config.ini",
        "data/system.def",
        "data/glyphs_mk.sff",
        "data/system.zss",
        "data/guardbreak.zss",
        "external/script/main.lua",
        "external/script/plusultra.lua",
        "external/script/start.lua",
        "external/script/arcade.lua",
        "chars/Kabal/Sp.st",
        "stages/UMK3/WaterfrontFX.cns",
        *TOWER_ST_FILES,
        *STAGE_VIDEO_SCALES.keys(),
    ]
    # Add any files from overrides/
    if OVERRIDES.exists():
        for p in OVERRIDES.rglob("*"):
            if p.is_file() and p.name.lower() != "readme.txt":
                rel = p.relative_to(OVERRIDES).as_posix()
                if rel not in patch_rels:
                    patch_rels.append(rel)

    with zipfile.ZipFile(zip_out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        added = 0
        for rel in patch_rels:
            loc = OUT / rel
            if loc.exists():
                zf.write(loc, arcname=f"switch/mkt_remake/{rel}")
                added += 1
    print(f"[patch] Exported {added} files -> {zip_out} ({zip_out.stat().st_size/1e6:.2f} MB)")


def main():
    ap = argparse.ArgumentParser(description="MKT Remake Switch Incremental Updater & Override Manager (by Breno)")
    ap.add_argument("--src", type=Path, default=DEFAULT_SRC, help="Pasta da versao oficial PC do MKT Remake")
    ap.add_argument("--overrides-only", action="store_true", help="Aplica apenas overrides/ + .nro (muito rapido)")
    ap.add_argument("--ftp", type=str, default="", help="IP do Switch com Sphaira FTP (ex: 192.168.18.8)")
    ap.add_argument("--port", type=int, default=5000, help="Porta FTP do Switch (padrao: 5000)")
    ap.add_argument("--export-patch", type=Path, default=None, help="Exporta pacote .zip leve de patch")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    changed_rel: set[str] = set()

    if not args.overrides_only:
        src = args.src.resolve()
        if not src.exists():
            print(f"ERRO: pasta fonte nao encontrada: {src}", file=sys.stderr)
            sys.exit(1)
        print(f"[sync] Scanning PC source: {src}")
        copied = opt_sff = skipped = 0
        for p in src.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(src).as_posix()
            if should_skip(rel):
                skipped += 1
                continue
            sig = file_sig(p)
            dst = OUT / rel
            if manifest.get(rel) == sig and dst.exists():
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            ext = p.suffix.lower()
            if ext == ".sff":
                optimize_sff_file(p, dst, rel)
                opt_sff += 1
            elif ext == ".webm":
                if rel.lower() == "video/select.webm":
                    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(p), "-vf", "scale=640:360:flags=lanczos", "-c:v", "libvpx", "-b:v", "900k", "-crf", "22", "-cpu-used", "2", "-an", str(dst)], check=False)
                else:
                    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(p), "-vf", "scale='min(1280,iw)':-2:flags=lanczos", "-c:v", "libvpx", "-b:v", "1800k", "-crf", "20", "-cpu-used", "2", "-c:a", "libvorbis", "-q:a", "4", str(dst)], check=False)
            else:
                shutil.copy2(p, dst)
            manifest[rel] = sig
            changed_rel.add(rel)
            copied += 1
        MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print(f"[sync] Updated {copied} file(s) ({opt_sff} SFFs optimized, {skipped} PC-only skipped).")

    apply_switch_patches(changed_rel)
    apply_overrides(changed_rel)

    if args.export_patch:
        export_patch_zip(args.export_patch)

    if args.ftp:
        sync_ftp(args.ftp, args.port, list(changed_rel))

    print(f"[done] Total changed files: {len(changed_rel)}")


if __name__ == "__main__":
    main()
