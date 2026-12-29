"""The `xito` command, which Python runs. Codon compiles the packages next to it."""
import argparse
import os
import pathlib
import platform
import subprocess
import sys
import tempfile

from .rewrite import App, BuildError, rewrite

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


def _library(tmp):
    """Fills and returns the one directory that Codon imports from. It shows Codon only
    Xito, not the Python packages installed next to it."""
    library = pathlib.Path(tmp, "lib")
    library.mkdir()
    packages = pathlib.Path(__file__).resolve().parent.parent
    for name, source in (("xito", packages / "xito"), ("xitoapi", packages / "xitoapi" / "compiled")):
        for file in source.rglob("*.py"):
            # Codon finds only files with its own suffix in this directory.
            link = library / name / file.relative_to(source).with_suffix(".codon")
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(file)
    for entry in os.environ.get("CODON_PATH", "").split(os.pathsep):
        for item in pathlib.Path(entry).resolve().iterdir() if entry and os.path.isdir(entry) else ():
            if not os.path.lexists(library / item.name):
                (library / item.name).symlink_to(item)
    return library


def _compile(file, output, release, library, names=()):
    """Runs Codon, and shows the original file in place of each rewritten one."""
    command = [codon(), "build", *(["-release"] if release else []), "-o", output, file]
    done = subprocess.run(command, env={**os.environ, "CODON_PATH": str(library)}, stderr=subprocess.PIPE)
    errors = done.stderr.decode(errors="replace")
    for path, shown in names:
        errors = errors.replace(str(path), str(shown))
    sys.stderr.write(errors)
    return done.returncode


def build(file, output, release=True):
    """Compiles an app and returns Codon's exit code."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp).resolve()
        library = _library(tmp)
        app = App(file)
        if not app.uses_xitoapi:
            return _compile(file, output, release, library)
        (library / "xito_build_required.codon").touch()
        names = []
        for path, source in rewrite(app).items():
            copy = tmp / "app" / path.relative_to(app.root)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(source.encode())
            names.append((copy, app.modules[path].name))
        return _compile(tmp / "app" / app.file.name, output, release, library, names)


def main():
    parser = argparse.ArgumentParser(prog="xito")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("build", "compile an app to a native program"),
                       ("check", "report what would stop a build, without making the program")):
        command = commands.add_parser(name, help=text)
        command.add_argument("file", type=pathlib.Path, help="the app, for example app.py")
        if name == "build":
            command.add_argument("-o", "--output", type=pathlib.Path, help="default: build/ and the app's name")
    args = parser.parse_args()
    if not args.file.is_file():
        sys.exit(f"{args.file} does not exist")
    try:
        if args.command == "check":
            with tempfile.TemporaryDirectory() as tmp:
                sys.exit(build(args.file, pathlib.Path(tmp, "app"), release=False))
        output = args.output or pathlib.Path("build") / args.file.stem
        code = build(args.file, output)
    except BuildError as error:
        sys.exit(f"{error}")
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"xito: {error}")
    if code == 0:
        print(f"Built {output}")
    sys.exit(code)
