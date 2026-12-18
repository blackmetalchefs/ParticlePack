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


def no_window_reason():
    """Why a test that opens the program's window cannot run here, or None when it can.

    PARTICULA_NO_WINDOW=1 skips such tests anywhere (a headless runner, a remote session).
    On Linux a window needs DISPLAY (X11) or WAYLAND_DISPLAY."""
    if os.environ.get("PARTICULA_NO_WINDOW", "") == "1":
        return "PARTICULA_NO_WINDOW=1"
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY")
                                                 or os.environ.get("WAYLAND_DISPLAY")):
        return "no display (neither DISPLAY nor WAYLAND_DISPLAY is set)"
    return None


@pytest.fixture
def window():
    """Request this fixture in a test that runs the program with a window: it skips the test
    when no window can open (see no_window_reason)."""
    reason = no_window_reason()
    if reason:
        pytest.skip("needs a window: " + reason)
