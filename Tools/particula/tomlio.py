"""Reading TOML (powder cards and library entries) and writing the few values the tools write.

TOML is read with the standard library's tomllib (Python 3.11 and newer); on Python 3.9 and 3.10
the `tomli` package (the same parser, listed in requirements.txt for those versions) is used.
"""
from __future__ import annotations

import math
import numbers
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
        # the parser quotes key and table names: cut them like any text from the file
        msg = re.sub(r"'([^']*)'", lambda m: repr(cut(m.group(1))), str(exc))
        raise TomlError(f"{where}: not valid TOML: {msg}") from None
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


SHOW_CHARS = 40          # text from a file is shown at most this long (the same rule as importers)


def cut(text) -> str:
    """Text from a file as a message shows it: printable characters only, runs of whitespace made
    one space, at most SHOW_CHARS characters (cut with '...')."""
    t = " ".join("".join(ch if ch.isprintable() else " " for ch in str(text)).split())
    return t if len(t) <= SHOW_CHARS else t[:SHOW_CHARS - 3] + "..."


def shown(v) -> str:
    """A value from a file, for an error message: numbers and true/false as they are, text cut to
    SHOW_CHARS printable characters (cut()), anything else by its kind."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, numbers.Integral):
        return str(int(v))
    if isinstance(v, numbers.Real):
        return repr(float(v))        # float() first: a numpy 2 scalar's repr is np.float64(...)
    if isinstance(v, str):
        return repr(cut(v))
    return f"a {type(v).__name__} (not shown)"


def dumps_value(v) -> str:
    """A TOML value for a str, bool, int, float, list of those, or a flat dict (inline table)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, numbers.Integral):          # numpy integers too
        return str(int(v))
    if isinstance(v, numbers.Real):              # float() first: a numpy 2 scalar's repr is np.float64(...)
        if not math.isfinite(v):
            raise ValueError(f"cannot write {float(v)!r} to TOML")
        return repr(float(v))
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
