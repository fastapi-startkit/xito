"""Tests how `xito build` finds installed packages made for Xito. Run by scripts/test.sh."""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from xito_cli import CODON


class Packages(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        cache = self.tmp / "cache" / "xito"
        cache.mkdir(parents=True)
        (cache / f"codon-{CODON}").symlink_to(ROOT / ".codon")  # instead of a download
        self.sites = []

    def install(self, dist, value, files=(), site="site"):
        site = self.tmp / site
        if site not in self.sites:
            self.sites.append(site)
        info = site / f"{dist.replace('-', '_')}-0.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {dist}\nVersion: 0\n")
        (info / "entry_points.txt").write_text(f"[xito.packages]\n{dist} = {value}\n")
        self.write(site, files)

    def write(self, site, files):
        for name, source in dict(files).items():
            path = site / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)

    def build(self, source):
        """Builds and runs an app. Returns its output and what the build wrote to stderr."""
        app, output = self.tmp / "app.py", self.tmp / "app"
        app.write_text(source)
        path = os.pathsep.join(map(str, [ROOT, *self.sites]))
        built = subprocess.run([sys.executable, "-c", "from xito_cli import main; main()", "build", app, "-o", output],
                               env={**os.environ, "PYTHONPATH": path, "XDG_CACHE_HOME": str(self.tmp / "cache")},
                               capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        return subprocess.run([output], capture_output=True, text=True, check=True).stdout, built.stderr

    def test_installed_package_is_found(self):
        self.install("foo", "foo", {"foo/__init__.codon": "from .words import word\n",
                                    "foo/words.codon": "word = 'hello'\n"})
        self.assertEqual(self.build("import foo\nprint(foo.word)\n"), ("hello\n", ""))

    def test_python_files_are_found_and_codon_files_win(self):
        self.install("foo", "foo", {"foo/__init__.py": "from .both import word\nfrom .sub.words import other\n",
                                    "foo/both.py": "word = 'python'\n", "foo/both.codon": "word = 'codon'\n",
                                    "foo/sub/__init__.py": "", "foo/sub/words.py": "other = 'nested'\n"})
        self.assertEqual(self.build("import foo\nprint(foo.word, foo.other)\n"), ("codon nested\n", ""))

    def test_bad_packages_are_skipped_with_a_warning(self):
        ran = self.tmp / "ran"
        self.install("gone", "gonepkg")
        self.install("single", "single", {"single.py": ""})
        self.install("dotted", "parent.child", {"parent/__init__.py": f"open({str(ran)!r}, 'w')",
                                                "parent/child/__init__.py": ""})
        self.install("empty", "")
        self.install("main", "__main__")
        self.install("fake-xito", "xito")
        self.install("fake-json", "json")
        self.install("fake-os", "os")
        self.install("spread", "spread", {"spread/a.codon": ""})
        self.write(self.tmp / "other", {"spread/b.codon": ""})
        self.sites.append(self.tmp / "other")
        self.install("good", "good:anything", {"good/__init__.codon": "word = 'still works'\n"})
        output, errors = self.build("import good\nprint(good.word)\n")
        self.assertEqual(output, "still works\n")
        self.assertFalse(ran.exists(), "ran a package's Python code")
        self.assertEqual(sorted(errors.splitlines()), sorted([
            "xito: skipped the package gone: its module 'gonepkg' is not installed",
            "xito: skipped the package single: its module 'single' is a file, not a directory",
            "xito: skipped the package dotted: 'parent.child' is not the name of a top-level module",
            "xito: skipped the package empty: '' is not the name of a top-level module",
            "xito: skipped the package main: its module '__main__' is not installed",
            "xito: skipped the package fake-xito: its module 'xito' would hide the one in Xito or Codon",
            "xito: skipped the package fake-json: its module 'json' would hide the one in Xito or Codon",
            "xito: skipped the package fake-os: its module 'os' would hide the one in Xito or Codon",
            "xito: skipped the package spread: its module 'spread' is in more than one directory",
        ]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
