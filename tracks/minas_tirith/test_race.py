"""Exercise the system STK binary against an isolated add-on installation of Minas Tirith."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

source = Path(__file__).resolve().parent / "export"


def install(base, force):
    destination = base / "minas_tirith"
    destination.mkdir(parents=True)
    for f in source.iterdir():
        if f.name != "graph.xml":
            if force and f.name == "quads.xml":
                (destination / f.name).write_text(f.read_text().replace('ai-ignore="yes"', ""))
            else:
                (destination / f.name).symlink_to(f)
    graph = ET.parse(source / "graph.xml")
    if force:
        # Force AI karts through all 4 shortcuts by removing the straight-ahead
        # main-loop edge at each branch split.
        root = graph.getroot()
        loop = root.find("edge-loop")
        end = int(loop.get("to"))
        splits = sorted(int(e.get("from")) for e in root.findall("edge")
                        if int(e.get("from")) <= end)
        assert len(splits) == 4, f"Expected 4 shortcut splits, got {len(splits)}: {splits}"
        root.remove(loop)
        start = 0
        for station in splits + [end]:
            ET.SubElement(root, "edge-line", {"from": str(start), "to": str(station)})
            start = station + 1
        ET.SubElement(root, "edge", {"from": str(end), "to": "0"})
    graph.write(destination / "graph.xml")


def race(force, opponents):
    with tempfile.TemporaryDirectory() as directory:
        data = Path(directory) / "data"
        install(data / "supertuxkart/addons/tracks", force)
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
            "--profile-laps=3",
            "-N",
            "--track=addon_minas_tirith",
            "--laps=3",
            "--ai=" + opponents,
            "--no-graphics",
        ]
        result = subprocess.run(
            command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=150
        )
        output = re.sub(r"\x1b\[[;0-9]*m", "", result.stdout)
        rows = re.findall(r"profile: (\S+) Skidding (.*)", output)
        assert result.returncode == 0 and len(rows) == 3, output[-2500:]
        for kart, line in rows:
            stats = line.split()
            print(
                "forced" if force else "normal",
                kart,
                f"{float(stats[2]) / 3:.2f} s/lap, {stats[7]} rescues",
                flush=True,
            )
            assert int(stats[7]) == 0, f"{kart} had {stats[7]} rescues!"
        for line in output.splitlines():
            if re.search(r"\[(warn|error)", line) and "RichPresence" not in line:
                print("STK_LOG:", line)


if __name__ == "__main__":
    for forced, opponents in [(False, "tux,gnu"), (True, "gnu,tux"), (False, "nolok,gnu")]:
        race(forced, opponents)
