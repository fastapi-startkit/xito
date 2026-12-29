"""Tests the `xito` command, and the hook that lets a package change an app before it is compiled."""
import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

PLUGIN = """
    from xito_cli import BuildError, link

    def prepare(file, tmp, library):
        text = file.read_text()
        if "plugged" not in text:
            return None
        if "refuse" in text:
            raise BuildError("app.py:1: error: refused")
        link(library, "plugged", file.parent / "package")
        copy = tmp / "copy.py"
        copy.write_text(text.replace("BEFORE", "'after'"))
        return copy, [(copy, "app.py")]
"""


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name).resolve()

    def write(self, files):
        for name, text in files.items():
            (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / name).write_text(textwrap.dedent(text))

    def install_plugin(self):
        self.write({"plugin.py": PLUGIN, "package/__init__.py": "word = 'package'\n",
                    "plugin-1.dist-info/METADATA": "Metadata-Version: 2.1\nName: plugin\nVersion: 1\n",
                    "plugin-1.dist-info/entry_points.txt": "[xito.build]\nplugin = plugin:prepare\n"})

    def xito(self, *args):
        return subprocess.run([sys.executable, "-m", "xito_cli", *args], cwd=self.dir, text=True, capture_output=True,
                              env=os.environ | {"PYTHONPATH": f"{ROOT}{os.pathsep}{self.dir}"})

    def output(self):
        done = self.xito("build", "app.py")
        self.assertEqual(done.returncode, 0, done.stderr)
        return subprocess.run([self.dir / "build/app"], capture_output=True, text=True).stdout

    def test_builds_an_app(self):
        self.write({"app.py": "from xito import Xito\napp = Xito()\nprint('built')\n"})
        self.assertEqual(self.output(), "built\n")

    def test_apps_may_have_syntax_of_codon_alone(self):
        self.install_plugin()
        self.write({"app.py": "from C import getpid() -> i32\nimport local\nprint(getpid() > 0, local.one())\n",
                    "local.py": "from C import getppid() -> i32\ndef one():\n    return int(getppid() > 0)\n"})
        self.assertEqual(self.output(), "True 1\n")

    def test_check_makes_no_program(self):
        self.write({"app.py": "print(1)\n"})
        self.assertEqual(self.xito("check", "app.py").returncode, 0)
        self.assertFalse((self.dir / "build").exists())
        self.write({"app.py": "print(missing)\n"})
        self.assertNotEqual(self.xito("check", "app.py").returncode, 0)

    def test_a_plugin_changes_the_app(self):
        self.install_plugin()
        self.write({"app.py": "from plugged import word\nprint(word, BEFORE)\n"})
        self.assertEqual(self.output(), "package after\n")

    def test_a_plugin_leaves_other_apps_alone(self):
        self.install_plugin()
        self.write({"app.py": "print('same')\n"})
        self.assertEqual(self.output(), "same\n")

    def test_errors_in_a_changed_app_name_the_original_file(self):
        self.install_plugin()
        self.write({"app.py": "import plugged\nprint(missing)\n"})
        done = self.xito("check", "app.py")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("app.py:2", done.stderr)
        self.assertNotIn("copy.py", done.stderr)

    def test_a_plugin_can_stop_the_build(self):
        self.install_plugin()
        self.write({"app.py": "# plugged refuse\n"})
        done = self.xito("build", "app.py")
        self.assertEqual((done.returncode, done.stderr), (1, "app.py:1: error: refused\n"))

    def test_a_broken_plugin_stops_the_build_with_its_name(self):
        self.write({"app.py": "print(1)\n", "raises.py": "def prepare(file, tmp, library):\n    raise KeyError('x')\n",
                    "gone-1.dist-info/METADATA": "Metadata-Version: 2.1\nName: gone\nVersion: 1\n"})
        for value, reason in (("gonepkg:prepare", "No module named 'gonepkg'"), ("raises:prepare", "KeyError: 'x'")):
            with self.subTest(value):
                self.write({"gone-1.dist-info/entry_points.txt": f"[xito.build]\nhook = {value}\n"})
                done = self.xito("check", "app.py")
                self.assertEqual(done.returncode, 1)
                self.assertRegex(done.stderr, r"\Axito: the build plugin 'hook' of the package gone failed: .*\n\Z")
                self.assertIn(reason, done.stderr)


if __name__ == "__main__":
    unittest.main()
