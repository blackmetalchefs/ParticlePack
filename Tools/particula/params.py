"""Read, edit and write Particula parameter files (docs/FANG_LAB_SPEC.md, section 4).

A parameter file is `Key = Value` lines; lines starting with `-` and blank lines are comments.
The file's lines and their order are kept, so an edited file differs only where it was edited.
Lines are split on newline only (a carriage return before it is dropped), as the program does, so
a value holding another line-break character (form feed, U+2028, ...) survives a load and save.
Numbers are written as plain decimals, also numpy scalars (`0.1`, never `np.float64(0.1)`).
"""
from __future__ import annotations

import numbers
import os
from typing import Iterator

TEMPLATE = os.path.join(os.path.dirname(__file__), "templates", "base.txt")


class Params:
    def __init__(self, lines: list[str]):
        self.lines = lines

    # -- reading ---------------------------------------------------------
    @classmethod
    def load(cls, path: str) -> "Params":
        with open(path, encoding="utf-8-sig", newline="") as fh:
            return cls(split_lines(fh.read()))

    @classmethod
    def template(cls) -> "Params":
        """One cylinder, one bed, one sphere group; saves and exits by itself."""
        return cls.load(TEMPLATE)

    @staticmethod
    def _split(line: str) -> tuple[str, str] | None:
        if not line.strip() or line.lstrip().startswith("-") or "=" not in line:
            return None
        key, value = line.split("=", 1)
        return key.strip(), value.strip()

    def items(self) -> Iterator[tuple[int, str, str]]:
        """(line number from 1, key, value) for every setting line, in file order."""
        for n, line in enumerate(self.lines, 1):
            kv = self._split(line)
            if kv:
                yield n, kv[0], kv[1]

    def get(self, key: str, default: str | None = None) -> str | None:
        """The value the program uses. 1.3 reads the first occurrence of a key."""
        for _, k, v in self.items():
            if k == key:
                return v
        return default

    def duplicates(self) -> dict[str, list[int]]:
        """Keys that appear more than once, with their line numbers."""
        seen: dict[str, list[int]] = {}
        for n, k, _ in self.items():
            seen.setdefault(k, []).append(n)
        return {k: v for k, v in seen.items() if len(v) > 1}

    # -- editing ---------------------------------------------------------
    def set(self, key: str, value) -> "Params":
        """Set a key. Replaces every occurrence's value; appends the key when it is new."""
        text = _fmt(value)
        found = False
        for i, line in enumerate(self.lines):
            kv = self._split(line)
            if kv and kv[0] == key:
                self.lines[i] = f"{key} = {text}"
                found = True
        if not found:
            self.lines.append(f"{key} = {text}")
        return self

    def update(self, values: dict) -> "Params":
        for k, v in values.items():
            self.set(k, v)
        return self

    def remove(self, key: str) -> "Params":
        self.lines = [ln for ln in self.lines if not ((kv := self._split(ln)) and kv[0] == key)]
        return self

    # -- writing ---------------------------------------------------------
    def text(self) -> str:
        return "\n".join(self.lines) + "\n"

    def save(self, path: str) -> str:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(self.text())
        return path


def split_lines(text: str) -> list[str]:
    """Lines of `text` split on newline only, a trailing carriage return removed from each (the
    program's rule). A final newline does not start an extra line."""
    if text == "":
        return []
    if text.endswith("\n"):
        text = text[:-1]
    return [ln[:-1] if ln.endswith("\r") else ln for ln in text.split("\n")]


def _is_bool(value) -> bool:
    # bool, numpy.bool_ (not a numbers.Number), or a 0-d array of booleans
    return isinstance(value, bool) or getattr(getattr(value, "dtype", None), "kind", None) == "b"


def fmt_number(value) -> str:
    """A number as the program reads it: `True`/`False` for booleans, a plain integer for
    integers, `repr(float(x))` for other reals. Subclasses (numpy scalars) are converted first,
    so their own repr (`np.float64(0.1)`) never reaches a file."""
    if _is_bool(value):
        return "True" if bool(value) else "False"
    if isinstance(value, numbers.Integral):
        return str(int(value))
    if isinstance(value, numbers.Real):
        return repr(float(value))
    raise TypeError(f"not a number: {value!r}")


def _fmt(value) -> str:
    if _is_bool(value) or isinstance(value, numbers.Real):
        return fmt_number(value)
    if hasattr(value, "tolist") and not isinstance(value, (str, bytes)):
        value = value.tolist()          # numpy array
        if not isinstance(value, list):
            return _fmt(value)
    if isinstance(value, (list, tuple)):
        return "[" + " ".join(_fmt(v) for v in value) + "]"
    return str(value)
