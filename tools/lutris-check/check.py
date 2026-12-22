#!/usr/bin/env python3
"""Does ReyOS Games still work with the installed Lutris?

pc_games.py uses Lutris's own Python code, which can change in any release
(0.5.23 did, and every PC game failed to add). This adds, sets up, "starts"
and removes a made-up game, all in a temporary home, and never runs a real
game. Exit 0: works. 1: something ReyOS needs from Lutris changed.

Usage: python3 check.py   (needs lutris; xvfb-run and dbus-run-session)"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path(tempfile.mkdtemp(prefix="lutris-check-"))
os.environ["HOME"] = str(HOME)
for var in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
    os.environ.pop(var, None)
sys.dont_write_bytecode = True
CC = Path(__file__).resolve().parents[2] / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
sys.path.insert(0, str(CC))
import pc_games as pc  # noqa: E402

NAME = "ReyOS Check Game"
OPTIONS = {"gamemode": True, "mangohud": False, "nvidia": True}
# A laptop with two cards (instead of the test machine's own): Lutris's own code
# reads these instead of the kernel's files, with ReyOS's helper on top.
CARDS = {"card8": "i915", "card9": "nvidia"}
WITH_CARDS = f"""
import builtins, io, os, re, runpy, sys
CARDS = {CARDS!r}
NVIDIA = "/proc/driver/nvidia/version"
real_open, real_listdir, real_exists = builtins.open, os.listdir, os.path.exists
def fake_open(file, *args, **kwargs):
    m = re.fullmatch(r"/sys/class/drm/(card\\d+)/device/uevent", str(file))
    if m and m[1] in CARDS:
        return io.StringIO(f"DRIVER={{CARDS[m[1]]}}\\nPCI_ID=10DE:134D\\nPCI_SUBSYS_ID=17AA:505E\\nPCI_SLOT_NAME=0000:01:00.0\\n")
    if str(file) == NVIDIA:
        return io.StringIO("NVRM version: NVIDIA UNIX x86_64 Kernel Module  580.178.04  Tue Jul  7 12:38:21 UTC 2026\\n")
    return real_open(file, *args, **kwargs)
builtins.open = fake_open
os.path.exists = lambda path: str(path).rstrip("/") in ("/sys/class/drm", NVIDIA) or real_exists(path)
os.listdir = lambda path=".": list(CARDS) if str(path).rstrip("/") == "/sys/class/drm" else real_listdir(path)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
# Those cards' "glxinfo -B" too: Lutris reads it, and the test machine's own
# answer can be missing or incomplete.
GLXINFO = """name of display: :0
display: :0  screen: 0
direct rendering: Yes
Extended renderer info (GLX_MESA_query_renderer):
    Vendor: Intel (0x8086)
    Device: Mesa Intel(R) HD Graphics 630 (KBL GT2) (0x591b)
    Version: 26.3.1
OpenGL vendor string: Intel
OpenGL renderer string: Mesa Intel(R) HD Graphics 630 (KBL GT2)
OpenGL core profile version string: 4.6 (Core Profile) Mesa 26.3.1
"""
TOOLS = HOME / "tools"
TOOLS.mkdir()
(TOOLS / "glxinfo").write_text(f"#!/bin/sh\ncat <<'END'\n{GLXINFO}END\n")
(TOOLS / "glxinfo").chmod(0o755)
os.environ["PATH"] = f"{TOOLS}:{os.environ['PATH']}"
failed = []


def step(title):
    def run(func):
        try:
            func()
            print(f"ok    {title}")
        except Exception as e:
            failed.append(title)
            print(f"FAIL  {title}: {type(e).__name__}: {e}")
    return run


def helper(*args, env=None):
    """pc_games.py as ReyOS runs it: its own process with Lutris's code."""
    out = subprocess.run([sys.executable, "-I", "-B", "-c", WITH_CARDS, str(pc.HELPER), *args],
                         capture_output=True, text=True, timeout=120, env=env)
    if out.returncode != 0:
        raise RuntimeError((out.stderr.strip().splitlines() or ["no error text"])[-1])
    if "graphics cards not read" in out.stderr:
        print(out.stderr.strip())
        raise RuntimeError(next(line for line in out.stderr.splitlines() if "graphics cards not read" in line))
    return out.stdout.strip()


def same(got, want):
    if got != want:
        raise AssertionError(f"got {got!r}, expected {want!r}")


def config():
    import yaml
    files = list((HOME / ".local/share/lutris/games").glob("*.yml"))
    same(len(files), 1)
    return yaml.safe_load(files[0].read_text())


GAME = HOME / "game"
GAME.mkdir()
EXE = GAME / "game.exe"
EXE.write_bytes(b"MZ")
(GAME / "dinput8.dll").touch()


@step("Settings for every game (GameMode, overlay, graphics card)")
def _():
    import yaml
    helper("defaults", json.dumps(OPTIONS))
    files = [f for f in (HOME / ".local/share/lutris/system.yml", HOME / ".config/lutris/system.yml") if f.is_file()]
    same(len(files), 1)
    same(yaml.safe_load(files[0].read_text())["system"], {"gamemode": True, "mangohud": False, "gpu": "card9"})


@step("Add a game")
def _():
    out = json.loads(helper("add", NAME, str(EXE), str(HOME / "prefix"), str(GAME), json.dumps(OPTIONS)))
    same(out["slug"], "reyos-check-game")
    same(str(out["id"]), str(pc.list_games()[0]["id"]))  # ReyOS starts the game by this number


@step("The game's settings file")
def _():
    c = config()
    same(c["game"]["exe"], str(EXE))
    same(c["game"]["prefix"], str(HOME / "prefix"))
    same(c["system"], {"gamemode": True, "mangohud": False, "gpu": "card9"})
    same(c["wine"]["overrides"], {"dinput8": "n,b"})


@step("ReyOS Games lists it")
def _():
    same([(g["name"], g["runner"]) for g in pc.list_games()], [(NAME, "wine")])
    same(pc.game_exe(pc.list_games()[0]["id"]), str(EXE))


@step("Lutris itself lists it")
def _():
    out = subprocess.run(["dbus-run-session", "xvfb-run", "-a", "lutris", "--list-games", "--installed", "--json"],
                         capture_output=True, text=True, timeout=180)
    start = out.stdout.find("[")
    if out.returncode != 0 or start < 0:
        raise RuntimeError((out.stderr.strip().splitlines() or ["no output"])[-1])
    games = json.JSONDecoder().raw_decode(out.stdout[start:])[0]
    same([(g["name"], g["runner"]) for g in games], [(NAME, "wine")])


@step("Settings before a start, and the start command")
def _():
    # A stand-in "lutris" program: the start stops there.
    fake = HOME / "bin"
    fake.mkdir()
    (fake / "lutris").write_text('#!/bin/sh\necho "$@"\n')
    (fake / "lutris").chmod(0o755)
    game_id = str(pc.list_games()[0]["id"])
    out = helper("launch", game_id, json.dumps(dict(OPTIONS, nvidia=False, mangohud=True)),
                 env=dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}"))
    same(out.splitlines()[-1], f"lutris:rungameid/{game_id}")
    same(config()["system"], {"gamemode": True, "mangohud": True})


@step("Lutris still knows that start command")
def _():
    code = "from lutris.api import parse_installer_url as p; d = p('lutris:rungameid/7'); print(d['action'], d['game_slug'])"
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    same(out.stdout.split() or out.stderr.strip().splitlines()[-1:], ["rungameid", "7"])
    # Any word parses, so also look for the part of Lutris that acts on it.
    code = "import importlib.util as u; print(u.find_spec('lutris').submodule_search_locations[0])"
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60, check=True)
    if '"rungameid"' not in (Path(out.stdout.strip()) / "gui/application.py").read_text():
        raise RuntimeError("gui/application.py no longer handles rungameid")


@step("The icon reader")
def _():
    subprocess.run([sys.executable, "-I", "-c", "from lutris.util.wine.extract_icon import IconExtractor as I; "
                    "I.get_best_icon"], check=True, capture_output=True, timeout=60)


@step("Remove the game")
def _():
    helper("remove", str(pc.list_games()[0]["id"]))
    same(pc.list_games(), [])
    same(list((HOME / ".local/share/lutris/games").glob("*.yml")), [])


# The website, not the program: only a note, never a failure.
try:
    match = pc.lutris_match("Assassin's Creed 2")
    print(f"note  lutris.net's name for Assassin's Creed 2: {(match or {}).get('name')}")
except Exception as e:
    print(f"note  lutris.net wasn't checked: {e}")

shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{len(failed)} failed: {'; '.join(failed)}" if failed else "\nReyOS Games works with this Lutris.")
sys.exit(1 if failed else 0)
