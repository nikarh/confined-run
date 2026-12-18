"""Loads the programs of src/ as modules: they are single files without a .py suffix."""

import importlib.machinery
import importlib.util
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
EXAMPLES = ROOT / "examples"


def load(name, file):
    loader = importlib.machinery.SourceFileLoader(name, str(SRC / file))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


server = load("confined_run_server", "server")
client = load("confined_run_client", "confined-run")


def write_config(directory, text):
    path = os.path.join(directory, "programs.toml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class TempDir:
    """A temporary folder for a test case, removed afterwards."""

    def setUp(self):  # pylint: disable=invalid-name
        self._tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.tmp = self._tmp.name
        super().setUp()

    def tearDown(self):  # pylint: disable=invalid-name
        super().tearDown()
        self._tmp.cleanup()
