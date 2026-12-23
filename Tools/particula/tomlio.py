"""Reading TOML (powder cards and library entries) and writing the few values the tools write.

TOML is read with the standard library's tomllib (Python 3.11 and newer); on Python 3.9 and 3.10
the `tomli` package (the same parser, listed in requirements.txt for those versions) is used.
"""
from __future__ import annotations

import math
import re

try:
    import tomllib as _toml
except ModuleNotFoundError:          # Python < 3.11
    try:
        import tomli as _toml
    except ModuleNotFoundError:      # pragma: no cover - depends on the installation
        _toml = None


class TomlError(ValueError):
    pass


def loads_toml(text: str, where: str = "<text>") -> dict:
    if _toml is None:
        raise TomlError("reading TOML on Python before 3.11 needs the 'tomli' package "
                        "(python -m pip install -r Tools/requirements.txt)")
    try:
        return _toml.loads(text)
    except _toml.TOMLDecodeError as exc:
        raise TomlError(f"{where}: not valid TOML: {exc}") from None
    except RecursionError:
        raise TomlError(f"{where}: not valid TOML: values nested too deeply") from None


def load_toml(path: str) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as fh:
            text = fh.read()
    except OSError as exc:
        raise TomlError(f"{path}: cannot open ({exc.strerror or exc})") from None
    except UnicodeDecodeError as exc:
        raise TomlError(f"{path}: not UTF-8 text (byte {exc.start + 1} of the file); save it as UTF-8") from None
    return loads_toml(text, path)


_PLAIN = re.compile(r"[A-Za-z0-9 ._()%/+-]{1,40}")


def shown(v) -> str:
    """A value from a file, for an error message: a number, true/false, or a short plain text (at
    most 40 letters, digits, spaces and . _ ( ) % / + -) is shown; anything else is described but
    not shown, so a message never repeats a file's content."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return repr(v) if _PLAIN.fullmatch(v) else f"a text of {len(v)} characters (not shown)"
    return f"a {type(v).__name__} (not shown)"


def dumps_value(v) -> str:
    """A TOML value for a str, bool, int, float, list of those, or a flat dict (inline table)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ValueError(f"cannot write {v!r} to TOML")
        return repr(v)
    if isinstance(v, str):
        esc = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}
        out = "".join(esc.get(ch, ch) if (ch in esc or not (ord(ch) < 32 or ord(ch) == 0x7f))
                      else f"\\u{ord(ch):04x}" for ch in v)
        return f'"{out}"'
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(dumps_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{dumps_key(k)} = {dumps_value(x)}" for k, x in v.items()) + "}"
    raise TypeError(f"cannot write {type(v).__name__} to TOML")


def dumps_key(k: str) -> str:
    import re
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else dumps_value(k)
