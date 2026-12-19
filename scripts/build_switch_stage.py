#!/usr/bin/env python3
"""
Phase 1 & Phase 2 automation for Mortal Kombat Trilogy Remake -> Nintendo Switch (Horizon OS / Ikemen NX .nro).
Creates build_switch/switch/mkt_remake/ without modifying MKT_Remake_2026.12.16/.
"""
import os
import re
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(r"c:\Users\Usuario\Documents\Projetos\Port MK Remake")
SRC = ROOT / "MKT_Remake_2026.12.16"
OUT = ROOT / "build_switch" / "switch" / "mkt_remake"
CACHE = ROOT / "scripts" / ".cache"
CACHE.mkdir(parents=True, exist_ok=True)

IKEMEN_NX_NRO_URL = "https://github.com/juanp9180-cmyk/ikemen-nx/releases/download/v0.3.2/ikemen.nro"
IKEMEN_NX_NRO_CACHE = CACHE / "ikemen_v0.3.2.nro"

EXCLUDED_TOP_DIRS = {"lib", "hdr", "lut"}
EXCLUDED_TOP_FILES = {"Mortal Kombat Trilogy Remake.exe", "migracao_log.txt"}
EXCLUDED_REL_PREFIXES = (
    "chars/cyrax3d/",
    "chars/backup_air_antes_ponto_amarelo.zip",
    "stages/stage3d",
    "save/logs/",
    "save/replays/",
)

NX_COMPAT_MARKER = "-- IKEMEN NX (SWITCH / HORIZON OS v1.0.0) COMPATIBILITY SHIM"
NX_COMPAT_SHIM = f"""--;===========================================================
{NX_COMPAT_MARKER}
--;===========================================================
do
\tlocal _origGameOption = gameOption
\tlocal _origModifyGameOption = modifyGameOption
\tlocal _nxFallbackOpts = {{
\t\t['Video.NeuralRender'] = false,
\t\t['Video.NeuralRenderPreset'] = 2,
\t\t['Video.NeuralRenderStyle'] = 0,
\t\t['Video.NeuralRenderIntensity'] = 100,
\t\t['Video.NeuralRenderPasses'] = 1,
\t\t['Video.ShowFPS'] = false,
\t\t['Config.CameraZoomMode'] = 'stage',
\t\t['Config.CameraZoomIn'] = 1.2,
\t\t['Config.CameraZoomOut'] = 0.7,
\t\t['Config.DynamicCamera'] = false,
\t\t['Options.Stage.Order'] = false,
\t\t['Options.MirrorMatch'] = true,
\t}}
\tif _origGameOption ~= nil then
\t\tfunction gameOption(query)
\t\t\tlocal ok, val = pcall(_origGameOption, query)
\t\t\tif ok then return val end
\t\t\tif _nxFallbackOpts[query] ~= nil then
\t\t\t\treturn _nxFallbackOpts[query]
\t\t\tend
\t\t\treturn false
\t\tend
\tend
\tif _origModifyGameOption ~= nil then
\t\tfunction modifyGameOption(query, val)
\t\t\tlocal ok = pcall(_origModifyGameOption, query, val)
\t\t\tif not ok then
\t\t\t\t_nxFallbackOpts[query] = val
\t\t\tend
\t\tend
\tend
\tif desktopResolution == nil then
\t\tfunction desktopResolution() return 1280, 720 end
\tend
\tif setVideoMode == nil then
\t\tfunction setVideoMode(w, h, fs) return false end
\tend
\tif saveGameOptionKeys == nil then
\t\tfunction saveGameOptionKeys(keys, cfgPath)
\t\t\tif saveGameOption ~= nil then
\t\t\t\tpcall(saveGameOption, cfgPath or getCommandLineValue('-config'))
\t\t\tend
\t\tend
\tend
\tif neuralRenderStatus == nil then
\t\tfunction neuralRenderStatus() return false, 'Indisponivel no Nintendo Switch' end
\tend
\tif showNotice == nil then
\t\tfunction showNotice(msg) end
\tend
\tif refreshCameraOptions == nil then
\t\tfunction refreshCameraOptions() end
\tend
\tif rematchHold == nil then
\t\tfunction rematchHold(flag) end
\tend
\tif rematchWaiting == nil then
\t\tfunction rematchWaiting() return false end
\tend
end

"""

# Fork-only INI keys to strip from save/config.ini so v1.0.0 parses cleanly
FORK_ONLY_INI_KEYS = {
    "Config.CameraZoomMode",
    "Config.CameraZoomIn",
    "Config.CameraZoomOut",
    "Config.DynamicCamera",
    "Debug.RetryLoadOnError",
    "Video.VRAMFallbackEnabled",
    "Video.VRAMSwapThresholdPercent",
    "Video.VRAMSwapCooldownFrames",
    "Video.SpriteStreaming",
    "Video.SpriteStreamingBudgetMB",
    "Video.GoMemoryLimitMB",
    "Video.NeuralRender",
    "Video.NeuralRenderPreset",
    "Video.NeuralRenderStyle",
    "Video.NeuralRenderIntensity",
    "Video.NeuralRenderPasses",
    "Video.ShowFPS",
    "Video.LifeBarTextureAtlasSize",
    "Video.StageTextureAtlasSize",
    "Video.CharacterTextureAtlasSize",
    "Video.FontTextureAtlasSize",
    "Video.TextureAtlasSize",
    "Sound.FocusLossVolume",
}

SWITCH_INI_OVERRIDES = {
    "Config.BootLoadingMode": "2",
    "Config.AfterImageMax": "64",
    "Config.ExplodMax": "256",
    "Config.HelperMax": "256",
    "Config.ProjectileMax": "128",
    "Video.RenderMode": "OpenGL ES 3.2",
    "Video.GameWidth": "1280",
    "Video.GameHeight": "720",
    "Video.WindowWidth": "0",
    "Video.WindowHeight": "0",
    "Video.Fullscreen": "1",
    "Video.Borderless": "0",
    "Video.RGBSpriteBilinearFilter": "0",
    "Video.VSync": "1",
    "Video.MSAA": "0",
    "Video.EnableModel": "0",
    "Video.EnableModelShadow": "0",
    "Sound.BGMRAMBuffer": "0",
}


def should_exclude(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    if parts[0] in EXCLUDED_TOP_DIRS:
        return True
    if len(parts) == 1 and parts[0] in EXCLUDED_TOP_FILES:
        return True
    if ".antes_" in parts[-1]:
        return True
    for pref in EXCLUDED_REL_PREFIXES:
        if rel_posix.startswith(pref):
            return True
    return False


def stage_files():
    OUT.mkdir(parents=True, exist_ok=True)
    copied = 0
    skipped_unchanged = 0
    excluded_files = 0
    excluded_bytes = 0
    staged_bytes = 0

    for dirpath, dirnames, filenames in os.walk(SRC):
        rel_dir = Path(dirpath).relative_to(SRC).as_posix()
        if rel_dir == ".":
            rel_dir = ""
        # Prune excluded directories early
        pruned = []
        for d in list(dirnames):
            rel_sub = f"{rel_dir}/{d}/" if rel_dir else f"{d}/"
            if should_exclude(rel_sub):
                # Count excluded bytes inside pruned dir
                for p in (Path(dirpath) / d).rglob("*"):
                    if p.is_file():
                        excluded_files += 1
                        excluded_bytes += p.stat().st_size
                pruned.append(d)
        for d in pruned:
            dirnames.remove(d)

        for fn in filenames:
            rel_file = f"{rel_dir}/{fn}" if rel_dir else fn
            src_file = Path(dirpath) / fn
            st = src_file.stat()
            if should_exclude(rel_file):
                excluded_files += 1
                excluded_bytes += st.st_size
                continue
            dst_file = OUT / rel_file
            # Always keep save/config.ini and external/script/main.lua freshly patched after copy
            if dst_file.exists() and rel_file not in {"save/config.ini", "external/script/main.lua"}:
                dst_st = dst_file.stat()
                if dst_st.st_size == st.st_size and int(dst_st.st_mtime) == int(st.st_mtime):
                    skipped_unchanged += 1
                    staged_bytes += dst_st.st_size
                    continue
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            copied += 1
            staged_bytes += st.st_size

    # Ensure save/logs and save/replays exist empty
    (OUT / "save" / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "save" / "replays").mkdir(parents=True, exist_ok=True)

    print(f"[STAGE] Copied: {copied}, Up-to-date: {skipped_unchanged}")
    print(f"[STAGE] Excluded: {excluded_files} files ({excluded_bytes / (1024*1024):.1f} MB removed)")
    print(f"[STAGE] Staged game data size: {staged_bytes / (1024*1024):.1f} MB")


def install_ikemen_nro():
    custom_nro = ROOT / "ikemen-nx" / "out" / "mkt_remake.nro"
    dst = OUT / "mkt_remake.nro"
    if custom_nro.exists():
        shutil.copy2(custom_nro, dst)
        print(f"[NRO] Installed custom {dst.name} ({dst.stat().st_size / (1024*1024):.2f} MB)")
    else:
        if not IKEMEN_NX_NRO_CACHE.exists():
            print(f"[NRO] Downloading Ikemen NX v0.3.2 from {IKEMEN_NX_NRO_URL} ...")
            req = urllib.request.Request(IKEMEN_NX_NRO_URL, headers={"User-Agent": "MKT-Switch-Port/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                IKEMEN_NX_NRO_CACHE.write_bytes(r.read())
        shutil.copy2(IKEMEN_NX_NRO_CACHE, dst)
        print(f"[NRO] Installed stock {dst.name} ({dst.stat().st_size / (1024*1024):.2f} MB)")

    args_txt = OUT / "args.txt"
    args_txt.write_text("-nxconsolelog -nxheapprofile\n", encoding="utf-8")
    print(f"[NRO] Wrote {args_txt.name} (-nxconsolelog -nxheapprofile)")


def patch_main_lua():
    main_lua = OUT / "external" / "script" / "main.lua"
    txt = main_lua.read_text(encoding="utf-8", errors="replace")
    if NX_COMPAT_MARKER not in txt:
        main_lua.write_text(NX_COMPAT_SHIM + txt, encoding="utf-8", newline="\n")
        print("[LUA] Injected Ikemen NX v1.0.0 compatibility shim into external/script/main.lua")
    else:
        print("[LUA] Shim already present in external/script/main.lua")


def generate_switch_config():
    src_cfg = SRC / "save" / "config.ini"
    dst_cfg = OUT / "save" / "config.ini"
    lines = src_cfg.read_text(encoding="utf-8", errors="replace").splitlines()
    out_lines = []
    sec = ""
    removed = 0
    overridden = []
    seen_overrides = set()

    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            sec = s[1:-1].strip()
            out_lines.append(line)
            continue
        if s and not s.startswith(";") and "=" in s:
            k_raw, v_raw = line.split("=", 1)
            k = k_raw.strip()
            full = f"{sec}.{k}"
            if full in FORK_ONLY_INI_KEYS:
                out_lines.append(f"; [Switch/NX removed PC-fork key] {line}")
                removed += 1
                continue
            if full in SWITCH_INI_OVERRIDES:
                new_val = SWITCH_INI_OVERRIDES[full]
                out_lines.append(f"{k_raw}= {new_val}")
                overridden.append(f"{full}={new_val}")
                seen_overrides.add(full)
                continue
        out_lines.append(line)

    dst_cfg.write_text("\n".join(out_lines) + "\n", encoding="utf-8", newline="\n")
    print(f"[CFG] Generated Switch save/config.ini: {removed} PC-fork keys commented, {len(overridden)} keys tuned")
    missing_ov = set(SWITCH_INI_OVERRIDES) - seen_overrides
    if missing_ov:
        print(f"[CFG] WARNING: overrides not found in source config.ini: {sorted(missing_ov)}")


def resolve_ikemen_file(base_dir: Path, rel_path: str, extra_dirs: list[str] = None) -> Path | None:
    rel_clean = rel_path.strip().strip('"').replace("\\", "/")
    if not rel_clean:
        return None
    candidates = [base_dir / rel_clean, OUT / rel_clean]
    for d in (extra_dirs or []):
        candidates.append(OUT / d / rel_clean)
    for c in candidates:
        if c.exists():
            return c
    return None


def audit_staged_integrity():
    print("\n=== PHASE 2 INTEGRITY AUDIT ON build_switch/switch/mkt_remake ===")

    # 1. Parse characters & stages from data/select.def and data/classico/select.def
    char_entries = []
    stage_entries = []
    for sel_rel in ["data/select.def", "data/classico/select.def"]:
        sel_p = OUT / sel_rel
        if not sel_p.exists():
            print(f"  [MISSING SELECT] {sel_rel}")
            continue
        sec = ""
        for line in sel_p.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.split(";")[0].strip()
            if not s:
                continue
            if s.startswith("[") and s.endswith("]"):
                sec = s[1:-1].strip().lower()
                continue
            if s.lower() in {"slot = {", "slot={", "}", "dummyslot", "randomselect"}:
                continue
            if sec == "characters":
                parts = [x.strip() for x in s.split(",")]
                if not parts[0]:
                    continue
                char_entries.append((sel_rel, parts[0]))
                if len(parts) >= 2 and "=" not in parts[1] and parts[1].lower() != "random":
                    stage_entries.append((sel_rel, parts[1]))
            elif sec == "extrastages":
                stage_entries.append((sel_rel, s.split(",")[0].strip()))

    missing_chars = []
    missing_char_assets = []
    checked_char_defs = set()
    for sel_rel, ch in char_entries:
        ch_clean = ch.replace("\\", "/")
        if ch_clean.lower().endswith(".def"):
            cdef = resolve_ikemen_file(OUT / "chars", ch_clean, ["chars"])
        else:
            cdef = OUT / "chars" / ch_clean / f"{Path(ch_clean).name}.def"
            if not cdef.exists():
                cdef = resolve_ikemen_file(OUT / "chars", ch_clean)
        if not cdef or not cdef.exists():
            missing_chars.append(f"{sel_rel}: {ch}")
            continue
        if cdef in checked_char_defs:
            continue
        checked_char_defs.add(cdef)
        # Check [Files] inside char .def
        fsec = ""
        for line in cdef.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.split(";")[0].strip()
            if not s:
                continue
            if s.startswith("[") and s.endswith("]"):
                fsec = s[1:-1].strip().lower()
                continue
            if fsec in {"files", "arcade"} and "=" in s:
                k, v = [x.strip() for x in s.split("=", 1)]
                kl = k.lower()
                if kl in {"cmd", "cns", "st", "st0", "st1", "st2", "st3", "st4", "st5", "st6",
                          "stcommon", "sprite", "anim", "sound", "intro.storyboard", "ending.storyboard"} and v:
                    if not resolve_ikemen_file(cdef.parent, v, ["data", "chars", "sound", "video"]):
                        missing_char_assets.append(f"{cdef.relative_to(OUT)} ({k} = {v})")

    missing_stages = []
    missing_stage_assets = []
    checked_stage_defs = set()
    for sel_rel, stg in stage_entries:
        sdef = resolve_ikemen_file(OUT, stg, ["stages"])
        if not sdef or not sdef.exists():
            missing_stages.append(f"{sel_rel}: {stg}")
            continue
        if sdef in checked_stage_defs:
            continue
        checked_stage_defs.add(sdef)
        fsec = ""
        for line in sdef.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.split(";")[0].strip()
            if not s:
                continue
            if s.startswith("[") and s.endswith("]"):
                fsec = s[1:-1].strip().lower()
                continue
            if "=" in s:
                k, v = [x.strip() for x in s.split("=", 1)]
                kl = k.lower()
                if kl in {"spr", "bgmusic"} and v:
                    if not resolve_ikemen_file(sdef.parent, v, ["stages", "sound", "data"]):
                        missing_stage_assets.append(f"{sdef.relative_to(OUT)} ({k} = {v})")
                elif kl == "path" and v.lower().endswith(".webm"):
                    if not resolve_ikemen_file(sdef.parent, v, ["video", "data", "stages"]):
                        missing_stage_assets.append(f"{sdef.relative_to(OUT)} (video path = {v})")

    print(f"Characters checked: {len(checked_char_defs)} unique .def | Missing chars: {len(missing_chars)} | Missing char assets: {len(missing_char_assets)}")
    for x in missing_chars[:15]:
        print(f"  [MISSING CHAR] {x}")
    for x in missing_char_assets[:15]:
        print(f"  [MISSING CHAR ASSET] {x}")

    print(f"Stages checked: {len(checked_stage_defs)} unique .def | Missing stages: {len(missing_stages)} | Missing stage assets: {len(missing_stage_assets)}")
    for x in missing_stages[:15]:
        print(f"  [MISSING STAGE] {x}")
    for x in missing_stage_assets[:15]:
        print(f"  [MISSING STAGE ASSET] {x}")

    # 2. Top heavy assets by extension (for Phase 3 planning)
    by_ext = {".snd": [], ".sff": [], ".webm": [], ".mp3": [], ".wav": []}
    for p in OUT.rglob("*"):
        if p.is_file():
            ext = p.suffix.lower()
            if ext in by_ext:
                by_ext[ext].append((p.stat().st_size, p.relative_to(OUT).as_posix()))

    print("\n=== PHASE 3 ASSET BUDGET SUMMARY (build_switch) ===")
    for ext, items in by_ext.items():
        items.sort(reverse=True)
        total_mb = sum(sz for sz, _ in items) / (1024 * 1024)
        top5 = ", ".join(f"{name} ({sz/(1024*1024):.1f}MB)" for sz, name in items[:5])
        print(f"  {ext:5s}: {len(items):3d} files, {total_mb:7.1f} MB total | Top: {top5}")


def patch_select_def():
    sel = OUT / "data" / "select.def"
    txt = sel.read_text(encoding="utf-8", errors="replace")
    new_txt = re.sub(r'(?m)^stages/MK3/The_Pit_III\s*$', 'stages/MK3/The_Pit_III.def', txt)
    if new_txt != txt:
        sel.write_text(new_txt, encoding="utf-8", newline="\n")
        print("[DEF] Fixed missing .def extension: stages/MK3/The_Pit_III -> stages/MK3/The_Pit_III.def")


if __name__ == "__main__":
    stage_files()
    install_ikemen_nro()
    patch_main_lua()
    patch_select_def()
    generate_switch_config()
    audit_staged_integrity()
