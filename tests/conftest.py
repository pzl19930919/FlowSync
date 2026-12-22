import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.sftp_test_server import LocalSFTPServer  # noqa: E402


@pytest.fixture()
def sftp_server(tmp_path):
    root = tmp_path / "remote"
    root.mkdir()
    server = LocalSFTPServer(str(root)).start()
    yield server
    server.stop()
