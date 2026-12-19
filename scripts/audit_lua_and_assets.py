#!/usr/bin/env python3
"""
Audit MKT_Remake_2026.12.16 against Ikemen GO v1.0.0 (ikemen-nx) compatibility:
1. Lua gameOption/modifyGameOption keys vs upstream v1.0.0 config.go
2. Lua global calls vs upstream v1.0.0 script.go (luaRegister) + local Lua defs
3. Asset path references in .def/.lua/.ini (missing files, backslashes, fork-only keys)
4. Size breakdown of cleanup candidates & heavy assets for Switch 1 GiB heap limit
"""
import os
import re
import sys
import urllib.request
from pathlib import Path
from collections import defaultdict

ROOT = Path(r"c:\Users\Usuario\Documents\Projetos\Port MK Remake")
GAME = ROOT / "MKT_Remake_2026.12.16"
CACHE = ROOT / "scripts" / ".cache"
CACHE.mkdir(parents=True, exist_ok=True)

SCRIPT_GO_URL = "https://raw.githubusercontent.com/ikemen-engine/Ikemen-GO/v1.0.0/src/script.go"
CONFIG_GO_URL = "https://raw.githubusercontent.com/ikemen-engine/Ikemen-GO/v1.0.0/src/config.go"


def fetch_cached(url: str, name: str) -> str:
    p = CACHE / name
    if not p.exists():
        with urllib.request.urlopen(url, timeout=30) as r:
            p.write_bytes(r.read())
    return p.read_text(encoding="utf-8", errors="replace")


def parse_v100_lua_funcs(script_go: str) -> set[str]:
    funcs = set(re.findall(r'luaRegister\s*\(\s*l\s*,\s*"([^"]+)"', script_go))
    # Also check SetGlobal / SetField on globals if any
    funcs.update(re.findall(r'l\.SetGlobal\s*\(\s*"([^"]+)"', script_go))
    return funcs


def parse_v100_config_keys(config_go: str) -> set[str]:
    """Extract Section.Key (case-insensitive normalized + exact) from Config structs."""
    keys = set()
    # Find top-level Config struct and nested structs
    # Map field name -> ini tag
    # Simple state machine over structs
    struct_re = re.compile(r'type\s+(\w+)\s+struct\s*\{(.*?)\n\}', re.S)
    structs = {}
    for m in struct_re.finditer(config_go):
        structs[m.group(1)] = m.group(2)

    # Also inline anonymous structs inside Config
    cfg_body = structs.get("Config", "")
    # Parse anonymous struct blocks inside Config:
    # e.g.  Video struct { ... } `ini:"Video"`
    anon_re = re.compile(r'(\w+)\s+struct\s*\{(.*?)\n\t\}\s*(?:`([^`]*)`)?', re.S)
    for m in anon_re.finditer(cfg_body):
        sec_field = m.group(1)
        body = m.group(2)
        tag = m.group(3) or ""
        tm = re.search(r'ini:"([^"]+)"', tag)
        sec_name = tm.group(1) if tm else sec_field
        for line in body.splitlines():
            km = re.search(r'ini:"([^"]+)"', line)
            fm = re.match(r'\s*([A-Z]\w*)\s+', line)
            if km:
                keys.add(f"{sec_name}.{km.group(1)}")
            elif fm:
                keys.add(f"{sec_name}.{fm.group(1)}")
            if fm:
                keys.add(f"{sec_field}.{fm.group(1)}")

    # Also named struct fields referenced inside Config
    for line in cfg_body.splitlines():
        m = re.match(r'\s*([A-Z]\w*)\s+(\w+)(?:\s+`([^`]*)`)?', line)
        if m and m.group(2) in structs:
            sec_field, stype, tag = m.group(1), m.group(2), m.group(3) or ""
            tm = re.search(r'ini:"([^"]+)"', tag)
            sec_name = tm.group(1) if tm else sec_field
            for sline in structs[stype].splitlines():
                km = re.search(r'ini:"([^"]+)"', sline)
                fm = re.match(r'\s*([A-Z]\w*)\s+', sline)
                if km:
                    keys.add(f"{sec_name}.{km.group(1)}")
                if fm:
                    keys.add(f"{sec_field}.{fm.group(1)}")
    return keys


def audit_lua(v100_funcs: set[str], v100_cfg_keys: set[str]):
    lua_files = sorted(
        p for p in (GAME / "external").rglob("*.lua")
        if ".antes_" not in p.name
    )
    print(f"=== 1. LUA AUDIT ({len(lua_files)} active .lua files) ===")

    v100_cfg_lower = {k.lower() for k in v100_cfg_keys}

    # Check gameOption / modifyGameOption / saveGameOptionKeys keys
    missing_opts = defaultdict(list)
    for lf in lua_files:
        text = lf.read_text(encoding="utf-8", errors="replace")
        rel = lf.relative_to(GAME)
        for i, line in enumerate(text.splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("--"):
                continue
            for m in re.finditer(r'(?:gameOption|modifyGameOption)\s*\(\s*[\'"]([^\'"]+)[\'"]', line):
                key = m.group(1)
                if key.lower() not in v100_cfg_lower:
                    missing_opts[key].append(f"{rel}:{i}")

    print("\n-- Non-v1.0.0 gameOption / modifyGameOption keys --")
    if not missing_opts:
        print("  (none)")
    for k, locs in sorted(missing_opts.items()):
        sample = ", ".join(locs[:5])
        more = f" (+{len(locs)-5} more)" if len(locs) > 5 else ""
        print(f"  [MISSING KEY] {k} -> {sample}{more}")

    # Collect all defined Lua global functions/tables across external/*.lua
    lua_defined = {
        # Lua 5.1 / gopher-lua stdlib
        "assert", "collectgarbage", "dofile", "error", "getfenv", "getmetatable",
        "ipairs", "load", "loadfile", "loadstring", "module", "next", "pairs",
        "pcall", "print", "rawequal", "rawget", "rawset", "require", "select",
        "setfenv", "setmetatable", "tonumber", "tostring", "type", "unpack",
        "xpcall", "_G", "_VERSION", "coroutine", "debug", "io", "math", "os",
        "package", "string", "table", "utf8", "bit32",
        # Ikemen Lua globals commonly set in engine/scripts
        "main", "start", "menu", "options", "motif", "pu", "mkmodos", "script",
        "commandBuf", "commandBufReset", "cmdInput", "input", "bgm",
        "hook", "const", "flags", "data", "config", "lifebar", "fight",
        "f_printTable", "textImgNew", "animNew", "sffNew", "sndNew", "bgNew",
    }
    for lf in lua_files:
        text = lf.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r'^\s*(?:local\s+)?function\s+([A-Za-z_]\w*)', text, re.M):
            lua_defined.add(m.group(1))
        for m in re.finditer(r'^\s*(?:local\s+)?([A-Za-z_]\w*)\s*=\s*(?:function|\{)', text, re.M):
            lua_defined.add(m.group(1))
        for m in re.finditer(r'\blocal\s+([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)', text):
            for name in m.group(1).split(","):
                lua_defined.add(name.strip())

    # Check bare global function calls foo(...) not preceded by . or :
    unknown_calls = defaultdict(list)
    call_re = re.compile(r'(?<![.\w:])([A-Za-z_]\w*)\s*\(')
    keywords = {"if", "elseif", "while", "for", "return", "function", "and", "or", "not", "until"}
    for lf in lua_files:
        text = lf.read_text(encoding="utf-8", errors="replace")
        rel = lf.relative_to(GAME)
        # Strip block comments roughly
        in_block = False
        for i, line in enumerate(text.splitlines(), 1):
            if "--[[" in line:
                in_block = True
            if in_block:
                if "]]" in line:
                    in_block = False
                continue
            code = line.split("--")[0]
            # Strip quoted strings so text inside quotes isn't matched
            code = re.sub(r"'[^']*'", "''", code)
            code = re.sub(r'"[^"]*"', '""', code)
            for m in call_re.finditer(code):
                fn = m.group(1)
                if fn in keywords or fn in lua_defined or fn in v100_funcs:
                    continue
                unknown_calls[fn].append(f"{rel}:{i}")

    print("\n-- Calls to functions NOT in v1.0.0 script.go or local Lua defs --")
    if not unknown_calls:
        print("  (none)")
    for fn, locs in sorted(unknown_calls.items()):
        sample = ", ".join(locs[:5])
        more = f" (+{len(locs)-5} more)" if len(locs) > 5 else ""
        print(f"  [UNKNOWN FN] {fn}() -> {sample}{more}")


def audit_config_ini(v100_cfg_keys: set[str]):
    print("\n=== 2. save/config.ini KEYS VS v1.0.0 ===")
    v100_lower = {k.lower() for k in v100_cfg_keys}
    ini = (GAME / "save" / "config.ini").read_text(encoding="utf-8", errors="replace")
    sec = ""
    unknown = []
    for i, line in enumerate(ini.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith(";"):
            continue
        if s.startswith("[") and s.endswith("]"):
            sec = s[1:-1].strip()
            continue
        if "=" in s:
            k = s.split("=", 1)[0].strip()
            full = f"{sec}.{k}"
            # Ignore [Keys_P*] / [Joy_P*] / [Common] numbered suffixes
            if sec.startswith(("Keys_", "Joy_", "Common", "Netplay", "Arcade")):
                continue
            if full.lower() not in v100_lower:
                unknown.append((i, full, s.split("=", 1)[1].strip()))
    for i, full, val in unknown:
        print(f"  L{i}: {full} = {val}")


def audit_def_paths():
    print("\n=== 3. KEY .DEF / STAGE / LUA PATH & FORK-DIRECTIVE AUDIT ===")
    # Check backslashes in data/ and external/
    bs_hits = []
    for folder in ["data", "external", "stages"]:
        for p in (GAME / folder).rglob("*"):
            if not p.is_file() or ".antes_" in p.name:
                continue
            if p.suffix.lower() not in {".def", ".lua", ".ini", ".zss"}:
                continue
            txt = p.read_text(encoding="utf-8", errors="replace")
            for i, line in enumerate(txt.splitlines(), 1):
                s = line.split(";")[0] if p.suffix.lower() != ".lua" else line.split("--")[0]
                if "\\" in s and not re.search(r'\\[ntr"\\0-9%]', s):
                    bs_hits.append(f"{p.relative_to(GAME)}:{i}: {s.strip()[:90]}")
    print(f"Backslash path candidates: {len(bs_hits)}")
    for h in bs_hits[:20]:
        print(f"  {h}")

    # Check fork-only directives in .def files
    fork_keys = re.compile(r'^\s*(lut|spritelight\w*|stagelight\w*|neural\w*)\s*=', re.I)
    fk_hits = []
    for p in GAME.rglob("*.def"):
        if ".antes_" in p.name:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(txt.splitlines(), 1):
            if fork_keys.match(line):
                fk_hits.append(f"{p.relative_to(GAME)}:{i}: {line.strip()}")
    print(f"\nFork-only .def directives: {len(fk_hits)}")
    for h in fk_hits[:30]:
        print(f"  {h}")

    # Check video/*.webm references
    webm_refs = []
    for p in GAME.rglob("*.def"):
        if ".antes_" in p.name:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(txt.splitlines(), 1):
            s = line.split(";")[0].strip()
            m = re.match(r'^path\s*=\s*(.+\.webm)\s*$', s, re.I)
            if m:
                vpath = m.group(1).strip().strip('"')
                # Ikemen resolves relative to def dir, game root, or video/
                candidates = [
                    p.parent / vpath,
                    GAME / vpath,
                    GAME / "video" / vpath,
                    GAME / "data" / vpath,
                ]
                exists = any(c.exists() for c in candidates)
                if not exists:
                    webm_refs.append(f"MISSING: {p.relative_to(GAME)}:{i} -> {vpath}")
    print(f"\nMissing .webm references in .def: {len(webm_refs)}")
    for r in webm_refs[:20]:
        print(f"  {r}")


def main():
    script_go = fetch_cached(SCRIPT_GO_URL, "v1.0.0_script.go")
    config_go = fetch_cached(CONFIG_GO_URL, "v1.0.0_config.go")
    v100_funcs = parse_v100_lua_funcs(script_go)
    v100_cfg_keys = parse_v100_config_keys(config_go)
    print(f"Loaded Ikemen GO v1.0.0 reference: {len(v100_funcs)} Lua funcs, {len(v100_cfg_keys)} config keys\n")
    audit_lua(v100_funcs, v100_cfg_keys)
    audit_config_ini(v100_cfg_keys)
    audit_def_paths()


if __name__ == "__main__":
    main()
