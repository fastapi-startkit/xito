"""The `xito` command, which Python runs. Codon compiles the packages next to it."""
import argparse
import importlib.util
import os
import pathlib
import platform
import subprocess
import sys
import tempfile
from importlib.metadata import entry_points

CODON = "0.20.9"  # scripts/setup.sh reads this too
BUILDS = {("Darwin", "arm64"): "darwin-arm64", ("Linux", "x86_64"): "linux-x86_64",
          ("Linux", "aarch64"): "linux-aarch64"}


class BuildError(Exception):
    """Stops a build. Its message is shown as it is."""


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


def _problem(name, stdlib):
    """Returns why Codon cannot be shown this module, or None."""
    if not name.isidentifier():
        return f"'{name}' is not the name of a top-level module"
    if name == "xito" or (stdlib / name).exists() or (stdlib / f"{name}.codon").exists():
        return f"its module '{name}' would hide the one in Xito or Codon"
    try:
        spec = importlib.util.find_spec(name)
    except ValueError:  # such as __main__
        spec = None
    if spec is None:
        return f"its module '{name}' is not installed"
    if spec.submodule_search_locations is None:
        return f"its module '{name}' is a file, not a directory"
    if len(spec.submodule_search_locations) != 1:
        return f"its module '{name}' is in more than one directory"


def packages(stdlib):
    """Returns the directory of each installed package made for Xito, by module name.

    Skips those it cannot use, because the app may not need them.
    """
    found = {}
    for entry in entry_points(group="xito.packages"):
        name = entry.value.partition(":")[0].strip()
        if problem := _problem(name, stdlib):
            print(f"xito: skipped the package {entry.dist.name}: {problem}", file=sys.stderr)
        else:
            found[name] = importlib.util.find_spec(name).submodule_search_locations[0]
    return found


def link(library, name, source):
    """Lets Codon import the files of the directory `source` as the package `name`."""
    source = pathlib.Path(source).resolve()
    for file in source.rglob("*"):
        target = library / name / file.relative_to(source)
        if file.suffix == ".py":
            # Codon finds only files with its own suffix in this directory.
            target = target.with_suffix(".codon")
            if file.with_suffix(".codon").exists():
                continue
        if file.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(file)


def _library(tmp):
    """Fills and returns the one directory that Codon imports from. It shows Codon only Xito
    and the packages made for it, not the Python packages installed next to them."""
    library = pathlib.Path(tmp, "lib")
    library.mkdir()
    link(library, "xito", pathlib.Path(__file__).resolve().parent.parent / "xito")
    for name, directory in packages(codon().parent.parent / "lib" / "codon" / "stdlib").items():
        link(library, name, directory)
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


def _prepare(entry, file, tmp, library):
    """Runs a package's entry point. build() describes the result."""
    try:
        return entry.load()(file, tmp, library)
    except BuildError:
        raise
    except Exception as error:
        raise BuildError(f"xito: the build plugin '{entry.name}' of the package {entry.dist.name} failed: "
                         f"{type(error).__name__}: {error}") from error


def build(file, output, release=True):
    """Compiles an app and returns Codon's exit code.

    An installed package can change the app first, with an entry point in the group
    "xito.build". It is called with the app's file, a directory for its own files, and the
    directory that Codon imports from. It returns None if the app does not concern it, else
    the file to compile and pairs of a changed file and the name to show for it in errors.
    If several are installed, the first that does not return None is used."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp).resolve()
        library = _library(tmp)
        for entry in entry_points(group="xito.build"):
            changed = _prepare(entry, file, tmp, library)
            if changed is not None:
                return _compile(changed[0], output, release, library, changed[1])
        return _compile(file, output, release, library)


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
        sys.exit(str(error))
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"xito: {error}")
    if code == 0:
        print(f"Built {output}")
    sys.exit(code)
