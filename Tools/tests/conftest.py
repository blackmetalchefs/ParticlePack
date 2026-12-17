import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def exe():
    """Path of the built program under test (environment variable PARTICULA_EXE)."""
    path = os.environ.get("PARTICULA_EXE", "")
    if not path or not os.path.isfile(path):
        pytest.skip("PARTICULA_EXE is not set to a built Particula program")
    return path


@pytest.fixture
def legacy():
    """True when PARTICULA_EXE is a 1.3 build (set PARTICULA_LEGACY=1)."""
    return os.environ.get("PARTICULA_LEGACY", "") == "1"
