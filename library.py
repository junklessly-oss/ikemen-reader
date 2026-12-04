"""
library.py - what Ikemen Reader remembers about your games.

Two kinds of data:

  * LOCAL settings (this device only): which device slot this is (Device 1 / Device 2), the synced
    cloud folder, Locale Emulator / Luna locations, language and display options.
    Stored in %APPDATA%\\IkemenReader\\settings.json.
  * SHARED game info (lives in the cloud folder, so both devices see it): one small JSON file
    per game under  <cloud>/games/, cover images under  <cloud>/artwork/, and <cloud>/devices.json
    (which Windows computer last used each device slot).
    Each game stores exe path and save folder PER DEVICE, and playtime PER DEVICE (so the two
    devices never overwrite each other's numbers); the UI only ever shows the total.

Device slots: internally "PC" = Device 1 and "Laptop" = Device 2 (the names the first version
used, so existing data needs no conversion). The UI never shows these names; it says
"This Device" / "Other Device".
"""
from __future__ import annotations

import functools
import json
import re
import unicodedata
import os
import shutil
import socket
import stat as _stat
import threading
import time
from dataclasses import MISSING, asdict, dataclass, field, fields
from pathlib import Path
from typing import Optional

from sync_engine import need_cloud, safe_game_id

APP_DIR_NAME = "IkemenReader"
OLD_APP_DIR_NAME = "VNLauncher"

SLOTS = ("PC", "Laptop")                 # Device 1, Device 2
SLOT_NUMBER = {"PC": 1, "Laptop": 2}
STATUSES = ("", "reading", "finished", "dropped", "plan")   # also the order shown in every menu
SORTS = ("recent", "hours", "title", "custom")       # custom = the owner's own order (dragged into place)
FOLDER_PLACES = ("mixed", "first", "last")           # where folders go among the games on the main page
DEVICE_FILTERS = ("here", "other", "both")           # the library view the top bar's drop-down picks (two devices)


def other_slot(slot: str) -> str:
    return SLOTS[1] if slot == SLOTS[0] else SLOTS[0]


def this_computer() -> str:
    return os.environ.get("COMPUTERNAME") or socket.gethostname()


def default_app_dir() -> Path:
    base = Path(os.environ.get("APPDATA") or str(Path.home() / ".config"))
    new, old = base / APP_DIR_NAME, base / OLD_APP_DIR_NAME
    if not new.exists() and old.is_dir():
        # first run after the rename: carry settings, sync records and backups over (the old folder
        # is left in place as a safety copy)
        try:
            shutil.copytree(old, new)
        except OSError:
            pass
    return new


PENDING_SESSIONS = "pending_sessions.json"      # sessions whose time read couldn't be written yet (local, per device)


def keep_session(app_dir: Path, game_id: str, machine: str, seconds: float, when: float) -> None:
    """A session's time read couldn't go into the library (the cloud folder didn't answer as the game closed): kept
    on this computer and added by apply_pending_sessions once it answers - never lost."""
    f = Path(app_dir) / PENDING_SESSIONS
    with _PENDING_LOCK:
        try:
            items = json.loads(f.read_text("utf-8"))
            items = items if isinstance(items, list) else []
        except (OSError, ValueError):
            items = []
        items.append({"game": game_id, "machine": machine, "seconds": float(seconds), "when": float(when)})
        _atomic_write(f, json.dumps(items))


def apply_pending_sessions(library: "Library", app_dir: Path) -> int:
    """Add the kept sessions (keep_session) to the library. Stops at the first that can't be written (still not
    answering: the rest wait for next time). A game removed meanwhile drops its sessions. Returns how many went in."""
    f = Path(app_dir) / PENDING_SESSIONS
    if not library.games_dir.is_dir():
        return 0                                        # (the cloud folder still isn't answering: nothing is dropped)
    with _PENDING_LOCK:
        try:
            items = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            return 0
        if not isinstance(items, list):
            items = []
        done = 0
        left = list(items)
        for it in items:
            try:
                game = library.get(str(it["game"]))
                if game is None and library._file(str(it["game"])).exists():
                    break                               # (there but unreadable just now: try again later)
                if game is not None:
                    when = max(float(it["when"]), float(game.last_played or 0))   # (never moves "last read" back)
                    library.record_session(game.game_id, str(it["machine"]), float(it["seconds"]), when=when)
                    done += 1
            except (KeyError, TypeError, ValueError):
                pass                                    # (damaged entry / game gone: dropped)
            except OSError:
                break                                   # (still not answering: keep this one and the rest)
            left.remove(it)
        if left:
            _atomic_write(f, json.dumps(left))
        else:
            f.unlink(missing_ok=True)
        return done


_PENDING_LOCK = threading.Lock()
UNSAVED_NOTES = "unsaved_notes.json"            # notes that couldn't be written yet: {game id: text} (local, per device)


def keep_notes(app_dir: Path, game_id: str, text: str) -> None:
    """A game's notes couldn't go into the library: kept on this computer until apply_unsaved_notes manages it."""
    with _PENDING_LOCK:
        notes = unsaved_notes(app_dir)
        notes[game_id] = text
        _atomic_write(Path(app_dir) / UNSAVED_NOTES, json.dumps(notes, ensure_ascii=False))


def unsaved_notes(app_dir: Path) -> dict:
    try:
        d = json.loads((Path(app_dir) / UNSAVED_NOTES).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(d, dict) else {}


def apply_unsaved_notes(library: "Library", app_dir: Path) -> int:
    """Write the kept notes (keep_notes) into the library; what still can't be written stays kept. A game removed
    meanwhile: its notes stay kept (never thrown away silently). Returns how many were written."""
    with _PENDING_LOCK:
        notes = unsaved_notes(app_dir)
        left, done = dict(notes), 0
        for gid, text in notes.items():
            try:
                library.update(gid, notes=text)
            except KeyError:
                continue
            except OSError:
                break
            left.pop(gid)
            done += 1
        f = Path(app_dir) / UNSAVED_NOTES
        if left:
            _atomic_write(f, json.dumps(left, ensure_ascii=False))
        else:
            f.unlink(missing_ok=True)
        return done


def _atomic_write(path: Path, text: str) -> None:
    """Write via a temp file and swap it in (never half-written). If a sync app is holding the file for a
    moment, try again for a few seconds before giving up."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".vnsync.tmp")
    for attempt in range(8):
        try:
            tmp.write_text(text, "utf-8")
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 7:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            time.sleep(0.4)


_TEXTS: dict[str, dict[str, tuple[int, int, str]]] = {}   # games folder -> {file name: (size, mtime_ns, text)}
_TEXTS_LOCK = threading.Lock()


def _read_game_files(folder: Path) -> list[tuple[str, str]]:
    """The text of every game file in the folder, in name order. A file is read again only when its size or modified
    time changed: a folder listing on Windows already carries both, so nothing is asked about each file - on Google
    Drive's G: every read went through the drive (~1 ms each, seconds while it was busy), and the window did this on
    every drop out of a folder, rename and save."""
    key = os.path.normcase(str(folder))
    with _TEXTS_LOCK:
        known = _TEXTS.get(key, {})
    fresh: dict[str, tuple[int, int, str]] = {}
    try:
        with os.scandir(folder) as it:
            entries = sorted((e for e in it if e.name.lower().endswith(".json")), key=lambda e: e.name.lower())
    except OSError:
        return []
    out, now = [], time.time()
    for e in entries:
        try:
            st = e.stat()
            if not _stat.S_ISREG(st.st_mode):
                continue
            was = known.get(e.name)
            # (a file changed in the last 2 s is always read again: Windows stamps times in ~15 ms steps, so two quick
            # writes of the same length could look identical)
            if was is not None and was[0] == st.st_size and was[1] == st.st_mtime_ns and now - st.st_mtime > 2:
                text = was[2]
            else:
                text = Path(e.path).read_text("utf-8")
        except (OSError, ValueError):
            continue                       # (vanished meanwhile, half-written, not text: skipped like a damaged file)
        fresh[e.name] = (st.st_size, st.st_mtime_ns, text)
        out.append((e.name, text))
    with _TEXTS_LOCK:
        _TEXTS[key] = fresh
    return out


def _known(cls, d: dict) -> dict:
    """Only the keys the dataclass knows, each coerced to the right type (a value of the wrong type,
    e.g. from a damaged or hand-edited file, falls back to the default), so odd files still load."""
    if not isinstance(d, dict):
        return {}
    out = {}
    for f in fields(cls):
        if f.name not in d:
            continue
        v, default = d[f.name], f.default
        if default is MISSING or isinstance(default, (dict, list)) or f.default_factory is not MISSING:
            out[f.name] = v
        elif isinstance(default, bool):
            out[f.name] = v if isinstance(v, bool) else default
        elif isinstance(default, (int, float)):
            try:
                out[f.name] = type(default)(v) if v is not None and not isinstance(v, bool) else default
            except (TypeError, ValueError):
                out[f.name] = default
        elif isinstance(default, str):
            out[f.name] = v if isinstance(v, str) else default
        else:
            out[f.name] = v
    return out


# --------------------------------------------------------------------------- local settings
@dataclass
class LocalSettings:
    machine_name: str                 # device slot: "PC" (Device 1) or "Laptop" (Device 2)
    cloud_root: str
    le_path: str = ""                 # LEProc.exe on this device
    luna_path: str = ""               # LunaTranslator.exe or a LunaHook program on this device
    language: str = "en"              # "en" / "ja"
    pulse: bool = True                # breathing sync lights
    vndb: bool = True                 # automatically fetch covers/titles from VNDB
    vndb_safe_only: bool = False      # only offer covers VNDB rates as safe
    sort: str = "recent"              # one of SORTS
    status_filter: str = "all"        # "all" or one of STATUSES[1:]
    theme: str = "dark"               # "dark" / "light" / "custom"
    custom_colors: dict = field(default_factory=dict)   # the custom theme: colour role -> "#RRGGBB"
    bg_image: str = ""                # library background picture (a copy kept in the app folder)
    bg_opacity: float = 0.35          # 0..1
    bg_zoom: float = 1.0              # background crop: 1 = fill the library area, up to 4x
    bg_x: float = 0.5                 # centre of the visible part, 0..1 of the picture
    bg_y: float = 0.5
    # (new settings go at the end: some code fills the earlier ones by position)
    font_en: str = "Hiragino Maru Gothic ProN"   # font family for the English interface
    font_ja: str = "Hiragino Maru Gothic ProN"   # font family for the Japanese interface
    show_stats: bool = True           # playtime / last played on the covers and the bottom bar
    show_bookmarks: bool = True       # reading-status bookmarks on the covers
    auto_update: bool = False         # install new versions by itself (off: asks when one is available)
    folder_place: str = "mixed"       # where folders go in the automatic sorts: one of FOLDER_PLACES
    last_sort: str = "hours"          # the automatic sort used last (My Arrangement's folder options use it)
    anki_path: str = ""               # anki.exe on this device (opened from the easter egg)
    discord: bool = False             # Discord presence (Browsing / Reading / Tweaking / Away); per device, off at first
    solo: bool = False                # A Solo Device: no syncing, its own library copy (machine_name / cloud_root are
                                      # kept as they were: going back to Dual fills them in again)
    device_filter: str = "here"       # the library view (two devices only): "here" = games set up on this device,
                                      # "other" = set up only on the other one, "both"; per device, not shared
    window_pos: list = field(default_factory=list)   # [x, y] of the main window when last closed (its frame's
                                      # top-left, screen pixels); [] = never closed yet; per device, not shared

    @property
    def library_root(self) -> str:
        """Where the library lives: the cloud folder, or a solo device's own copy on this computer."""
        return str(solo_dir()) if self.solo else self.cloud_root


def load_local_settings(app_dir: Optional[Path] = None) -> Optional[LocalSettings]:
    f = (app_dir or default_app_dir()) / "settings.json"
    try:
        try:
            data = json.loads(f.read_text("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("settings.json")
        except (OSError, ValueError):
            # gone or damaged (power cut mid-write...): the copy of the last good save, rather than the first-time
            # setup (where the wrong Device 1 / 2 could be picked)
            data = json.loads(f.with_name(SETTINGS_SPARE).read_text("utf-8"))
        if not isinstance(data.get("cloud_root"), str) or (not data.get("cloud_root") and data.get("solo") is not True):
            return None                   # (a solo device may never have had a cloud folder)
        if "theme" not in data and data.get("light_mode") is True:   # settings from before themes
            data["theme"] = "light"
        s = LocalSettings(**_known(LocalSettings, data))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if s.machine_name not in SLOTS:
        s.machine_name = SLOTS[0]
    if s.language not in ("en", "ja"):
        s.language = "en"
    if s.folder_place not in FOLDER_PLACES:
        s.folder_place = "mixed"
    if s.last_sort not in ("recent", "hours", "title"):
        s.last_sort = "hours"
    if s.sort not in SORTS:
        s.sort = "recent"
    if s.status_filter != "all" and s.status_filter not in STATUSES[1:]:
        s.status_filter = "all"
    if s.device_filter not in DEVICE_FILTERS:
        s.device_filter = "here"
    if s.theme not in ("dark", "light", "custom"):
        s.theme = "dark"
    s.solo = s.solo is True
    wp = s.window_pos
    s.window_pos = ([int(wp[0]), int(wp[1])] if isinstance(wp, list) and len(wp) == 2
                    and all(isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 100000 for v in wp)
                    else [])
    import math
    fin = lambda v, d: v if math.isfinite(v) else d          # (a hand-edited "NaN" or "Infinity")
    s.bg_opacity = min(1.0, max(0.0, fin(s.bg_opacity, 0.35)))
    s.bg_zoom = min(4.0, max(1.0, fin(s.bg_zoom, 1.0)))
    s.bg_x, s.bg_y = min(1.0, max(0.0, fin(s.bg_x, 0.5))), min(1.0, max(0.0, fin(s.bg_y, 0.5)))
    import re as _re
    s.custom_colors = {k: v for k, v in (s.custom_colors if isinstance(s.custom_colors, dict) else {}).items()
                       if isinstance(k, str) and isinstance(v, str) and _re.fullmatch(r"#[0-9A-Fa-f]{6}", v)}
    return s


SOLO_PARTS = ("games", "artwork", "folders.json", "order.json", "themes")   # the library itself + saved themes (not saves / devices / settings)
SOLO_START = "solo-start.json"     # the shared library as it was when solo began (file times), for the merge


def _same_path(a: str, b: str) -> bool:
    """The same file path, ignoring case and spelling ("" only matches "")."""
    if not a or not b:
        return a == b
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _mtime(f: Path) -> int:
    try:
        return f.stat().st_mtime_ns
    except OSError:
        return 0


def solo_dir(app_dir: Optional[Path] = None) -> Path:
    """A solo device's own library (same layout as the cloud folder's, minus the saves)."""
    return (app_dir or default_app_dir()) / "solo"


def backup_solo_library(app_dir: Optional[Path] = None, keep: int = 5) -> Optional[Path]:
    """A small copy of the solo library (titles, time read, statuses, folders, covers - not the games or saves), the
    last `keep` kept: on a solo device it exists on one disk only (owner's plan). Made on closing and before the
    merge back to Dual. Invisible: no settings."""
    src = solo_dir(app_dir)
    if not (src / "games").is_dir():
        return None
    base = (app_dir or default_app_dir()) / "solo backups"
    dest = base / time.strftime("%Y-%m-%d %H-%M-%S")
    n = 2
    while dest.exists():
        dest = base / (time.strftime("%Y-%m-%d %H-%M-%S") + f" ({n})")
        n += 1
    tmp = dest.with_name(dest.name + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)
    for part in SOLO_PARTS + (SOLO_START,):
        p = src / part
        if p.is_dir():
            shutil.copytree(p, tmp / part)
        elif p.is_file():
            tmp.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, tmp / part)
    tmp.rename(dest)
    old = sorted((d for d in base.iterdir() if d.is_dir() and not d.name.endswith(".partial")),
                 key=lambda d: d.stat().st_mtime)
    for d in old[:-keep]:
        shutil.rmtree(d, ignore_errors=True)
    return dest


def _theme_names(root: Path) -> dict:
    """Saved themes' id -> name (themes.py's list), for the merge back to Dual."""
    try:
        data = json.loads((root / "themes" / "themes.json").read_text("utf-8"))["themes"]
        return {k: v.get("name", "") for k, v in data.items() if isinstance(v, dict)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def start_solo_library(cloud_root: str, app_dir: Optional[Path] = None) -> Path:
    """Going solo: this computer's own copy of the shared library, made fresh from the cloud folder (when there is
    one: a new solo device starts empty). Nothing in the cloud folder changes. An older copy is replaced."""
    root = solo_dir(app_dir)
    fresh = root.with_name("solo.new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    src = Path(cloud_root) if cloud_root else None
    if src is not None and src.is_dir():
        for part in SOLO_PARTS:
            p = src / part
            if p.is_dir():
                shutil.copytree(p, fresh / part)
            elif p.is_file():
                shutil.copy2(p, fresh / part)
    (fresh / "games").mkdir(exist_ok=True)
    # what the shared library looked like when solo began: going back to Dual tells from it what changed where
    snap = {"time": time.time(), "games": {}, "folders": _mtime(fresh / "folders.json"),
            "order": _mtime(fresh / "order.json"), "themes": _theme_names(fresh)}
    for f in (fresh / "games").glob("*.json"):
        snap["games"][f.stem] = _mtime(f)
    _atomic_write(fresh / SOLO_START, json.dumps(snap))
    if root.exists():
        old = root.with_name("solo.old")
        shutil.rmtree(old, ignore_errors=True)
        root.rename(old)
        fresh.rename(root)
        shutil.rmtree(old, ignore_errors=True)
    else:
        fresh.rename(root)
    return root


SETTINGS_SPARE = "settings.backup.json"     # a second copy of settings.json, used if that one is gone or damaged


def save_local_settings(settings: LocalSettings, app_dir: Optional[Path] = None) -> None:
    folder = app_dir or default_app_dir()
    text = json.dumps(asdict(settings), indent=2)
    _atomic_write(folder / "settings.json", text)
    try:
        _atomic_write(folder / SETTINGS_SPARE, text)
    except OSError:
        pass                              # (only the spare: settings.json itself was saved)


# --------------------------------------------------------------------------- shared game data
@dataclass
class MachinePaths:
    exe: str = ""        # the game's .exe on that device
    save_dir: str = ""   # the game's save folder on that device
    args: str = ""       # launch arguments (from the shortcut it was added from, e.g. "malie.exe" for a loader)


@dataclass
class Game:
    game_id: str
    title: str
    artwork: str = ""                                   # file name inside <cloud>/artwork
    paths: dict[str, MachinePaths] = field(default_factory=dict)
    playtime: dict[str, float] = field(default_factory=dict)  # seconds (to the millisecond), per device
    last_played: float = 0.0                            # unix time, shared
    status: str = ""                                    # reading status, one of STATUSES
    use_le: bool = False                                # "Launch With Locale Emulator"
    use_luna: bool = False                              # "Launch With Luna"
    title_locked: bool = False                          # the owner typed this title; never auto-change
    auto_title: str = ""                                # last cleaned window title (kept even when locked)
    manual_title: str = ""                              # the owner's own title, kept while Automatic is on
    registry_key: str = ""                              # HKCU key holding saves, if the game uses one
    artwork_from: str = ""                              # "user" / "vndb" / "removed" (owner removed it:
                                                        # never fetch one automatically again) / ""
    vndb_id: str = ""
    crop_zoom: float = 1.0                              # cover crop: 1.0 = fill the frame, up to 4x
    crop_x: float = 0.5                                 # centre of the visible part, 0..1 of the image
    crop_y: float = 0.5
    folder: str = ""                                    # id of the folder it's in ("" = main grid)
    names: list[str] = field(default_factory=list)      # other names from VNDB (English title, aliases...): search
    names_for: str = ""                                 # the vndb_id those names belong to
    last_played_by: dict[str, float] = field(default_factory=dict)  # unix time per device (since 2026-10-17)
    # devices that removed the game ("Remove From This Device") -> its setup there, kept for when it comes back; it
    # stays in the shared library for the other device (which sees it as set up only there)
    removed_on: dict[str, dict] = field(default_factory=dict)
    # device -> fingerprint of the saves the game made in the session that found its save folder ("Find It While
    # Reading"; only when every file was new in that session). A side of a conflict still holding exactly those
    # saves is named as such, not "(Newer)": the game wrote them by starting, they may hold no progress (owner)
    setup_saves: dict[str, str] = field(default_factory=dict)
    notes: str = ""                                     # the owner's notes on the game (right-click > Notes)
    vndb_multi: bool = False                            # its VNDB entry has 2+ covers: Edit offers Choose VNDB Cover

    def removed_here(self, machine: str) -> bool:
        return machine in self.removed_on

    @property
    def total_playtime(self) -> float:
        return sum(self.playtime.values())

    def last_played_on(self, machine: str) -> Optional[float]:
        """When this device last read it: a time, 0.0 = never read there, None = read there but not recorded
        (both devices read it before dates were kept per device: the shared date can't be told apart)."""
        if machine in self.last_played_by:
            return self.last_played_by[machine]
        if self.playtime.get(machine, 0) <= 0:
            return 0.0
        if not any(s > 0 for m, s in self.playtime.items() if m != machine):
            return self.last_played or None   # (only this device ever read it: the shared date is its own)
        return None

    def paths_for(self, machine: str) -> MachinePaths:
        return self.paths.get(machine) or MachinePaths()

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False)

    @staticmethod
    def from_json(text: str) -> "Game":
        d = json.loads(text)
        if not isinstance(d, dict) or not isinstance(d.get("game_id"), str) or not d["game_id"] \
                or not isinstance(d.get("title"), str):
            raise ValueError("not a game file")
        rest = _known(Game, d)
        paths = d.get("paths") if isinstance(d.get("paths"), dict) else {}
        rest["paths"] = {m: MachinePaths(**_known(MachinePaths, p)) for m, p in paths.items() if isinstance(p, dict)}
        playtime = d.get("playtime") if isinstance(d.get("playtime"), dict) else {}
        rest["playtime"] = {}
        for m, s in playtime.items():
            try:
                v = float(s)
                if v == v and v != float("inf"):              # (not NaN / infinity)
                    rest["playtime"][m] = max(0.0, round(v, 3))
            except (TypeError, ValueError):
                pass
        gone = d.get("removed_on") if isinstance(d.get("removed_on"), dict) else {}
        rest["removed_on"] = {m: {k: v for k, v in p.items() if k in ("exe", "save_dir") and isinstance(v, str)}
                              for m, p in gone.items() if isinstance(m, str) and isinstance(p, dict)}
        by = d.get("last_played_by") if isinstance(d.get("last_played_by"), dict) else {}
        rest["last_played_by"] = {}
        for m, t in by.items():
            try:
                v = float(t)
                if 0.0 <= v < 1e11:                           # (also catches NaN / infinity)
                    rest["last_played_by"][m] = v
            except (TypeError, ValueError):
                pass
        setup = d.get("setup_saves") if isinstance(d.get("setup_saves"), dict) else {}
        rest["setup_saves"] = {m: fp for m, fp in setup.items() if isinstance(m, str) and isinstance(fp, str) and fp}
        names = rest.get("names")
        rest["names"] = [n for n in names if isinstance(n, str) and n][:40] if isinstance(names, list) else []
        if rest.get("status") not in STATUSES:
            rest["status"] = ""
        art = rest.get("artwork", "")
        if art and (Path(art).name != art or art in (".", "..")):
            rest["artwork"] = ""         # only a plain file name inside <cloud>/artwork is ever used
        lp = rest.get("last_played", 0.0)
        if not (0.0 <= lp < 1e11):       # (also catches NaN / infinity)
            rest["last_played"] = 0.0
        if not (1.0 <= rest.get("crop_zoom", 1.0) <= 4.0):
            rest["crop_zoom"] = 1.0
        for k in ("crop_x", "crop_y"):
            if not (0.0 <= rest.get(k, 0.5) <= 1.0):
                rest[k] = 0.5
        return Game(**rest)


class Library:
    strict = False          # the program's own library: never write while its folder is missing (MainWindow, vn.py)

    def _write(self, path: Path, text: str) -> None:
        """Every write into the library: in the program, only while its folder is there (see sync_engine.CloudMissing)."""
        if self.strict:
            need_cloud(self.root)
        _atomic_write(path, text)

    def __init__(self, cloud_root: str | Path):
        self.root = Path(cloud_root)
        self.games_dir = self.root / "games"
        self.art_dir = self.root / "artwork"
        self.devices_file = self.root / "devices.json"
        self.folders_file = self.root / "folders.json"
        self.order_file = self.root / "order.json"          # the library's own order (Custom)
        self.discord_file = self.root / "discord.json"      # the device used last (only it shows on Discord)

    def _file(self, game_id: str) -> Path:
        return self.games_dir / f"{safe_game_id(game_id)}.json"

    def get(self, game_id: str) -> Optional[Game]:
        try:
            return Game.from_json(self._file(game_id).read_text("utf-8"))
        except Exception:  # noqa: BLE001 - missing, half-synced or damaged: treat as absent
            return None

    def list_games(self) -> list[Game]:
        found: dict[str, tuple[bool, Game]] = {}
        for name, text in _read_game_files(self.games_dir):
            try:
                g = Game.from_json(text)
            except Exception:  # noqa: BLE001 - unreadable, half-synced or damaged: skip just this one
                continue
            # a sync app's duplicate copy of the same game file ("G (1).json" - it sorts BEFORE "G.json"): the game's
            # own file wins, the one every change is written to (the copy shown, edits seemed not to stick)
            own = name.casefold() == self._file(g.game_id).name.casefold()
            if g.game_id not in found or (own and not found[g.game_id][0]):
                found[g.game_id] = (own, g)
        return sorted((g for _own, g in found.values()), key=lambda g: g.title.lower())

    def find(self, title_or_id: str) -> Optional[Game]:
        key = title_or_id.strip().lower()
        for g in self.list_games():
            if key in (g.title.lower(), g.game_id.lower()):
                return g
        return None

    def find_by_exe(self, exe: str) -> Optional[Game]:
        """The game that already uses this .exe on any device (to avoid adding it twice)."""
        want = os.path.normcase(os.path.abspath(exe))
        for g in self.list_games():
            for p in g.paths.values():
                if p.exe and os.path.normcase(os.path.abspath(p.exe)) == want:
                    return g
        return None

    def save(self, game: Game) -> None:
        self._write(self._file(game.game_id), game.to_json())

    def _check_title(self, title: str, except_id: str = "") -> str:
        title = title.strip()
        if not title:
            raise ValueError("error.title_empty")
        for g in self.list_games():
            if g.game_id != except_id and g.title.lower() == title.lower():
                raise ValueError("error.title_taken")
        return title

    def _free_id(self, title: str) -> str:
        # leave room for " (2)" etc. within the 80-character limit: otherwise the limit would cut the
        # number off again and this would look at the same taken name forever
        base = safe_game_id(safe_game_id(title)[:72])
        gid, n = base, 1
        # only the game file counts: a removed-then-re-added game reconnects to its saves in the cloud
        while self._file(gid).exists() or safe_game_id(gid) != gid:
            n += 1
            gid = f"{base} ({n})"
            if n > 100000:
                raise ValueError("error.title_taken")
        return gid

    def add_game(self, title: str, machine: str, exe: str = "", save_dir: str = "",
                 artwork_src: Optional[str] = None, **extra) -> Game:
        title = self._check_title(title)
        game = Game(game_id=self._free_id(title), title=title,
                    paths={machine: MachinePaths(exe, save_dir)}, **extra)
        self.save(game)
        if artwork_src:
            self.set_artwork(game.game_id, artwork_src, source=extra.get("artwork_from") or "user",
                             reset_crop=False)
        return self.get(game.game_id)

    def set_paths(self, game_id: str, machine: str, exe: Optional[str] = None,
                  save_dir: Optional[str] = None, args: Optional[str] = None) -> Game:
        game = self.get(game_id)
        if game is None:
            raise KeyError(game_id)
        p = game.paths_for(machine)
        before = game.removed_on.pop(machine, None)      # set up here again after "Remove From This Device"
        if before and not p.save_dir:
            p.save_dir = before.get("save_dir", "")      # (its save folder from before comes back with it)
        if exe is not None:
            if not _same_path(exe, p.exe):
                p.args = ""                              # (another program: the old arguments were for that one)
            p.exe = exe
        if args is not None:
            p.args = args
        if save_dir is not None:
            p.save_dir = save_dir
        game.paths[machine] = p
        self.save(game)
        return game

    def update(self, game_id: str, **changes) -> Game:
        """Re-read the game, apply simple field changes, save. Used for checkboxes, status, etc."""
        game = self.get(game_id)
        if game is None:
            raise KeyError(game_id)
        if "title" in changes:
            changes["title"] = self._check_title(changes["title"], except_id=game_id)
        for k, v in changes.items():
            if not hasattr(game, k) or k in ("game_id", "paths", "playtime"):
                raise AttributeError(k)
            setattr(game, k, v)
        self.save(game)
        return game

    def edit(self, game_id: str, title: str, paths: dict[str, MachinePaths],
             artwork_src: Optional[str] = None, artwork_from: str = "user", **changes) -> Game:
        """Apply the game settings dialog. The game id (which names the cloud save folder) never
        changes, so renaming is safe. Re-reads first so playtime added meanwhile isn't lost."""
        if self.get(game_id) is None:
            raise KeyError(game_id)
        title = self._check_title(title, except_id=game_id)
        if artwork_src:
            self.set_artwork(game_id, artwork_src, source=artwork_from)
        game = self.get(game_id)
        game.title = title
        for machine, p in paths.items():
            old = game.paths.get(machine)
            # arguments not given: the ones it had stay, as long as it's still the same program
            args = (getattr(p, "args", "") or "").strip() or (old.args if old and _same_path(old.exe, p.exe.strip()) else "")
            game.paths[machine] = MachinePaths(p.exe.strip(), p.save_dir.strip(), args)
        for k, v in changes.items():
            if not hasattr(game, k) or k in ("game_id", "paths", "playtime"):
                raise AttributeError(k)
            setattr(game, k, v)
        self.save(game)
        return game

    def remove(self, game_id: str) -> dict:
        """Forget a game. Its saves (local and in the cloud) are left alone. Returns what was removed (the game file,
        its cover, its folder if that emptied) for restore_removed - Undo."""
        game = self.get(game_id)
        removed: dict = {"id": game_id}
        try:
            removed["game"] = self._file(game_id).read_text("utf-8")
        except OSError:
            pass
        if game and game.artwork:
            try:
                removed["art"] = (game.artwork, (self.art_dir / game.artwork).read_bytes())
            except OSError:
                pass
        if game and game.folder:
            removed["folder"] = (game.folder, self._folders_raw().get(game.folder))
        self._file(game_id).unlink(missing_ok=True)
        if game and game.artwork:
            (self.art_dir / game.artwork).unlink(missing_ok=True)
        if game and game.folder:
            self._drop_folder_if_empty(game.folder)
        return removed

    def remove_here(self, game_id: str, machine: str) -> dict:
        """Remove From This Device: the game leaves this device's library only. Its setup here is kept in removed_on
        (for Undo, or when it's set up here again); the other device keeps it, now set up only there. If no other
        device has it set up, it's simply removed (remove()). Returns what restore_removed needs for Undo."""
        game = self.get(game_id)
        if game is None:
            raise KeyError(game_id)
        if not any(p.exe for m, p in game.paths.items() if m != machine):
            return self.remove(game_id)                  # (nobody else has it: gone for good, as before)
        p = game.paths.pop(machine, None) or MachinePaths()
        game.removed_on[machine] = {"exe": p.exe, "save_dir": p.save_dir, "args": p.args}
        self.save(game)
        return {"id": game_id, "here": machine}

    def restore_removed(self, removed: dict) -> Optional[Game]:
        """Undo remove() / remove_here(): the game comes back as it was (remove(): the game file, its cover and the
        folder it emptied). None if there's nothing to bring back or the game is already back."""
        if removed.get("here"):
            game = self.get(removed.get("id", ""))
            machine = removed["here"]
            if game is None or machine not in game.removed_on:
                return None
            p = game.removed_on.pop(machine)
            game.paths[machine] = MachinePaths(p.get("exe", ""), p.get("save_dir", ""), p.get("args", ""))
            self.save(game)
            return game
        text = removed.get("game")
        gid = removed.get("id", "")
        if not text or not gid or self._file(gid).exists():
            return None
        art = removed.get("art")
        if art:
            if self.strict:
                need_cloud(self.root)
            self.art_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.art_dir / (art[0] + ".vnsync.tmp")
            tmp.write_bytes(art[1])
            os.replace(tmp, self.art_dir / art[0])
        folder = removed.get("folder")
        if folder and folder[1] is not None:
            fid, entry = folder
            raw = self._folders_raw()
            if fid not in raw:                       # (it emptied and went: back with its name, sort and order)
                raw[fid] = entry
                self._write(self.folders_file, json.dumps(
                    {k: {kk: vv for kk, vv in v.items() if vv or kk == "name"} for k, v in raw.items()},
                    indent=2, ensure_ascii=False))
        self._write(self._file(gid), text)
        return self.get(gid)

    # -- folders (like app folders on a phone: a game is in at most one; empty folders disappear)
    def _folders_raw(self) -> dict[str, dict]:
        """folder id -> {"name", "sort" ("" = same as the library), "order" (game ids, for Custom)}."""
        try:
            data = json.loads(self.folders_file.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        out = {}
        for fid, v in data.items():
            if not isinstance(v, dict):
                continue
            order = v.get("order")
            out[fid] = {"name": v.get("name") if isinstance(v.get("name"), str) else "",
                        "sort": v.get("sort") if v.get("sort") in SORTS else "",
                        "order": [x for x in order if isinstance(x, str)] if isinstance(order, list) else []}
        return out

    def list_folders(self) -> dict[str, str]:
        """folder id -> name."""
        return {fid: v["name"] for fid, v in self._folders_raw().items()}

    def _write_folders(self, folders: dict[str, str]) -> None:
        raw = self._folders_raw()
        data = {}
        for fid, name in folders.items():
            extra = raw.get(fid, {})
            entry = {"name": name}
            if extra.get("sort"):
                entry["sort"] = extra["sort"]
            if extra.get("order"):
                entry["order"] = extra["order"]
            data[fid] = entry
        self._write(self.folders_file, json.dumps(data, indent=2, ensure_ascii=False))

    def _write_folder_field(self, fid: str, key: str, value) -> None:
        raw = self._folders_raw()
        if fid not in raw:
            raise KeyError(fid)
        raw[fid][key] = value
        data = {f: {k: v for k, v in e.items() if k == "name" or v} for f, e in raw.items()}
        self._write(self.folders_file, json.dumps(data, indent=2, ensure_ascii=False))

    def folder_sort(self, fid: str) -> str:
        """The folder's own sort, or "" when it follows the library's."""
        return self._folders_raw().get(fid, {}).get("sort", "")

    def set_folder_sort(self, fid: str, sort: str) -> None:
        self._write_folder_field(fid, "sort", sort if sort in SORTS else "")

    def folder_order(self, fid: str) -> list[str]:
        return list(self._folders_raw().get(fid, {}).get("order", []))

    def set_folder_order(self, fid: str, order: list[str]) -> None:
        self._write_folder_field(fid, "order", [x for x in order if isinstance(x, str)])

    # -- the library's own order (sort: Custom): game ids and "folder:<id>" for folders
    def library_order(self) -> list[str]:
        try:
            data = json.loads(self.order_file.read_text("utf-8"))
        except (OSError, ValueError):
            return []
        order = data.get("library") if isinstance(data, dict) else None
        return [x for x in order if isinstance(x, str)] if isinstance(order, list) else []

    def set_library_order(self, order: list[str]) -> None:
        self._write(self.order_file, json.dumps({"library": [x for x in order if isinstance(x, str)]},
                                                  indent=1, ensure_ascii=False))

    # -- this device's own arrangements (owner, 2026-10-25): This Device / Other Device are views from one computer,
    # so My Arrangement in them (main page + inside folders) and every folder's sort belong to that computer alone;
    # only Both Devices uses the shared order above. views/<slot>.json, written only by that device.
    slot = ""                                            # this device's slot ("" = My Device: everything shared)

    def _view_file(self, slot: str) -> Optional[Path]:
        return self.root / "views" / f"{slot}.json" if slot in SLOTS else None

    def view_orders(self, slot: str) -> dict:
        """{"library": {view: [ids]}, "folders": {view: {fid: [ids]}}, "folder_sorts": {fid: sort} or None (never
        chosen here: the shared ones apply)}. view = "here" / "other"; a view not listed uses the shared order."""
        out = {"library": {}, "folders": {}, "folder_sorts": None}
        path = self._view_file(slot)
        try:
            data = json.loads(path.read_text("utf-8")) if path else {}
        except (OSError, ValueError):
            return out
        if not isinstance(data, dict):
            return out

        def ids(v) -> Optional[list]:
            return [x for x in v if isinstance(x, str)] if isinstance(v, list) else None
        for view in ("here", "other"):
            lib = ids((data.get("library") or {}).get(view) if isinstance(data.get("library"), dict) else None)
            if lib is not None:
                out["library"][view] = lib
            folders = (data.get("folders") or {}).get(view) if isinstance(data.get("folders"), dict) else None
            if isinstance(folders, dict):
                out["folders"][view] = {f: o for f, o in ((f, ids(o)) for f, o in folders.items()) if o is not None}
        sorts = data.get("folder_sorts")
        if isinstance(sorts, dict):
            out["folder_sorts"] = {f: s for f, s in sorts.items() if s in SORTS or s == ""}
        return out

    def _write_view(self, slot: str, change) -> dict:
        path = self._view_file(slot)
        if path is None:
            raise KeyError(slot)
        data = self.view_orders(slot)
        change(data)
        self._write(path, json.dumps({k: v for k, v in data.items() if v is not None}, indent=1, ensure_ascii=False))
        return data

    def set_view_order(self, slot: str, view: str, order: list[str], fid: str = "") -> None:
        """My Arrangement of one of this device's views: its main page, or (fid) inside that folder."""
        order = [x for x in order if isinstance(x, str)]

        def change(d):
            if fid:
                d["folders"].setdefault(view, {})[fid] = order
            else:
                d["library"][view] = order
        self._write_view(slot, change)

    def set_own_folder_sort(self, slot: str, fid: str, sort: str) -> None:
        """A folder's sort on this device ("" = same as the library). The first time, the shared ones are the start."""
        def change(d):
            if d["folder_sorts"] is None:
                d["folder_sorts"] = {f: v["sort"] for f, v in self._folders_raw().items() if v["sort"]}
            d["folder_sorts"][fid] = sort if sort in SORTS else ""
        self._write_view(slot, change)

    def _forget_in_views(self, game_id: str, left: str, joined: str) -> None:
        """set_folder for this device's views: out of the folder's arrangement it left, out of the main page's when
        it joined one (so it lands at the end of the new place, as in the shared order)."""
        path = self._view_file(self.slot)
        if path is None or not path.exists():
            return
        d = self.view_orders(self.slot)
        changed = False
        for view in ("here", "other"):
            lists = ([d["library"].get(view)] if joined else []) + \
                    ([d["folders"].get(view, {}).get(left)] if left else [])
            for lst in lists:
                if lst and game_id in lst:
                    lst.remove(game_id)
                    changed = True
        if changed:
            self._write_view(self.slot, lambda data: data.update({k: d[k] for k in ("library", "folders")}))

    def create_folder(self, name: str) -> str:
        import uuid
        folders = self.list_folders()
        fid = uuid.uuid4().hex[:10]
        folders[fid] = name.strip()
        self._write_folders(folders)
        return fid

    def rename_folder(self, fid: str, name: str) -> None:
        folders = self.list_folders()
        folders[fid] = name.strip()
        self._write_folders(folders)

    def delete_folder(self, fid: str) -> None:
        """Remove the folder; its games go back to the main grid (nothing is deleted)."""
        for g in self.list_games():
            if g.folder == fid:
                self.update(g.game_id, folder="")
        folders = self.list_folders()
        if folders.pop(fid, None) is not None:
            self._write_folders(folders)

    def set_folder(self, game_id: str, fid: str) -> Game:
        """Put a game in a folder ("" = take it out). A folder left empty is removed."""
        current = self.get(game_id)
        if current is None:
            raise KeyError(game_id)
        old = current.folder
        game = self.update(game_id, folder=fid)
        if old and old != fid:
            self._drop_folder_if_empty(old)
            if old in self._folders_raw() and game_id in self.folder_order(old):
                self.set_folder_order(old, [x for x in self.folder_order(old) if x != game_id])
        if fid and game_id in self.library_order():
            self.set_library_order([x for x in self.library_order() if x != game_id])
        if old != fid:
            self._forget_in_views(game_id, old, fid)
        return game

    def _drop_folder_if_empty(self, fid: str) -> None:
        # only called right after this device took a game out, so it can't race a folder the other
        # device is still filling
        if not any(g.folder == fid for g in self.list_games()):
            folders = self.list_folders()
            if folders.pop(fid, None) is not None:
                self._write_folders(folders)

    def set_artwork(self, game_id: str, src: str, source: str = "user", reset_crop: bool = True) -> Game:
        game = self.get(game_id)
        if game is None:
            raise KeyError(game_id)
        src_path = Path(src)
        if self.strict:
            need_cloud(self.root)
        self.art_dir.mkdir(parents=True, exist_ok=True)
        dest_name = f"{safe_game_id(game_id)}{src_path.suffix.lower() or '.jpg'}"
        if src_path.resolve() != (self.art_dir / dest_name).resolve():
            shutil.copy2(src_path, self.art_dir / dest_name)
        if game.artwork and game.artwork != dest_name:   # (only after the new one is in: it may come from the old)
            (self.art_dir / game.artwork).unlink(missing_ok=True)
        game.artwork = dest_name
        game.artwork_from = source
        if reset_crop:
            game.crop_zoom, game.crop_x, game.crop_y = 1.0, 0.5, 0.5
        self.save(game)
        return game

    def clear_artwork(self, game_id: str) -> Game:
        """Remove the cover. Remembered as "removed" so VNDB won't add one back automatically."""
        game = self.get(game_id)
        if game is None:
            raise KeyError(game_id)
        if game.artwork:
            (self.art_dir / game.artwork).unlink(missing_ok=True)
        game.artwork = ""
        game.artwork_from = "removed"
        game.crop_zoom, game.crop_x, game.crop_y = 1.0, 0.5, 0.5
        self.save(game)
        return game

    def artwork_path(self, game: Game) -> Optional[Path]:
        p = self.art_dir / game.artwork if game.artwork else None
        return p if p and p.is_file() else None

    def record_session(self, game_id: str, machine: str, seconds: float,
                       when: Optional[float] = None) -> Game:
        """Add playtime and set "last played". Re-reads first so an edit made meanwhile isn't lost."""
        game = self.get(game_id)
        if game is None:
            raise KeyError(game_id)
        game.playtime[machine] = round(game.playtime.get(machine, 0) + max(0.0, float(seconds)), 3)
        game.last_played = when if when is not None else time.time()
        game.last_played_by[machine] = game.last_played
        self.save(game)
        return game

    def change_signature(self) -> tuple:
        """A cheap fingerprint of everything shared in the cloud folder that the window shows: the game files,
        folders, covers and saves (names, sizes and modified times only, nothing is read). If it differs from
        last time, something changed - e.g. the other device added a game or uploaded newer saves."""
        def listing(folder: Path, deep: bool = False) -> tuple:
            # (sizes and times straight from the folder listings: on Windows they come with it, so the drive isn't
            # asked about each file - this runs every 4 s over every game, cover and save file)
            out = []
            stack = [(str(folder), "")]
            try:
                while stack:
                    path, rel = stack.pop()
                    with os.scandir(path) as it:
                        for e in it:
                            try:
                                if e.is_dir(follow_symlinks=False):
                                    if deep:
                                        stack.append((e.path, rel + e.name + os.sep))
                                    continue
                                if e.name.endswith(".tmp"):
                                    continue
                                st = e.stat(follow_symlinks=False)
                            except OSError:
                                continue
                            out.append((rel + e.name, st.st_size, st.st_mtime_ns))
            except OSError:
                if not out:
                    return ()
            return tuple(sorted(out))
        def stamp(f: Path):
            try:
                st = f.stat()
                return (st.st_size, st.st_mtime_ns)
            except OSError:
                return None
        # (the other device's own arrangement too: rearranged there, the Other Device view here follows. Not ours:
        # our own writes would look like news from the other device)
        other = self._view_file(next((s for s in SLOTS if s != self.slot), "")) if self.slot in SLOTS else None
        return (listing(self.games_dir), listing(self.art_dir), listing(self.root / "saves", deep=True),
                stamp(self.folders_file), stamp(self.order_file), stamp(other) if other is not None else None)

    # -- device slots (safeguard against both computers picking the same number)
    def _devices(self) -> dict:
        try:
            d = json.loads(self.devices_file.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(d, dict):
            return {}
        return {k: v for k, v in d.items() if isinstance(v, dict) and isinstance(v.get("computer"), str)}

    def slot_owner(self, slot: str) -> Optional[str]:
        """The Windows computer name that last used this device slot, if any."""
        return (self._devices().get(slot) or {}).get("computer") or None

    def claim_slot(self, slot: str, computer: Optional[str] = None) -> None:
        d = self._devices()
        d[slot] = {"computer": computer or this_computer(), "seen": time.time()}
        self._write(self.devices_file, json.dumps(d, indent=2, ensure_ascii=False))

    def known_computers(self) -> set[str]:
        return {v.get("computer") for v in self._devices().values() if v.get("computer")}

    # -- Discord: only the device used last shows a status (owner, 2026-10-26)
    def discord_device(self) -> Optional[str]:
        """The device slot used most recently, or None (not known: each device shows its own, as before)."""
        try:
            d = json.loads(self.discord_file.read_text("utf-8"))
        except (OSError, ValueError):
            return None
        v = d.get("device") if isinstance(d, dict) else None
        return v if isinstance(v, str) and v else None

    def claim_discord(self, slot: str) -> None:
        """This device is in use now: the other one's status goes (whoever wrote last wins - no clocks compared)."""
        self._write(self.discord_file, json.dumps({"device": slot, "at": time.time()}))


def sort_games(games: list[Game], how: str) -> list[Game]:
    if how == "hours":
        return sorted(games, key=lambda g: (-g.total_playtime, title_sort_key(g.title)))
    if how == "title":
        return sorted(games, key=lambda g: title_sort_key(g.title))
    return sorted(games, key=lambda g: (-g.last_played, title_sort_key(g.title)))


_PUNCT = re.compile(r"[\s\-‐―–—~・:!?\"「」『』【】()\[\].,、。☆★♪†×/&+]")


def _fold(text: str) -> str:
    """Width, case and katakana/hiragana don't matter; apostrophes vanish (Bunny's = bunnys)."""
    s = unicodedata.normalize("NFKC", text).casefold().replace("'", "").replace("’", "")
    return "".join(chr(ord(c) - 0x60) if 0x30A1 <= ord(c) <= 0x30F6 else c for c in s)


def _is_kanji(c: str) -> bool:
    o = ord(c)
    return 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0xF900 <= o <= 0xFAFF or c == "々"


def _is_kana(c: str) -> bool:
    return 0x3040 <= ord(c) <= 0x30FF


@functools.lru_cache(maxsize=16384)
def search_key(text: str) -> str:
    """Folded, without spaces or punctuation ("サクラノ詩 -櫻の森の上を舞う-" -> "さくらの詩櫻の森の上を舞う")."""
    return _PUNCT.sub("", _fold(text))


@functools.lru_cache(maxsize=16384)
def _words(text: str) -> tuple[str, ...]:
    """The Latin / number words of a name, in order ("Sakura no Toki" -> sakura, no, toki;
    "11月のアルカディア" -> 11). Japanese characters only separate them."""
    return tuple(re.findall(r"[0-9a-zÀ-ɏ]+", _fold(text)))      # (Latin letters incl. accented)


def matches_search(game: "Game", query: str) -> bool:
    """Does the search box's text find this game (its title, or any name VNDB knows it by)? See matches_names."""
    return matches_names((game.title, *game.names), query)


def matches_names(names: tuple, query: str) -> bool:
    """Does the search box's text find one of these names (a game's titles, a folder's name)? Typing has to
    follow a name, not just contain the letters:
    - with kanji: the name contains it, anywhere ("刻" finds サクラノ刻);
    - kana: the name starts with it ("まま" finds ままごと and ママトモ);
    - Latin letters: the start of a word ("ind" finds Indigo, "toki" finds Sakura no Toki, "sakuranotoki"
      too); several words each start a word of the name, in that order, gaps allowed ("sakura toki",
      "girls 1"). A single letter only finds names that START with it: every English title / alias has some
      word starting with almost any letter ("a" found Bunny's through "Bunny's Rent-a-Mom Agency").
    - numbers: that whole number ("1" finds volume 1, not 11月)."""
    key = search_key(query)
    if not key:
        return True
    if any(_is_kanji(c) for c in key):
        return any(key in search_key(n) for n in names)
    if any(_is_kana(c) for c in key):
        return any(search_key(n).startswith(key) for n in names)
    qw = _words(query)
    if not qw:
        return False
    if key.isdigit():                                   # a number: that whole number, anywhere ("1" finds
        return any(key in re.findall(r"\d+", _fold(n)) for n in names)   # "お姫さま 1", not "11月")
    if len(key) == 1:                                   # one letter: names that begin with it, nothing else
        return any(search_key(n).startswith(key) for n in names)
    def fits(q: str, word: str) -> bool:
        return word == q if q.isdigit() else word.startswith(q)      # (a number: exactly that one)

    for n in names:
        words = _words(n)
        if len(qw) == 1:
            if any("".join(words[i:]).startswith(qw[0]) for i in range(len(words))):
                return True
            continue
        j = 0                                           # each typed word starts a later word of the name
        for word in words:
            if fits(qw[j], word):
                j += 1
                if j == len(qw):
                    return True
    return False


@functools.lru_cache(maxsize=16384)       # (asked for every game on every keystroke in the search box)
def title_sort_key(title: str) -> tuple:
    """Japanese-aware ordering: Latin titles first (A-Z), then kana in あいうえお order (katakana
    sorted together with hiragana), then kanji. Not a full reading-based sort (kanji readings
    would need a dictionary), but it keeps kana titles in gojūon order."""
    out = []
    for ch in title.casefold():
        o = ord(ch)
        if 0x30A1 <= o <= 0x30F6:            # katakana -> hiragana
            ch = chr(o - 0x60)
            o -= 0x60
        if 0x3041 <= o <= 0x3096:
            group = 1
        elif 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF:
            group = 2
        else:
            group = 0
        out.append((group, ch))
    return tuple(out)


# --------------------------------------------------------------------------- back to Dual: the merge
def _solo_start(root: Path) -> dict:
    try:
        d = json.loads((root / SOLO_START).read_text("utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("games"), dict) else {"games": {}}
    except (OSError, ValueError):
        return {"games": {}}


def _exe_name(exe: str) -> str:
    return Path(exe.replace("\\", "/")).name if exe else ""


def _same_game(g: Game, other: Game, machine: str) -> bool:
    """Added here while solo, and another device added the same game meanwhile (matched like "Set Up on This
    Device": the same exe file name or title; names many games share don't count)."""
    from titles import is_engine_name, is_generic_name
    mine = _exe_name(g.paths_for(machine).exe)
    stem = Path(mine).stem
    name = "" if not mine or is_generic_name(stem) or is_engine_name(stem) else mine.casefold()
    names = {_exe_name(p.exe).casefold() for m, p in other.paths.items() if p.exe and m != machine}
    titles = {t.casefold() for t in (g.title, g.auto_title) if t and not is_engine_name(t) and not is_generic_name(t)}
    theirs = {t.casefold() for t in (other.title, other.auto_title) if t}
    return bool((name and name in names) or titles & theirs)


def solo_joins(cloud_root: str, machine: str, app_dir: Optional[Path] = None) -> list[tuple[Game, Game]]:
    """Games added on this computer while solo that the shared library also gained meanwhile (another device added
    them, not set up here): (solo game, shared game) - the owner chooses whether each pair becomes one game."""
    root = solo_dir(app_dir)
    start = _solo_start(root)["games"]
    C = Library(cloud_root)
    shared = [g for g in C.list_games() if not g.paths_for(machine).exe]
    out, taken = [], set()
    for g in Library(root).list_games():
        if g.game_id in start or not g.paths_for(machine).exe or C._file(g.game_id).exists():
            continue
        match = next((o for o in shared if o.game_id not in taken and _same_game(g, o, machine)), None)
        if match is not None:
            taken.add(match.game_id)
            out.append((g, match))
    return out


def merge_solo(cloud_root: str, machine: str, joins: Optional[dict] = None, app_dir: Optional[Path] = None) -> dict:
    """Back to Dual (owner's plan): this computer's solo library goes into the shared one. Per game, the details (title,
    cover, status, folder...) of the side changed most recently win; this computer's own setup, time read and dates
    always come from the solo copy, the other devices' from the shared one - nothing is lost. Games added while solo
    join the library (or become one with the shared game in `joins`: solo id -> shared id); games removed here while
    solo leave this device's library. Folders / My Arrangement: the side changed last wins, the rest go at the end.
    Nothing changed since solo -> nothing happens. Returns counts (added / updated / joined / removed)."""
    root = solo_dir(app_dir)
    S, C = Library(root), Library(cloud_root)
    C.games_dir.mkdir(parents=True, exist_ok=True)
    C.art_dir.mkdir(parents=True, exist_ok=True)
    snap = _solo_start(root)
    start = snap["games"]
    joins = dict(joins or {})
    report = {"added": 0, "updated": 0, "joined": 0, "removed": 0}

    def copy_art(g: Game) -> None:
        src = S.art_dir / g.artwork if g.artwork else None
        if src is not None and src.is_file():
            dest = C.art_dir / g.artwork
            if not dest.exists() or _mtime(dest) != _mtime(src):
                shutil.copy2(src, dest)

    def combine(details: Game, solo: Game, shared: Optional[Game], gid: str) -> Game:
        g = Game(**{**details.__dict__, "game_id": gid})
        paths = dict(shared.paths) if shared else {}
        play = dict(shared.playtime) if shared else {}
        by = dict(shared.last_played_by) if shared else {}
        removed = dict(shared.removed_on) if shared else {}
        for d, src in ((paths, solo.paths), (play, solo.playtime), (by, solo.last_played_by), (removed, solo.removed_on)):
            d.pop(machine, None)
            if machine in src:
                d[machine] = src[machine]
        g.paths, g.playtime, g.last_played_by, g.removed_on = paths, play, by, removed
        g.last_played = max(solo.last_played, shared.last_played if shared else 0.0)
        return g

    solo_games = {g.game_id: g for g in S.list_games()}
    renamed = {}                                       # solo id -> shared id (joined)
    for gid, sg in solo_games.items():
        target = C.get(joins[gid]) if gid in joins else None
        if target is not None:
            newer = _mtime(S._file(gid)) >= _mtime(C._file(target.game_id))
            if newer:
                copy_art(sg)
            C.save(combine(sg if newer else target, sg, target, target.game_id))
            renamed[gid] = target.game_id
            report["joined"] += 1
            continue
        cg = C.get(gid)
        changed_s = _mtime(S._file(gid)) != start.get(gid)
        if cg is not None:
            if not changed_s:
                continue                               # (nothing changed here: the shared copy stands)
            changed_c = _mtime(C._file(gid)) != start.get(gid)
            solo_wins = not changed_c or _mtime(S._file(gid)) >= _mtime(C._file(gid))
            if solo_wins:
                copy_art(sg)
            C.save(combine(sg if solo_wins else cg, sg, cg, gid))
            report["updated"] += 1
        elif gid not in start or changed_s:
            # added while solo - or removed on another device meanwhile but read / changed here: kept
            copy_art(sg)
            C.save(sg)
            report["added" if gid not in start else "updated"] += 1
    for gid in start:                                 # removed here while solo: leaves this device's library
        if gid not in solo_games:
            cg = C.get(gid)
            if cg is not None and cg.paths_for(machine).exe:
                C.remove_here(gid, machine)
                report["removed"] += 1

    def solo_newer(name: str) -> bool:
        """The solo copy's file changed more recently (or only it changed)."""
        s_t, c_t, at = _mtime(root / name), _mtime(C.root / name), snap.get(name.split(".")[0], 0)
        if s_t == at:
            return False
        return c_t == at or s_t >= c_t
    sf, cf = S._folders_raw(), C._folders_raw()
    if sf != cf:
        base, rest = (sf, cf) if solo_newer("folders.json") else (cf, sf)
        merged = {**rest, **base}
        for v in merged.values():
            v["order"] = [renamed.get(x, x) for x in v["order"]]
        C._write(C.folders_file, json.dumps(merged, ensure_ascii=False, indent=2))
    so, co = S.library_order(), C.library_order()
    if so != co:
        first, second = (so, co) if solo_newer("order.json") else (co, so)
        first = [renamed.get(x, x) for x in first]
        C.set_library_order(first + [x for x in (renamed.get(y, y) for y in second) if x not in first])
    for fid in list(C._folders_raw()):
        C._drop_folder_if_empty(fid)
    import themes                                      # (saved themes: added / renamed / deleted while solo)
    names = snap.get("themes")
    try:
        themes.merge(str(root), cloud_root, names if isinstance(names, dict) else {})
    except (OSError, ValueError, TypeError, AttributeError):
        pass                                           # (a damaged saved-themes list: the library still goes back)
    return report
