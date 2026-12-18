"""Exercise the system STK binary against an isolated add-on installation of Moria."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

source = Path(__file__).resolve().parent / "export"


def install(base):
    destination = base / "moria"
    destination.mkdir(parents=True)
    for f in source.iterdir():
        (destination / f.name).symlink_to(f)


def race(opponents, laps=3):
    with tempfile.TemporaryDirectory() as directory:
        data = Path(directory) / "data"
        install(data / "supertuxkart/addons/tracks")
        env = dict(
            os.environ,
            ALSOFT_DRIVERS="null",
            HOME=directory,
            XDG_DATA_HOME=str(data),
            XDG_CONFIG_HOME=directory + "/config",
            XDG_CACHE_HOME=directory + "/cache",
        )
        command = [
            "/usr/bin/supertuxkart",
            "--difficulty=2",
            f"--profile-laps={laps}",
            "-N",
            "--track=addon_moria",
            f"--laps={laps}",
            "--ai=" + opponents,
            "--no-graphics",
        ]
        # Clean environment to avoid Vibe sandbox libstdc++ issues
        clean_env = {
            "HOME": env["HOME"],
            "PATH": "/usr/bin:/bin",
            "XDG_DATA_HOME": env["XDG_DATA_HOME"],
            "XDG_CONFIG_HOME": env["XDG_CONFIG_HOME"],
            "XDG_CACHE_HOME": env["XDG_CACHE_HOME"],
            "ALSOFT_DRIVERS": "null",
        }
        result = subprocess.run(command, env=clean_env, capture_output=True, text=True, timeout=120)
        output = result.stdout + result.stderr
        # Extract lap times and rescue counts
        laps_time = re.findall(r"(\d+\.\d+)\s*$", output, re.MULTILINE)
        rescues = len(re.findall(r"[Rr]escue", output))
        warnings = [l for l in output.splitlines() if "warn" in l.lower() and "track" in l.lower()]
        errors = [l for l in output.splitlines() if "error" in l.lower() and "XDG" not in l and "ALSOFT" not in l and "PipeWire" not in l]
        print(f"  opponents={opponents}: rc={result.returncode}, rescues={rescues}")
        for w in warnings[:5]:
            print(f"    WARN: {w.strip()}")
        for e in errors[:5]:
            print(f"    ERR: {e.strip()}")
        # Print last 20 lines for lap times
        lines = output.strip().splitlines()
        for line in lines[-15:]:
            if line.strip():
                print(f"    {line.strip()}")
        return result.returncode == 0


if __name__ == "__main__":
    opponents = sys.argv[1] if len(sys.argv) > 1 else "tux,gnu"
    ok = race(opponents)
    sys.exit(0 if ok else 1)
