"""Read, edit and write Particula parameter files (docs/FANG_LAB_SPEC.md, section 4).

A parameter file is `Key = Value` lines; lines starting with `-` and blank lines are comments.
The file's lines and their order are kept, so an edited file differs only where it was edited.
"""
from __future__ import annotations

import os
from typing import Iterator

TEMPLATE = os.path.join(os.path.dirname(__file__), "templates", "base.txt")


class Params:
    def __init__(self, lines: list[str]):
        self.lines = lines

    # -- reading ---------------------------------------------------------
    @classmethod
    def load(cls, path: str) -> "Params":
        with open(path, encoding="utf-8-sig") as fh:
            return cls(fh.read().splitlines())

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


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, tuple)):
        return "[" + " ".join(_fmt(v) for v in value) + "]"
    if isinstance(value, float):
        return repr(value)
    return str(value)
