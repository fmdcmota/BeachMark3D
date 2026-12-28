"""Puts a copy of the reference of the checks into the package, for the help inside the program."""

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class _BuildWithChecks(build_py):
    def run(self):
        super().run()
        doc = Path("docs/CHECKS.md")
        if doc.is_file() and not self.editable_mode:
            self.copy_file(doc, str(Path(self.build_lib, "beachmark3d", "data", doc.name)))


setup(cmdclass={"build_py": _BuildWithChecks})
