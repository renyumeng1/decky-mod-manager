"""Decky Mod Manager (Decky Mod 管理器)
Native SteamOS Decky Loader plugin with 100% dynamic installed-game discovery,
engine-aware target detection, safe hard-link deployment with vanilla backups,
and a built-in LAN drag-and-drop web uploader.
"""

from __future__ import annotations

import asyncio
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tarfile
import tempfile
import time
import urllib.parse
import uuid
import zipfile
from pathlib import Path
from typing import Any

try:
    import decky
except ImportError:
    class _FallbackDecky:
        DECKY_USER_HOME = str(Path.home())
        DECKY_PLUGIN_SETTINGS_DIR = str(Path.home() / "homebrew" / "settings" / "decky-mod-manager")
        DECKY_PLUGIN_DIR = str(Path(__file__).resolve().parent)

        class _Logger:
            def info(self, msg: str) -> None: print("[INFO]", msg)
            def warning(self, msg: str) -> None: print("[WARN]", msg)
            def error(self, msg: str) -> None: print("[ERROR]", msg)
        logger = _Logger()
    decky = _FallbackDecky()


def _resolve_user_home() -> Path:
    raw = getattr(decky, "DECKY_USER_HOME", "") or os.environ.get("DECKY_USER_HOME", "")
    if raw:
        p = Path(raw).expanduser()
        if p.is_dir():
            return p.resolve()
    return Path.home().resolve()


def _resolve_steam_root(user_home: Path) -> Path:
    candidates = [
        user_home / ".local" / "share" / "Steam",
        user_home / ".steam" / "steam",
        user_home / ".steam" / "root",
        user_home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    ]
    for c in candidates:
        if (c / "steamapps").is_dir():
            return c.resolve()
    return candidates[0]


USER_HOME = _resolve_user_home()
STEAM_ROOT = _resolve_steam_root(USER_HOME)
STAGING_ROOT = USER_HOME / "Mods" / "DeckyModManager"
GAMES_DATA_ROOT = STAGING_ROOT / "games"
INBOX_DIRS = [USER_HOME / "Downloads", USER_HOME / "Mods" / "Inbox"]
UPLOAD_TMP_ROOT = STAGING_ROOT / "tmp_uploads"
WEB_PORT = 18899

TOOL_APPIDS = {
    228980,   # Steamworks Common Redistributables
    993090,   # Lossless Scaling
    1070560,  # Steam Linux Runtime 1.0
    1391110,  # Steam Linux Runtime 2.0
    1628350,  # Steam Linux Runtime 3.0
    1493710,  # Proton Experimental
    2805730,  # Proton 9.0
    3658110,  # Proton 10.0
    4183110,  # Proton Hotfix
    4628710,  # Proton tool
    250820,   # SteamVR
}

TOOL_NAME_KEYWORDS = (
    "proton",
    "steam linux runtime",
    "steamworks",
    "steamvr",
    "lossless scaling",
    "wallpaper engine",
    "controller config",
    "redistributable",
)

NON_GAME_EXE_NAMES = (
    "flatpak",
    "chrome",
    "chromium",
    "firefox",
    "edge",
    "brave",
    "heroic",
    "lutris",
    "limo",
    "rustdesk",
    "moonlight",
    "chiaki",
    "discord",
    "spotify",
    "obs",
)

ARCHIVE_EXTS = (".zip", ".7z", ".rar", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz")
IMPORTABLE_EXTS = ARCHIVE_EXTS + (".pak", ".ucas", ".utoc", ".dll", ".asi", ".lua", ".ini")


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def _get_lan_ip() -> str:
    """Detect real LAN IPv4 address, ignoring VPN/Clash TUN (198.18.0.0/15) interfaces."""
    try:
        r = subprocess.run(
            ["ip", "-4", "-o", "addr", "show", "scope", "global"],
            capture_output=True, text=True, timeout=2
        )
        if r.returncode == 0:
            candidates: list[tuple[int, str]] = []
            for line in r.stdout.splitlines():
                parts = line.split()
                if len(parts) < 4:
                    continue
                iface = parts[1]
                ip = parts[3].split("/", 1)[0]
                if ip.startswith(("127.", "169.254.", "198.18.", "198.19.")):
                    continue
                low_if = iface.lower()
                if any(k in low_if for k in ("tun", "tap", "meta", "mihomo", "clash", "docker", "br-", "virbr", "wg", "tailscale")):
                    continue
                prio = 0 if low_if.startswith(("wl", "en", "eth")) else 1
                candidates.append((prio, ip))
            if candidates:
                candidates.sort()
                return candidates[0][1]
    except Exception:
        pass
    for probe in ("192.168.1.1", "10.0.0.1", "8.8.8.8"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect((probe, 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith(("127.", "198.18.", "198.19.")):
                return ip
        except Exception:
            pass
    return "127.0.0.1"


def _parse_library_folders() -> list[Path]:
    libs: list[Path] = []
    vdf = STEAM_ROOT / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        txt = vdf.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
            p = Path(m.group(1).replace("\\\\", "/"))
            if p.is_dir() and p not in libs:
                libs.append(p)
    if STEAM_ROOT.is_dir() and STEAM_ROOT not in libs:
        libs.insert(0, STEAM_ROOT)
    return libs


def _parse_binary_vdf(data: bytes) -> dict[str, Any]:
    """Pure-Python parser for Steam binary VDF (shortcuts.vdf)."""
    pos = 0
    n = len(data)

    def read_cstr() -> str:
        nonlocal pos
        end = data.find(b"\x00", pos)
        if end == -1:
            end = n
        s = data[pos:end].decode("utf-8", errors="replace")
        pos = end + 1
        return s

    def read_dict() -> dict[str, Any]:
        nonlocal pos
        out: dict[str, Any] = {}
        while pos < n:
            t = data[pos]
            pos += 1
            if t == 0x08:
                break
            key = read_cstr()
            if t == 0x00:
                out[key] = read_dict()
            elif t == 0x01:
                out[key] = read_cstr()
            elif t == 0x02:
                if pos + 4 > n:
                    break
                val = struct.unpack_from("<i", data, pos)[0]
                pos += 4
                out[key] = val
            else:
                break
        return out

    return read_dict()


def _detect_engine_and_targets(game_dir: Path) -> tuple[str, list[dict[str, str]]]:
    """Pure filesystem inspection — zero hardcoded game titles."""
    targets: list[dict[str, str]] = []
    try:
        entries = list(game_dir.iterdir())
    except Exception:
        entries = []

    # 1. Unreal Engine 4/5: <GameDir>/<Proj>/Content/Paks
    for sub in sorted(entries, key=lambda p: p.name.lower()):
        if not sub.is_dir():
            continue
        if sub.name.lower() in ("engine", ".crashdata", "screenshots", "redist", "_commonredist"):
            continue
        paks_dir = sub / "Content" / "Paks"
        if paks_dir.is_dir():
            mods_dir = paks_dir / "~mods"
            targets.append({
                "id": "paks",
                "label": f"~mods ({sub.name}/Content/Paks/~mods)",
                "path": str(mods_dir),
            })
            win64 = sub / "Binaries" / "Win64"
            if win64.is_dir():
                targets.append({
                    "id": "bin",
                    "label": f"Win64 插件 ({sub.name}/Binaries/Win64)",
                    "path": str(win64),
                })
            targets.append({
                "id": "root",
                "label": "游戏根目录",
                "path": str(game_dir),
            })
            return "UE4/UE5", targets

    # 2. Capcom RE Engine: re_chunk_*.pak
    if any(p.is_file() and p.name.lower().startswith("re_chunk_") and p.name.lower().endswith(".pak") for p in entries):
        targets.append({
            "id": "natives",
            "label": "natives (外观/模型 Mod)",
            "path": str(game_dir / "natives"),
        })
        targets.append({
            "id": "root",
            "label": "游戏根目录 (REFramework / 脚本)",
            "path": str(game_dir),
        })
        return "RE Engine", targets

    # 3. Unity: UnityPlayer.dll or *_Data/Managed
    is_unity = any(
        (p.is_file() and p.name.lower() == "unityplayer.dll") or
        (p.is_dir() and p.name.endswith("_Data") and (p / "Managed").is_dir())
        for p in entries
    )
    if is_unity:
        bep = game_dir / "BepInEx" / "plugins"
        if bep.is_dir():
            targets.append({"id": "bepinex", "label": "BepInEx/plugins", "path": str(bep)})
            targets.append({"id": "root", "label": "游戏根目录", "path": str(game_dir)})
        else:
            targets.append({"id": "root", "label": "游戏根目录", "path": str(game_dir)})
            targets.append({"id": "bepinex", "label": "BepInEx/plugins", "path": str(bep)})
        return "Unity", targets

    # 4. Bethesda / Creation Engine: Data/*.esm or *.bsa
    data_dir = game_dir / "Data"
    if data_dir.is_dir() and any(
        f.suffix.lower() in (".esm", ".bsa", ".ba2") for f in list(data_dir.iterdir())[:80]
    ):
        targets.append({"id": "data", "label": "Data 目录", "path": str(data_dir)})
        targets.append({"id": "root", "label": "游戏根目录", "path": str(game_dir)})
        return "Creation", targets

    # 5. Generic PC Game
    targets.append({"id": "root", "label": "游戏根目录", "path": str(game_dir)})
    return "通用 PC", targets


def _find_game_art(appid: str, source: str) -> dict[str, str]:
    """Locate local Steam/Grid icon and hero/header banner images on disk."""
    icon_path = ""
    hero_path = ""
    hex40 = re.compile(r"^[0-9a-f]{40}\.(jpg|jpeg|png|webp)$", re.I)

    if source == "steam" and appid.isdigit():
        lc_dir = STEAM_ROOT / "appcache" / "librarycache" / appid
        if lc_dir.is_dir():
            all_imgs: list[Path] = []
            for p in lc_dir.rglob("*"):
                if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                    all_imgs.append(p)
            # 1. Square icon (40-char hash at top level, or *icon*)
            for p in all_imgs:
                if p.parent == lc_dir and hex40.match(p.name):
                    icon_path = str(p)
                    break
            if not icon_path:
                for p in all_imgs:
                    if "icon" in p.name.lower():
                        icon_path = str(p)
                        break
            # 2. Wide header / hero (prefer schinese)
            hero_priority = (
                "library_header_schinese",
                "header_schinese",
                "library_header",
                "header",
                "library_hero",
                "library_capsule_schinese",
                "library_600x900_schinese",
                "library_600x900",
            )
            for key in hero_priority:
                for p in all_imgs:
                    stem = p.stem.lower()
                    if stem == key and "blur" not in stem:
                        hero_path = str(p)
                        break
                if hero_path:
                    break
            if not hero_path and all_imgs:
                non_blur = [p for p in all_imgs if "blur" not in p.stem.lower() and "logo" not in p.stem.lower()]
                if non_blur:
                    hero_path = str(non_blur[0])
            if not icon_path and hero_path:
                icon_path = hero_path

    # Also check Steam custom grid artwork (especially for Non-Steam games or SteamGridDB overrides)
    for grid_dir in sorted(STEAM_ROOT.glob("userdata/*/config/grid")):
        if not grid_dir.is_dir():
            continue
        if not icon_path:
            for ext in ("png", "jpg", "jpeg", "webp"):
                cand = grid_dir / f"{appid}_icon.{ext}"
                if cand.is_file():
                    icon_path = str(cand)
                    break
        if not hero_path:
            for suffix in ("_hero", "", "p"):
                for ext in ("png", "jpg", "jpeg", "webp"):
                    cand = grid_dir / f"{appid}{suffix}.{ext}"
                    if cand.is_file():
                        hero_path = str(cand)
                        break
                if hero_path:
                    break
        if not icon_path and hero_path:
            icon_path = hero_path

    return {"icon": icon_path, "hero": hero_path}


def discover_installed_games() -> list[dict[str, Any]]:
    """Dynamically discover all installed Steam + Non-Steam games."""
    games: list[dict[str, Any]] = []
    seen_dirs: set[str] = set()

    # 1. Steam games across all libraries
    for lib in _parse_library_folders():
        sa = lib / "steamapps"
        if not sa.is_dir():
            continue
        for acf in sorted(sa.glob("appmanifest_*.acf")):
            try:
                txt = acf.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            m_id = re.search(r'"appid"\s+"(\d+)"', txt)
            m_name = re.search(r'"name"\s+"([^"]+)"', txt)
            m_dir = re.search(r'"installdir"\s+"([^"]+)"', txt)
            if not (m_id and m_name and m_dir):
                continue
            appid = int(m_id.group(1))
            name = m_name.group(1).strip()
            if appid in TOOL_APPIDS:
                continue
            lname = name.lower()
            if any(k in lname for k in TOOL_NAME_KEYWORDS):
                continue
            gdir = (sa / "common" / m_dir.group(1)).resolve()
            if not gdir.is_dir():
                continue
            # Skip empty directories
            try:
                if not any(gdir.iterdir()):
                    continue
            except Exception:
                continue
            key = str(gdir)
            if key in seen_dirs:
                continue
            seen_dirs.add(key)
            engine, targets = _detect_engine_and_targets(gdir)
            art = _find_game_art(str(appid), "steam")
            games.append({
                "id": f"steam_{appid}",
                "appid": str(appid),
                "name": name,
                "source": "steam",
                "install_dir": key,
                "engine": engine,
                "targets": targets,
                "art_icon": art["icon"],
                "art_hero": art["hero"],
            })

    # 2. Non-Steam shortcuts from Steam userdata
    for sc_path in sorted(STEAM_ROOT.glob("userdata/*/config/shortcuts.vdf")):
        try:
            parsed = _parse_binary_vdf(sc_path.read_bytes())
        except Exception:
            continue
        shortcuts = parsed.get("shortcuts") or parsed.get("Shortcuts") or {}
        if not isinstance(shortcuts, dict):
            continue
        for _, entry in shortcuts.items():
            if not isinstance(entry, dict):
                continue
            norm = {k.lower(): v for k, v in entry.items()}
            appname = str(norm.get("appname") or "").strip()
            exe_raw = str(norm.get("exe") or "").strip().strip('"')
            start_raw = str(norm.get("startdir") or "").strip().strip('"')
            if not appname or not exe_raw:
                continue
            if exe_raw.startswith(("/usr/bin/", "/bin/", "/sbin/")):
                continue
            exe_base = Path(exe_raw).name.lower()
            if any(k in exe_base for k in NON_GAME_EXE_NAMES):
                continue
            gdir = Path(start_raw) if start_raw and Path(start_raw).is_dir() else Path(exe_raw).parent
            try:
                gdir = gdir.resolve()
            except Exception:
                continue
            if not gdir.is_dir() or str(gdir) in ("/", "/home", str(USER_HOME), "/usr/bin"):
                continue
            # Ignore one-off installers sitting inside ~/Downloads
            downloads_dir = str((USER_HOME / "Downloads").resolve())
            if str(gdir).startswith(downloads_dir):
                continue
            key = str(gdir)
            if key in seen_dirs:
                continue
            seen_dirs.add(key)
            raw_aid = norm.get("appid")
            if isinstance(raw_aid, int):
                aid_u32 = str(raw_aid & 0xFFFFFFFF)
            else:
                aid_u32 = hashlib.md5(key.encode()).hexdigest()[:10]
            engine, targets = _detect_engine_and_targets(gdir)
            art = _find_game_art(aid_u32, "nonsteam")
            games.append({
                "id": f"nonsteam_{aid_u32}",
                "appid": aid_u32,
                "name": appname,
                "source": "nonsteam",
                "install_dir": key,
                "engine": engine,
                "targets": targets,
                "art_icon": art["icon"],
                "art_hero": art["hero"],
            })

    games.sort(key=lambda g: (0 if g["source"] == "steam" else 1, g["name"].lower()))
    return games


def _safe_rel_path(base: Path, p: Path) -> str:
    rel = p.resolve().relative_to(base.resolve())
    parts = rel.parts
    if any(part in ("..", "") for part in parts):
        raise ValueError(f"Unsafe path: {rel}")
    return rel.as_posix()


def _extract_archive(archive_path: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    lname = archive_path.name.lower()

    if lname.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                target = (out_dir / member.filename).resolve()
                if not str(target).startswith(str(out_dir.resolve()) + os.sep):
                    raise ValueError(f"压缩包包含非法路径: {member.filename}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        return

    if lname.endswith((".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz")):
        with tarfile.open(archive_path, "r:*") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                target = (out_dir / member.name).resolve()
                if not str(target).startswith(str(out_dir.resolve()) + os.sep):
                    raise ValueError(f"压缩包包含非法路径: {member.name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src:
                    with open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        return

    if lname.endswith(".rar") and shutil.which("unrar"):
        r = subprocess.run(
            ["unrar", "x", "-o+", "-idq", str(archive_path), str(out_dir) + os.sep],
            capture_output=True, text=True, timeout=300
        )
        if r.returncode == 0:
            return

    seven_z = shutil.which("7z") or shutil.which("7za")
    if seven_z and lname.endswith((".7z", ".rar", ".zip")):
        r = subprocess.run(
            [seven_z, "x", "-y", f"-o{out_dir}", str(archive_path)],
            capture_output=True, text=True, timeout=300
        )
        if r.returncode != 0:
            raise RuntimeError(f"解压失败 ({archive_path.name}): {(r.stderr or r.stdout).strip()[:200]}")
        return

    # Not an archive: copy single raw file directly (e.g. .pak / .ucas / .utoc / .lua / .dll)
    shutil.copy2(archive_path, out_dir / archive_path.name)


def _normalize_extracted_payload(
    extracted_dir: Path,
    game: dict[str, Any],
    requested_target: str,
) -> tuple[Path, str]:
    """Smartly normalize folder nesting and auto-select target_id."""
    # Remove macOS / Windows junk files
    for junk_dir in list(extracted_dir.rglob("__MACOSX")):
        if junk_dir.is_dir():
            shutil.rmtree(junk_dir, ignore_errors=True)
    for junk in list(extracted_dir.rglob(".DS_Store")) + list(extracted_dir.rglob("Thumbs.db")):
        if junk.is_file():
            junk.unlink(missing_ok=True)

    target_ids = [t["id"] for t in game["targets"]]
    default_target = target_ids[0] if target_ids else "root"
    engine = game["engine"]
    game_dir = Path(game["install_dir"])

    all_files = [p for p in extracted_dir.rglob("*") if p.is_file()]
    if not all_files:
        raise ValueError("压缩包内没有任何可部署的文件")

    chosen_target = requested_target if requested_target in target_ids else default_target

    if engine == "UE4/UE5":
        # Identify the UE project subfolder name (e.g. "SB") from the paks target path
        ue_proj = ""
        for t in game["targets"]:
            if t["id"] == "paks":
                parts = Path(t["path"]).parts
                for i, part in enumerate(parts):
                    if part.lower() == "content" and i > 0:
                        ue_proj = parts[i - 1].lower()
                        break

        lower_names = {p.name.lower() for p in all_files}
        dll_markers = (
            "dwmapi.dll", "version.dll", "ue4ss.dll", "ue4ss-settings.ini",
            "xinput1_3.dll", "dinput8.dll", "dsound.dll", "winmm.dll",
        )

        if requested_target in ("auto", ""):
            # Case 1: Full game-root package (e.g. DNA:UE / CNS with SB/Binaries or SB/DNA or Engine/)
            root_candidate = None
            for d in [extracted_dir] + [p for p in extracted_dir.rglob("*") if p.is_dir()]:
                if ue_proj and d.name.lower() == ue_proj:
                    if (d / "Binaries").is_dir() or (d / "DNA").is_dir():
                        root_candidate = d.parent
                        break
            if root_candidate is not None and "root" in target_ids:
                return root_candidate, "root"

            # Case 2: Standalone Binaries/Win64 DLL or UE4SS plugin
            has_ue4ss_dir = any(p.is_dir() and p.name.lower() == "ue4ss" for p in extracted_dir.rglob("*"))
            if "bin" in target_ids and (has_ue4ss_dir or any(k in lower_names for k in dll_markers)):
                cur = extracted_dir
                win64_dirs = [d for d in extracted_dir.rglob("*") if d.is_dir() and d.name.lower() == "win64"]
                if win64_dirs:
                    return win64_dirs[0], "bin"
                while True:
                    items = [x for x in cur.iterdir() if x.name != "__MACOSX"]
                    if len(items) == 1 and items[0].is_dir() and items[0].name.lower() not in ("ue4ss", "mods"):
                        cur = items[0]
                    else:
                        break
                return cur, "bin"

        if chosen_target == "paks":
            # Look for a ~mods directory anywhere inside archive
            tilde_dirs = [d for d in extracted_dir.rglob("*") if d.is_dir() and d.name.lower() == "~mods"]
            if tilde_dirs:
                return tilde_dirs[0], "paks"
            # Look for Content/Paks
            paks_dirs = [d for d in extracted_dir.rglob("*") if d.is_dir() and d.name.lower() == "paks" and d.parent.name.lower() == "content"]
            if paks_dirs:
                return paks_dirs[0], "paks"
            # For CNS outfit/animation mods (.dekcns.json/.dekani.json), keep 1 subfolder to prevent filename collisions
            is_cns_pack = any(p.name.lower().endswith((".dekcns.json", ".dekani.json")) for p in all_files)
            cur = extracted_dir
            while True:
                items = [x for x in cur.iterdir() if x.name != "__MACOSX"]
                if len(items) == 1 and items[0].is_dir():
                    if is_cns_pack:
                        sub_files = [x for x in items[0].iterdir() if x.is_file()]
                        if sub_files:
                            break
                    cur = items[0]
                else:
                    break
            return cur, "paks"

    elif engine == "RE Engine":
        # Check for natives/ or reframework/ or DLLs
        top = extracted_dir
        while True:
            items = list(top.iterdir())
            if len(items) == 1 and items[0].is_dir() and items[0].name.lower() not in ("natives", "reframework"):
                top = items[0]
            else:
                break
        child_names = {x.name.lower() for x in top.iterdir()}
        if requested_target in ("auto", ""):
            if "natives" in child_names or "reframework" in child_names or any(n.endswith(".dll") for n in child_names):
                return top, "root"
            return top, "natives"
        if chosen_target == "natives" and (top / "natives").is_dir():
            return top / "natives", "natives"
        return top, chosen_target

    elif engine == "Unity":
        top = extracted_dir
        while True:
            items = list(top.iterdir())
            if len(items) == 1 and items[0].is_dir() and items[0].name.lower() not in ("bepinex", "plugins"):
                top = items[0]
            else:
                break
        child_names = {x.name.lower() for x in top.iterdir()}
        if requested_target in ("auto", "") and "bepinex" in child_names:
            return top, "root"
        if chosen_target == "bepinex" and (top / "BepInEx" / "plugins").is_dir():
            return top / "BepInEx" / "plugins", "bepinex"
        return top, chosen_target

    # Generic / fallback: unwrap meaningless single top-level wrapper folder
    existing_game_subdirs = {p.name.lower() for p in game_dir.iterdir() if p.is_dir()} if game_dir.is_dir() else set()
    cur = extracted_dir
    while True:
        items = list(cur.iterdir())
        if len(items) == 1 and items[0].is_dir():
            dname = items[0].name.lower()
            if dname not in existing_game_subdirs and dname not in ("data", "bin", "bgm", "movies", "mods", "plugins", "natives", "reframework"):
                cur = items[0]
                continue
        break
    return cur, chosen_target


def _backup_key(abs_dest: str) -> str:
    return hashlib.sha256(abs_dest.encode("utf-8")).hexdigest()


def _prune_empty_dirs(start_dir: Path, stop_at: Path) -> None:
    cur = start_dir
    stop_res = stop_at.resolve()
    while cur.resolve() != stop_res and str(cur.resolve()).startswith(str(stop_res) + os.sep):
        try:
            cur.rmdir()
            cur = cur.parent
        except OSError:
            break


class ModManagerCore:
    def __init__(self, settings_dir: Path) -> None:
        self.settings_dir = settings_dir
        self.settings_path = settings_dir / "settings.json"
        self.lock = asyncio.Lock()
        self.games_cache: list[dict[str, Any]] = []
        self.settings = _read_json(self.settings_path, {"web_enabled": True, "web_port": WEB_PORT})
        self.meta_path = settings_dir / "game_meta.json"
        self.game_meta: dict[str, dict[str, Any]] = _read_json(self.meta_path, {})
        GAMES_DATA_ROOT.mkdir(parents=True, exist_ok=True)
        UPLOAD_TMP_ROOT.mkdir(parents=True, exist_ok=True)
        (USER_HOME / "Mods" / "Inbox").mkdir(parents=True, exist_ok=True)
        self.refresh_games()

    def save_settings(self) -> None:
        _atomic_write_json(self.settings_path, self.settings)

    def sync_display_meta(self, meta_map: dict[str, Any]) -> None:
        changed = False
        for appid, info in (meta_map or {}).items():
            if not isinstance(info, dict):
                continue
            aid = str(appid)
            cur = self.game_meta.get(aid, {})
            new_name = str(info.get("display_name") or "").strip()
            new_last = float(info.get("last_played") or 0)
            updated = {
                "display_name": new_name or cur.get("display_name", ""),
                "last_played": new_last if new_last > 0 else cur.get("last_played", 0),
            }
            if updated != cur:
                self.game_meta[aid] = updated
                changed = True
        if changed:
            _atomic_write_json(self.meta_path, self.game_meta)

    def refresh_games(self) -> list[dict[str, Any]]:
        self.games_cache = discover_installed_games()
        return self.games_cache

    def _find_game(self, game_id: str) -> dict[str, Any]:
        for g in self.games_cache:
            if g["id"] == game_id:
                return g
        self.refresh_games()
        for g in self.games_cache:
            if g["id"] == game_id:
                return g
        raise ValueError(f"未找到游戏: {game_id}")

    def _game_stage(self, game_id: str) -> Path:
        p = GAMES_DATA_ROOT / game_id
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _load_manifest(self, game_id: str) -> dict[str, Any]:
        return _read_json(self._game_stage(game_id) / "manifest.json", {"mods": []})

    def _save_manifest(self, game_id: str, manifest: dict[str, Any]) -> None:
        _atomic_write_json(self._game_stage(game_id) / "manifest.json", manifest)

    def _load_deployed(self, game_id: str) -> dict[str, Any]:
        return _read_json(self._game_stage(game_id) / "deployed.json", {"files": {}, "backups": {}})

    def _save_deployed(self, game_id: str, deployed: dict[str, Any]) -> None:
        _atomic_write_json(self._game_stage(game_id) / "deployed.json", deployed)

    def _target_path(self, game: dict[str, Any], target_id: str) -> Path:
        for t in game["targets"]:
            if t["id"] == target_id:
                return Path(t["path"])
        return Path(game["targets"][0]["path"])

    def _compute_conflicts(self, game: dict[str, Any], mods: list[dict[str, Any]]) -> dict[str, list[str]]:
        """Map mod_id -> list of other enabled mod names sharing destination files."""
        file_owners: dict[str, list[dict[str, Any]]] = {}
        for m in mods:
            if not m.get("enabled"):
                continue
            tpath = self._target_path(game, m.get("target_id", "root"))
            for rel in m.get("files", []):
                dest = str((tpath / rel).resolve()).lower()
                file_owners.setdefault(dest, []).append(m)
        conflicts: dict[str, set[str]] = {}
        for owners in file_owners.values():
            if len(owners) > 1:
                for m in owners:
                    s = conflicts.setdefault(m["id"], set())
                    for o in owners:
                        if o["id"] != m["id"]:
                            s.add(o["name"])
        return {k: sorted(v) for k, v in conflicts.items()}

    def _reconcile_deploy(self, game: dict[str, Any]) -> dict[str, int]:
        game_id = game["id"]
        stage = self._game_stage(game_id)
        backups_dir = stage / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)

        manifest = self._load_manifest(game_id)
        deployed = self._load_deployed(game_id)
        prev_files: dict[str, str] = deployed.get("files", {})
        backup_index: dict[str, str] = deployed.get("backups", {})

        # Build desired map: abs_dest_str -> (src_path, mod_id, target_root)
        desired: dict[str, tuple[Path, str, Path]] = {}
        for m in manifest.get("mods", []):
            if not m.get("enabled"):
                continue
            troot = self._target_path(game, m.get("target_id", "root"))
            mod_dir = stage / "mods" / m["id"]
            if not mod_dir.is_dir():
                continue
            for rel in m.get("files", []):
                src = mod_dir / rel
                if not src.is_file():
                    continue
                dest = troot / rel
                desired[str(dest)] = (src, m["id"], troot)

        removed = 0
        linked = 0

        # 1. Remove files no longer desired (and restore vanilla backups if any)
        for dest_str in list(prev_files.keys()):
            if dest_str in desired:
                continue
            dest_p = Path(dest_str)
            if dest_p.exists() or dest_p.is_symlink():
                try:
                    dest_p.unlink()
                    removed += 1
                except OSError:
                    pass
            bkey = backup_index.pop(dest_str, None)
            if bkey:
                bfile = backups_dir / bkey
                if bfile.exists():
                    dest_p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(bfile), str(dest_p))
            # Prune empty parent folders up to the matching target root
            for t in game["targets"]:
                troot = Path(t["path"])
                if troot.exists() and str(dest_p).startswith(str(troot) + os.sep):
                    _prune_empty_dirs(dest_p.parent, troot)
                    break

        # 2. Deploy desired files (hard-link first, copy fallback)
        new_files: dict[str, str] = {}
        for dest_str, (src_p, mod_id, troot) in desired.items():
            dest_p = Path(dest_str)
            dest_p.parent.mkdir(parents=True, exist_ok=True)

            # Backup vanilla file if it exists and wasn't deployed by us
            if (dest_p.exists() or dest_p.is_symlink()) and dest_str not in prev_files:
                if dest_str not in backup_index:
                    bkey = _backup_key(dest_str)
                    bfile = backups_dir / bkey
                    if not bfile.exists():
                        shutil.move(str(dest_p), str(bfile))
                    else:
                        dest_p.unlink(missing_ok=True)
                    backup_index[dest_str] = bkey
                else:
                    dest_p.unlink(missing_ok=True)
            elif dest_p.exists() or dest_p.is_symlink():
                # Already deployed by us; skip if already same inode
                try:
                    if os.path.samefile(src_p, dest_p):
                        new_files[dest_str] = mod_id
                        continue
                except OSError:
                    pass
                dest_p.unlink(missing_ok=True)

            try:
                os.link(src_p, dest_p)
            except OSError:
                shutil.copy2(src_p, dest_p)
            new_files[dest_str] = mod_id
            linked += 1

        self._save_deployed(game_id, {"files": new_files, "backups": backup_index})
        return {"linked": linked, "removed": removed, "total_deployed": len(new_files)}

    def get_full_state(self, rescan: bool = False) -> dict[str, Any]:
        if rescan or not self.games_cache:
            self.refresh_games()
        out_games = []
        for g in self.games_cache:
            manifest = self._load_manifest(g["id"])
            mods = manifest.get("mods", [])
            conflicts = self._compute_conflicts(g, mods)
            mods_out = []
            enabled_count = 0
            for m in mods:
                if m.get("enabled"):
                    enabled_count += 1
                mods_out.append({
                    "id": m["id"],
                    "name": m["name"],
                    "enabled": bool(m.get("enabled")),
                    "target_id": m.get("target_id", g["targets"][0]["id"]),
                    "file_count": int(m.get("file_count", len(m.get("files", [])))),
                    "size_bytes": int(m.get("size_bytes", 0)),
                    "source_name": m.get("source_name", ""),
                    "imported_at": m.get("imported_at", 0),
                    "conflicts": conflicts.get(m["id"], []),
                })
            meta = self.game_meta.get(str(g["appid"]), {})
            display_name = meta.get("display_name") or g["name"]
            last_played = float(meta.get("last_played") or 0)
            out_games.append({
                "id": g["id"],
                "appid": g["appid"],
                "name": display_name,
                "raw_name": g["name"],
                "source": g["source"],
                "install_dir": g["install_dir"],
                "engine": g["engine"],
                "targets": g["targets"],
                "has_icon": bool(g.get("art_icon")),
                "has_hero": bool(g.get("art_hero")),
                "last_played": last_played,
                "mods": mods_out,
                "mod_count": len(mods_out),
                "enabled_count": enabled_count,
            })

        out_games.sort(key=lambda x: (-x["last_played"], 0 if x["source"] == "steam" else 1, x["name"].lower()))

        port = int(self.settings.get("web_port", WEB_PORT))
        lan_ip = _get_lan_ip()
        return {
            "ok": True,
            "games": out_games,
            "web_enabled": bool(self.settings.get("web_enabled", True)),
            "web_port": port,
            "web_url": f"http://{lan_ip}:{port}",
            "local_url": f"http://127.0.0.1:{port}",
        }

    def get_art_file(self, game_id: str, kind: str) -> Path | None:
        try:
            g = self._find_game(game_id)
        except Exception:
            return None
        key = "art_icon" if kind == "icon" else "art_hero"
        p = g.get(key) or g.get("art_icon") or g.get("art_hero") or ""
        if p and Path(p).is_file():
            return Path(p)
        return None

    def scan_local_files(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for d in INBOX_DIRS:
            if not d.is_dir():
                continue
            for p in sorted(d.iterdir(), key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True):
                if not p.is_file():
                    continue
                lname = p.name.lower()
                if any(lname.endswith(ext) for ext in IMPORTABLE_EXTS):
                    st = p.stat()
                    found.append({
                        "name": p.name,
                        "path": str(p),
                        "dir": d.name,
                        "size_bytes": st.st_size,
                        "mtime": int(st.st_mtime),
                    })
        return found[:40]

    def import_from_paths(
        self,
        game_id: str,
        file_paths: list[Path],
        custom_name: str = "",
        requested_target: str = "auto",
        auto_enable: bool = True,
    ) -> dict[str, Any]:
        game = self._find_game(game_id)
        if not file_paths:
            raise ValueError("没有收到任何文件")

        mod_id = f"mod_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        tmp_dir = Path(tempfile.mkdtemp(prefix="dmm_ext_", dir=str(UPLOAD_TMP_ROOT)))
        try:
            for fp in file_paths:
                _extract_archive(fp, tmp_dir)

            payload_root, chosen_target = _normalize_extracted_payload(tmp_dir, game, requested_target)

            stage = self._game_stage(game_id)
            mod_dir = stage / "mods" / mod_id
            mod_dir.mkdir(parents=True, exist_ok=True)

            rel_files: list[str] = []
            total_size = 0
            for f in sorted(payload_root.rglob("*")):
                if not f.is_file():
                    continue
                rel = _safe_rel_path(payload_root, f)
                dst = mod_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), str(dst))
                rel_files.append(rel)
                total_size += dst.stat().st_size

            if not rel_files:
                shutil.rmtree(mod_dir, ignore_errors=True)
                raise ValueError("解压后未发现有效 Mod 文件")

            first_name = file_paths[0].name
            base_name = custom_name.strip()
            if not base_name:
                base_name = first_name
                for ext in ARCHIVE_EXTS + (".pak", ".ucas", ".utoc"):
                    if base_name.lower().endswith(ext):
                        base_name = base_name[: -len(ext)]
                        break
                base_name = base_name.strip(" _-") or first_name

            manifest = self._load_manifest(game_id)
            manifest.setdefault("mods", []).append({
                "id": mod_id,
                "name": base_name,
                "enabled": bool(auto_enable),
                "target_id": chosen_target,
                "files": rel_files,
                "file_count": len(rel_files),
                "size_bytes": total_size,
                "source_name": first_name,
                "imported_at": int(time.time()),
            })
            self._save_manifest(game_id, manifest)
            stats = self._reconcile_deploy(game)
            return {"ok": True, "mod_id": mod_id, "name": base_name, "target_id": chosen_target, "stats": stats}
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def toggle_mod(self, game_id: str, mod_id: str, enabled: bool) -> dict[str, Any]:
        game = self._find_game(game_id)
        manifest = self._load_manifest(game_id)
        found = False
        for m in manifest.get("mods", []):
            if m["id"] == mod_id:
                m["enabled"] = bool(enabled)
                found = True
                break
        if not found:
            raise ValueError("未找到该 Mod")
        self._save_manifest(game_id, manifest)
        stats = self._reconcile_deploy(game)
        return {"ok": True, "stats": stats}

    def change_mod_target(self, game_id: str, mod_id: str, target_id: str) -> dict[str, Any]:
        game = self._find_game(game_id)
        if target_id not in [t["id"] for t in game["targets"]]:
            raise ValueError("无效的部署目标")
        manifest = self._load_manifest(game_id)
        found = False
        for m in manifest.get("mods", []):
            if m["id"] == mod_id:
                m["target_id"] = target_id
                found = True
                break
        if not found:
            raise ValueError("未找到该 Mod")
        self._save_manifest(game_id, manifest)
        stats = self._reconcile_deploy(game)
        return {"ok": True, "stats": stats}

    def delete_mod(self, game_id: str, mod_id: str) -> dict[str, Any]:
        game = self._find_game(game_id)
        manifest = self._load_manifest(game_id)
        before = len(manifest.get("mods", []))
        manifest["mods"] = [m for m in manifest.get("mods", []) if m["id"] != mod_id]
        if len(manifest["mods"]) == before:
            raise ValueError("未找到该 Mod")
        self._save_manifest(game_id, manifest)
        stats = self._reconcile_deploy(game)
        mod_dir = self._game_stage(game_id) / "mods" / mod_id
        shutil.rmtree(mod_dir, ignore_errors=True)
        return {"ok": True, "stats": stats}

    def disable_all(self, game_id: str) -> dict[str, Any]:
        game = self._find_game(game_id)
        manifest = self._load_manifest(game_id)
        for m in manifest.get("mods", []):
            m["enabled"] = False
        self._save_manifest(game_id, manifest)
        stats = self._reconcile_deploy(game)
        return {"ok": True, "stats": stats}


class LanUploadServer:
    """Lightweight stdlib asyncio HTTP server with streaming file upload."""

    def __init__(self, core: ModManagerCore, html_path: Path) -> None:
        self.core = core
        self.html_path = html_path
        self.server: asyncio.AbstractServer | None = None
        self.batches: dict[str, list[Path]] = {}

    async def start(self, port: int = WEB_PORT, lan: bool = True) -> None:
        await self.stop()
        host = "0.0.0.0" if lan else "127.0.0.1"
        self.server = await asyncio.start_server(self._handle_client, host, port)
        decky.logger.info(f"[DeckyModManager] HTTP server listening on {host}:{port}")

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            try:
                await self.server.wait_closed()
            except Exception:
                pass
            self.server = None
            decky.logger.info("[DeckyModManager] LAN uploader stopped")

    async def _send_resp(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        content_type: str,
        body: bytes,
    ) -> None:
        reason = {200: "OK", 400: "Bad Request", 404: "Not Found", 500: "Internal Server Error"}.get(status, "OK")
        hdr = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n"
            f"Cache-Control: no-store\r\n\r\n"
        ).encode("utf-8")
        writer.write(hdr + body)
        await writer.drain()

    async def _send_json(self, writer: asyncio.StreamWriter, status: int, obj: Any) -> None:
        await self._send_resp(
            writer,
            status,
            "application/json; charset=utf-8",
            json.dumps(obj, ensure_ascii=False).encode("utf-8"),
        )

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req_line = await asyncio.wait_for(reader.readline(), timeout=15)
            if not req_line:
                return
            parts = req_line.decode("utf-8", errors="replace").strip().split(" ")
            if len(parts) < 2:
                return
            method, raw_target = parts[0].upper(), parts[1]
            parsed_url = urllib.parse.urlsplit(raw_target)
            path = parsed_url.path
            query = urllib.parse.parse_qs(parsed_url.query)

            headers: dict[str, str] = {}
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout=15)
                if not line or line in (b"\r\n", b"\n"):
                    break
                dec = line.decode("utf-8", errors="replace")
                if ":" in dec:
                    k, v = dec.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            content_len = int(headers.get("content-length", "0") or "0")

            if method == "GET" and path in ("/", "/index.html"):
                html = self.html_path.read_bytes() if self.html_path.exists() else b"<h1>Missing web_ui.html</h1>"
                await self._send_resp(writer, 200, "text/html; charset=utf-8", html)
                return

            if method == "GET" and path.startswith("/api/art/"):
                segs = [s for s in path.split("/") if s]
                # /api/art/<game_id>/<kind>
                if len(segs) >= 4:
                    gid = urllib.parse.unquote(segs[2])
                    kind = segs[3]
                    art_p = self.core.get_art_file(gid, kind)
                    if art_p:
                        ext = art_p.suffix.lower()
                        ctype = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
                        body = art_p.read_bytes()
                        hdr = (
                            f"HTTP/1.1 200 OK\r\nContent-Type: {ctype}\r\n"
                            f"Content-Length: {len(body)}\r\nConnection: close\r\n"
                            f"Cache-Control: public, max-age=3600\r\n"
                            f"Access-Control-Allow-Origin: *\r\n\r\n"
                        ).encode("utf-8")
                        writer.write(hdr + body)
                        await writer.drain()
                        return
                await self._send_resp(writer, 404, "text/plain", b"Not Found")
                return

            if method == "GET" and path == "/api/state":
                rescan = query.get("rescan", ["0"])[0] == "1"
                async with self.core.lock:
                    data = self.core.get_full_state(rescan=rescan)
                await self._send_json(writer, 200, data)
                return

            if method == "POST" and path == "/api/upload":
                game_id = headers.get("x-game-id", "").strip()
                fname = urllib.parse.unquote(headers.get("x-file-name", "mod.zip")).strip()
                fname = Path(fname).name or "mod.zip"
                target_id = headers.get("x-target-id", "auto").strip() or "auto"
                auto_enable = headers.get("x-auto-enable", "1") == "1"
                custom_name = urllib.parse.unquote(headers.get("x-mod-name", "")).strip()
                batch_id = headers.get("x-batch-id", "").strip()
                batch_done = headers.get("x-batch-done", "1") == "1"

                if not game_id or content_len <= 0:
                    await self._send_json(writer, 400, {"ok": False, "error": "缺少 game_id 或空文件"})
                    return

                up_dir = UPLOAD_TMP_ROOT / (f"batch_{batch_id}" if batch_id else f"single_{uuid.uuid4().hex[:8]}")
                up_dir.mkdir(parents=True, exist_ok=True)
                dest_file = up_dir / fname

                remaining = content_len
                with open(dest_file, "wb") as fh:
                    while remaining > 0:
                        chunk = await asyncio.wait_for(reader.read(min(65536, remaining)), timeout=60)
                        if not chunk:
                            break
                        fh.write(chunk)
                        remaining -= len(chunk)

                if remaining > 0:
                    shutil.rmtree(up_dir, ignore_errors=True)
                    await self._send_json(writer, 400, {"ok": False, "error": "上传中断，文件不完整"})
                    return

                if batch_id:
                    self.batches.setdefault(batch_id, []).append(dest_file)
                    if not batch_done:
                        await self._send_json(writer, 200, {"ok": True, "queued": True})
                        return
                    files_to_import = self.batches.pop(batch_id, [dest_file])
                else:
                    files_to_import = [dest_file]

                try:
                    async with self.core.lock:
                        res = await asyncio.to_thread(
                            self.core.import_from_paths,
                            game_id,
                            files_to_import,
                            custom_name,
                            target_id,
                            auto_enable,
                        )
                    await self._send_json(writer, 200, res)
                finally:
                    shutil.rmtree(up_dir, ignore_errors=True)
                return

            if method == "POST" and path in ("/api/toggle", "/api/delete", "/api/disable_all"):
                body = await asyncio.wait_for(reader.readexactly(content_len), timeout=15) if content_len > 0 else b"{}"
                payload = json.loads(body.decode("utf-8", errors="replace"))
                async with self.core.lock:
                    if path == "/api/toggle":
                        res = await asyncio.to_thread(
                            self.core.toggle_mod, payload["game_id"], payload["mod_id"], bool(payload["enabled"])
                        )
                    elif path == "/api/delete":
                        res = await asyncio.to_thread(
                            self.core.delete_mod, payload["game_id"], payload["mod_id"]
                        )
                    else:
                        res = await asyncio.to_thread(self.core.disable_all, payload["game_id"])
                await self._send_json(writer, 200, res)
                return

            await self._send_json(writer, 404, {"ok": False, "error": "Not Found"})
        except Exception as exc:
            decky.logger.error(f"[DeckyModManager] HTTP error: {exc}")
            try:
                await self._send_json(writer, 500, {"ok": False, "error": str(exc)})
            except Exception:
                pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass


class Plugin:
    core: ModManagerCore | None = None
    web: LanUploadServer | None = None

    async def _main(self) -> None:
        settings_dir = Path(decky.DECKY_PLUGIN_SETTINGS_DIR)
        settings_dir.mkdir(parents=True, exist_ok=True)
        self.core = ModManagerCore(settings_dir)
        html_path = Path(__file__).resolve().parent / "web_ui.html"
        self.web = LanUploadServer(self.core, html_path)
        try:
            await self.web.start(
                int(self.core.settings.get("web_port", WEB_PORT)),
                lan=bool(self.core.settings.get("web_enabled", True)),
            )
        except Exception as exc:
            decky.logger.error(f"[DeckyModManager] Failed to start HTTP server: {exc}")
        decky.logger.info(f"[DeckyModManager] Initialized, discovered {len(self.core.games_cache)} games.")

    async def _unload(self) -> None:
        if self.web:
            await self.web.stop()

    async def get_state(self, rescan: bool = False) -> dict[str, Any]:
        assert self.core is not None
        async with self.core.lock:
            return self.core.get_full_state(rescan=bool(rescan))

    async def toggle_mod(self, game_id: str, mod_id: str, enabled: bool) -> dict[str, Any]:
        assert self.core is not None
        async with self.core.lock:
            try:
                res = await asyncio.to_thread(self.core.toggle_mod, game_id, mod_id, bool(enabled))
                state = self.core.get_full_state(rescan=False)
                return {**state, "action": res}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

    async def change_mod_target(self, game_id: str, mod_id: str, target_id: str) -> dict[str, Any]:
        assert self.core is not None
        async with self.core.lock:
            try:
                res = await asyncio.to_thread(self.core.change_mod_target, game_id, mod_id, target_id)
                state = self.core.get_full_state(rescan=False)
                return {**state, "action": res}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

    async def delete_mod(self, game_id: str, mod_id: str) -> dict[str, Any]:
        assert self.core is not None
        async with self.core.lock:
            try:
                res = await asyncio.to_thread(self.core.delete_mod, game_id, mod_id)
                state = self.core.get_full_state(rescan=False)
                return {**state, "action": res}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

    async def disable_all(self, game_id: str) -> dict[str, Any]:
        assert self.core is not None
        async with self.core.lock:
            try:
                res = await asyncio.to_thread(self.core.disable_all, game_id)
                state = self.core.get_full_state(rescan=False)
                return {**state, "action": res}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

    async def scan_local_files(self) -> dict[str, Any]:
        assert self.core is not None
        async with self.core.lock:
            files = await asyncio.to_thread(self.core.scan_local_files)
            return {"ok": True, "files": files}

    async def import_local_file(
        self,
        game_id: str,
        file_path: str,
        target_id: str = "auto",
        auto_enable: bool = True,
    ) -> dict[str, Any]:
        assert self.core is not None
        p = Path(file_path).resolve()
        allowed = any(str(p).startswith(str(d.resolve()) + os.sep) for d in INBOX_DIRS if d.exists())
        if not allowed or not p.is_file():
            return {"ok": False, "error": "仅允许从 Downloads 或 Mods/Inbox 目录导入文件"}
        async with self.core.lock:
            try:
                res = await asyncio.to_thread(
                    self.core.import_from_paths, game_id, [p], "", target_id, bool(auto_enable)
                )
                state = self.core.get_full_state(rescan=False)
                return {**state, "action": res}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

    async def sync_display_meta(self, meta_map: dict[str, Any]) -> dict[str, Any]:
        assert self.core is not None
        async with self.core.lock:
            self.core.sync_display_meta(meta_map)
            return self.core.get_full_state(rescan=False)

    async def set_web_enabled(self, enabled: bool) -> dict[str, Any]:
        assert self.core is not None and self.web is not None
        async with self.core.lock:
            self.core.settings["web_enabled"] = bool(enabled)
            self.core.save_settings()
            try:
                await self.web.start(
                    int(self.core.settings.get("web_port", WEB_PORT)),
                    lan=bool(enabled),
                )
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            return self.core.get_full_state(rescan=False)
