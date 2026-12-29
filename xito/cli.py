"""The `xito` command. Python runs this file; the rest of the package is compiled by Codon."""
import argparse
import importlib.metadata
import importlib.util
import os
import pathlib
import platform
import subprocess
import sys
import tempfile

CODON = "0.20.9"  # scripts/setup.sh reads this too
BUILDS = {("Darwin", "arm64"): "darwin-arm64", ("Linux", "x86_64"): "linux-x86_64",
          ("Linux", "aarch64"): "linux-aarch64"}


def codon():
    """Returns the path of the pinned Codon, and downloads it the first time."""
    cache = pathlib.Path(os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache") / "xito"
    home = cache / f"codon-{CODON}"
    if not home.exists():
        system = platform.system(), platform.machine()
        if system not in BUILDS:
            sys.exit(f"Xito does not support {system[0]} on {system[1]}")
        print(f"Downloading Codon {CODON} to {home}", file=sys.stderr)
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            archive, out = f"{tmp}/codon.tar.gz", f"{tmp}/out"
            os.mkdir(out)
            subprocess.run(["curl", "-fsSL", "-o", archive, "https://github.com/exaloop/codon/releases/"
                            f"download/v{CODON}/codon-{BUILDS[system]}.tar.gz"], check=True)
            subprocess.run(["tar", "-xzf", archive, "-C", out, "--strip-components", "1"], check=True)
            os.rename(out, home)
    return home / "bin" / "codon"


def build(file, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        # Show Codon only Xito and the packages made for it, not the Python
        # packages installed next to them.
        os.symlink(pathlib.Path(__file__).resolve().parent, f"{tmp}/xito")
        for name in sorted({entry.value for entry in importlib.metadata.entry_points(group="xito.packages")}):
            os.symlink(importlib.util.find_spec(name).submodule_search_locations[0], f"{tmp}/{name}")
        path = os.pathsep.join(filter(None, [tmp, os.environ.get("CODON_PATH")]))
        return subprocess.run([codon(), "build", "-release", "-o", output, file],
                              env={**os.environ, "CODON_PATH": path}).returncode


def main():
    parser = argparse.ArgumentParser(prog="xito")
    command = parser.add_subparsers(dest="command", required=True).add_parser(
        "build", help="compile an app to a native program")
    command.add_argument("file", type=pathlib.Path, help="the app, for example app.py")
    command.add_argument("-o", "--output", type=pathlib.Path, help="default: build/ and the app's name")
    args = parser.parse_args()
    if not args.file.is_file():
        sys.exit(f"{args.file} does not exist")
    output = args.output or pathlib.Path("build") / args.file.stem
    try:
        code = build(args.file, output)
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"xito: {error}")
    if code == 0:
        print(f"Built {output}")
    sys.exit(code)
