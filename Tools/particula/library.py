"""A powder library: a folder where each powder is stored once (docs/FANG_LAB_SPEC.md, 9.4).

    from particula import library
    lib = library.Library("B:/lab/powders")
    lib.add("ti-coarse-a", "sample-a.dat", material="CP-Ti", density_g_cm3=4.51,
            density_source="handbook", size_source="laser, sample A")       # one call
    lib.names()                       # sorted names
    p = lib.get("ti-coarse-a")        # Powder(name, material, density_g_cm3, size: SizeData, ...)
    problems = lib.check()            # [] when every entry is valid

    python -m particula library add sample-a.dat --library powders --name ti-coarse-a \\
        --material CP-Ti --density 4.51 --density-source handbook

Layout: one TOML file per powder, `<name>.toml`, and the instrument file beside it, copied in by
`add` as `<name>.<original extension>` (with the files WingSALD keeps beside a `.dat` or `.csv`,
the `.ocf` that holds the basis). A powder file holds:

    name = "ti-coarse-a"               # lower-case letters, digits, '-', '_' and '.'; unique
    material = "CP-Ti grade 2"
    density_g_cm3 = 4.51               # true (skeletal) density of the material
    density_source = "handbook"        # where the density comes from (pycnometer, handbook ...)
    size_source = "laser diffraction, sample A"
    date = "2025-03-10"                # date of the size measurement (YYYY-MM-DD)
    size_file = "ti-coarse-a.dat"      # the size data, beside this file ...
    format = "sald_dat"                # ... read with this importer (importers.FORMATS)
    sha256 = "..."                     # of size_file when it was added: a changed file is an error
    # import options, when the file needs them: basis, columns, sizes, edge_side, sheet, column,
    # unit_um, mesh, pan_lower_um, weight_column
    notes = "free text"
    # grain shape (optional; a card's powder can override it as a whole): spec 9.3 and card.py
    shape = "polyhedron"                       # "sphere" (default), "polyhedron" or "clump"
    shape_settings = { Corners = 12, Elongation = 1.4 }
    # or shape_file = "<points or spheres file beside this one>"
    # or shape_from = { aspect = 1.4, circularity = 0.8 }   (statistics of SEM outlines)

or, instead of size_file, the size data in the file itself:

    [size]
    diameters_um = [41.2, 38.0, 44.7]          # measured diameters, or
    # lower_um = [...], upper_um = [...], percent = [...], basis = "volume"   (channels)

Lookup by name ignores letter case. `check` reads every entry and its size data and returns one
line per problem.
"""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import shutil
from dataclasses import dataclass, field

from . import importers
from . import shapes as _shapes
from .tomlio import TomlError, dumps_value, load_toml, shown

NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")          # used with fullmatch
KEYS = {"name", "material", "density_g_cm3", "density_source", "size_source", "date", "size_file",
        "format", "sha256", "notes", "size", "basis", "columns", "sizes", "edge_side", "sheet",
        "column", "unit_um", "mesh", "pan_lower_um", "weight_column",
        "shape", "shape_settings", "shape_file", "shape_from"}
REQUIRED = ("name", "material", "density_g_cm3", "density_source", "size_source", "date")
IMPORT_OPTIONS = ("basis", "columns", "sizes", "edge_side", "sheet", "column", "unit_um", "mesh",
                  "pan_lower_um", "weight_column")
SIZE_KEYS = {"diameters_um", "lower_um", "upper_um", "percent", "basis"}
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")                  # used with fullmatch


def valid_date(text) -> bool:
    """YYYY-MM-DD and a real calendar date."""
    import datetime
    if not isinstance(text, str) or not DATE.fullmatch(text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _one_line(v):
    return isinstance(v, str) and not any(ch in v for ch in "\r\n")


def one_line(text) -> str:
    """Text with every run of whitespace and control characters made one space (for a comment line
    or a TOML string that must stay on one line)."""
    return " ".join("".join(" " if (ch.isspace() or ord(ch) < 32 or 0x7f <= ord(ch) < 0xa0
                                    or ch in "\u2028\u2029") else ch for ch in str(text)).split())


FREE_TEXT = ("material", "density_source", "size_source", "notes")   # collapsed to one line when written


def inside_folder(f: str, folder: str, what: str, where: str) -> str:
    """f, which must resolve (links and junctions followed) inside `folder`: a library entry may use
    only files that really sit in the library folder, not links out of it."""
    from .runner import real_path
    root, full = real_path(folder), real_path(f)
    prefix = os.path.normcase(root if root.endswith(os.sep) else root + os.sep)
    if not os.path.normcase(full).startswith(prefix):
        raise LibraryError(f"{where}: {what} {os.path.basename(f)!r} is a link to a file outside the library "
                           "folder; copy the file into the library folder instead")
    return f


def bare_file_name(value, key, where) -> str:
    """A file name beside the powder file: text with no folder, drive or '..' (a library entry may
    name only files that sit beside it)."""
    if not isinstance(value, str) or not value.strip():
        raise LibraryError(f"{where}: {key} must be a file name in quotes, not {shown(value)}")
    if any(ch in value for ch in "/\\:") or value in (".", "..") or value != value.strip():
        raise LibraryError(f"{where}: {key} {shown(value)} must be a bare file name beside the powder file "
                           "(no folder, drive or '..')")
    return value


class LibraryError(ValueError):
    pass


def nearest(word, choices, n=1):
    """Closest valid spellings of `word` among `choices` (for error messages)."""
    return difflib.get_close_matches(word, list(choices), n=n, cutoff=0.5)


def unknown_key_message(key, valid, where):
    near = nearest(key, valid)
    hint = f"; did you mean {near[0]!r}?" if near else f"; valid keys: {', '.join(sorted(valid))}"
    return f"{where}: unknown key {shown(key)}{hint}"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class Powder:
    name: str
    material: str
    density_g_cm3: float
    density_source: str
    size_source: str
    date: str
    size: importers.SizeData
    path: str = ""
    notes: str = ""
    entry: dict = field(default_factory=dict, repr=False)
    shape: dict | None = None             # shapes.parse_shape of the shape keys, or None (sphere)


def _positive(v, what, where):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0 or v != v or v == float("inf"):
        raise LibraryError(f"{where}: {what} must be a positive number, not {shown(v)}")
    return float(v)


def parse_entry(entry: dict, path: str) -> Powder:
    """A Powder from the dict of a powder file (path: the file, for messages and relative paths)."""
    for k in entry:
        if k not in KEYS:
            raise LibraryError(unknown_key_message(k, KEYS, path))
    for k in REQUIRED:
        if k not in entry:
            raise LibraryError(f"{path}: {k} is missing")
    name = entry["name"]
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise LibraryError(f"{path}: name {shown(name)} must be lower-case letters, digits, '-', '_' or '.' "
                           "(no spaces), starting with a letter or digit")
    stem = os.path.splitext(os.path.basename(path))[0]
    if stem != name:
        raise LibraryError(f"{path}: name is {shown(name)} but the file is {os.path.basename(path)}; they must agree")
    dens = _positive(entry["density_g_cm3"], "density_g_cm3", path)
    if not 0.5 <= dens <= 25:
        raise LibraryError(f"{path}: density_g_cm3 = {dens:g} is not a solid's density in g/cm3 "
                           "(0.5 to 25); kg/m3 divided by 1000 is g/cm3")
    for k in ("material", "density_source", "size_source", "date", "notes"):
        if k in entry and not isinstance(entry[k], str):
            raise LibraryError(f"{path}: {k} must be text")
    if not valid_date(entry["date"]):
        raise LibraryError(f"{path}: date {shown(entry['date'])} must be a real date, YYYY-MM-DD")
    has_file, has_inline = "size_file" in entry, "size" in entry
    if has_file == has_inline:
        raise LibraryError(f"{path}: give size_file or a [size] table, not both or neither")
    if has_file:
        f = os.path.join(os.path.dirname(os.path.abspath(path)), bare_file_name(entry["size_file"], "size_file", path))
        if not os.path.isfile(f):
            raise LibraryError(f"{path}: size_file {entry['size_file']!r} not found beside it")
        folder = os.path.dirname(os.path.abspath(path))
        inside_folder(f, folder, "size_file", path)
        ocf = os.path.splitext(f)[0] + ".ocf"
        if os.path.exists(ocf):
            inside_folder(ocf, folder, "the .ocf beside size_file", path)
        if "sha256" in entry and (not isinstance(entry["sha256"], str) or not re.fullmatch(r"[0-9a-fA-F]{64}", entry["sha256"])):
            raise LibraryError(f"{path}: sha256 must be the 64 hexadecimal digits `library add` wrote")
        if "format" in entry and not isinstance(entry["format"], str):
            raise LibraryError(f"{path}: format must be text, one of {', '.join(importers.FORMATS)}")
        if "sha256" in entry and sha256(f) != entry["sha256"].lower():
            raise LibraryError(f"{path}: {entry['size_file']} has changed since it was added (sha256 "
                               "differs); add it again under a new name, or fix the file")
        opts = {k: entry[k] for k in IMPORT_OPTIONS if k in entry}
        try:
            sd = importers.read(f, entry.get("format", "auto"), **opts)
        except ValueError as exc:
            raise LibraryError(f"{path}: size data: {exc}") from None
    else:
        sd = _inline_size(entry["size"], path)
    try:
        shape = _shapes.parse_shape(entry, path, os.path.dirname(os.path.abspath(path)),
                                    resolve=lambda f: inside_folder(
                                        os.path.join(os.path.dirname(os.path.abspath(path)),
                                                     bare_file_name(f, "shape_file", path)),
                                        os.path.dirname(os.path.abspath(path)), "shape_file", path))
    except ValueError as exc:
        raise LibraryError(str(exc)) from None
    return Powder(name, entry["material"], dens, entry["density_source"], entry["size_source"],
                  entry["date"], sd, path, entry.get("notes", ""), entry, shape)


def _inline_size(tab, path):
    if not isinstance(tab, dict):
        raise LibraryError(f"{path}: [size] must be a table")
    for k in tab:
        if k not in SIZE_KEYS:
            raise LibraryError(unknown_key_message(k, SIZE_KEYS, f"{path} [size]"))
    try:
        if "diameters_um" in tab:
            if set(tab) - {"diameters_um"}:
                raise LibraryError(f"{path} [size]: diameters_um goes alone")
            return importers.SizeData("diameters", "number", path, "inline diameters",
                                      diameters_um=tab["diameters_um"],
                                      notes=["measured diameters written in the powder file"])
        need = {"lower_um", "upper_um", "percent", "basis"}
        if set(tab) != need:
            raise LibraryError(f"{path} [size]: channels need lower_um, upper_um, percent and basis")
        return importers.from_edges(tab["lower_um"], tab["upper_um"], tab["percent"], tab["basis"],
                                    source=path, format="inline channels",
                                    notes=["channels written in the powder file"])
    except (TypeError, ValueError) as exc:
        if isinstance(exc, LibraryError):
            raise
        raise LibraryError(f"{path} [size]: {exc}") from None


class Library:
    def __init__(self, folder: str):
        self.folder = os.path.abspath(folder)

    def _files(self):
        if not os.path.isdir(self.folder):
            raise LibraryError(f"library folder {self.folder} does not exist")
        return sorted(f for f in os.listdir(self.folder) if f.lower().endswith(".toml"))

    def names(self) -> list[str]:
        return [os.path.splitext(f)[0] for f in self._files()]

    def path_of(self, name: str) -> str:
        names = self.names()
        low = {n.lower(): n for n in names}
        if name.lower() not in low:
            near = nearest(name.lower(), low)
            hint = f"; did you mean {low[near[0]]!r}?" if near else (
                f"; the library holds {', '.join(names)}" if names else "; the library is empty")
            raise LibraryError(f"powder {name!r} is not in the library {self.folder}{hint}")
        return os.path.join(self.folder, low[name.lower()] + ".toml")

    def get(self, name: str) -> Powder:
        p = self.path_of(name)
        inside_folder(p, self.folder, "the powder file", p)
        try:
            entry = load_toml(p)
        except TomlError as exc:
            raise LibraryError(str(exc)) from None
        return parse_entry(entry, p)

    def list(self) -> list[dict]:
        """One row per powder: name, material, density, size summary, or the problem."""
        out = []
        for n in self.names():
            try:
                p = self.get(n)
                pc = p.size.volume_percentiles()
                out.append({"name": p.name, "material": p.material, "density_g_cm3": p.density_g_cm3,
                            "kind": p.size.kind, "basis": p.size.basis, "d10_um": pc[10],
                            "d50_um": pc[50], "d90_um": pc[90], "size_source": p.size_source,
                            "date": p.date, "problem": None})
            except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError) as exc:
                # one broken entry must not stop the check of the others
                out.append({"name": n, "problem": str(exc) if isinstance(exc, (ValueError, OSError))
                            else f"{n}: unreadable entry ({type(exc).__name__})"})
        return out

    def check(self) -> list[str]:
        """Problems, one line each; [] when every powder reads."""
        problems = [r["problem"] for r in self.list() if r.get("problem")]
        low = [n.lower() for n in self.names()]
        dup = sorted({n for n in low if low.count(n) > 1})
        problems += [f"two powder files differ only in letter case: {d}" for d in dup]
        return problems

    def add(self, name, size_file, *, material, density_g_cm3, density_source, size_source=None,
            date=None, format="auto", notes="", **import_options) -> Powder:
        """Add a powder from an instrument or table file: validates it, copies it (and a WingSALD
        .ocf beside it) into the library as <name>.<ext>, writes <name>.toml. Never overwrites."""
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise LibraryError(f"name {name!r} must be lower-case letters, digits, '-', '_' or '.' (no spaces)")
        os.makedirs(self.folder, exist_ok=True)
        if name.lower() in [n.lower() for n in self.names()]:
            raise LibraryError(f"a powder named {name!r} is already in {self.folder}; choose another name")
        opts = {k: v for k, v in import_options.items() if v is not None}
        bad = set(opts) - set(IMPORT_OPTIONS)
        if bad:
            raise LibraryError(f"unknown import options {sorted(bad)}; valid: {', '.join(IMPORT_OPTIONS)}")
        sd = importers.read(size_file, format, **opts)          # refuses a file it cannot read
        fmt = sd.format
        ext = os.path.splitext(size_file)[1].lower()
        dest = os.path.join(self.folder, name + ext)
        companions = []
        if fmt in ("sald_dat", "sald_csv"):
            ocf = os.path.splitext(size_file)[0] + ".ocf"
            if os.path.isfile(ocf):
                companions.append((ocf, os.path.join(self.folder, name + ".ocf")))
        for _, d in [(size_file, dest)] + companions:
            if os.path.exists(d):
                raise LibraryError(f"{d} already exists; not overwritten")
        if date is None:
            date = _date_from(sd)
        entry = {"name": name, "material": material, "density_g_cm3": float(density_g_cm3),
                 "density_source": density_source,
                 "size_source": size_source or one_line(f"{fmt} file {os.path.basename(size_file)}"),
                 "date": date, "size_file": os.path.basename(dest), "format": fmt}
        entry.update(opts)
        if notes:
            entry["notes"] = notes
        # validate the entry before anything is written
        _check_fields(entry, f"powder {name!r}")
        toml_path = os.path.join(self.folder, name + ".toml")
        if os.path.exists(toml_path):
            raise LibraryError(f"{toml_path} already exists; not overwritten")
        # written under temporary names, moved into place, then read back with get(); on any
        # failure every file this call made is removed, so a broken entry never blocks the name
        tmp = os.path.join(self.folder, f".adding-{name}-{os.getpid()}")
        moves = [(tmp + ext + ".part", dest)] + [(tmp + os.path.splitext(d)[1] + ".part", d) for _, d in companions]
        moves.append((tmp + ".toml.part", toml_path))
        placed = []
        try:
            shutil.copyfile(size_file, moves[0][0])
            for (s_, _), (t, _) in zip(companions, moves[1:-1]):
                shutil.copyfile(s_, t)
            entry["sha256"] = sha256(moves[0][0])
            pc = sd.volume_percentiles()
            head = [f"# Powder {name}, added from {one_line(os.path.basename(size_file))}",
                    f"# read as {fmt}: {sd.kind}, {sd.basis} basis; volume d10/d50/d90 "
                    f"{pc[10]:.4g} / {pc[50]:.4g} / {pc[90]:.4g} um"]
            head += [f"# {one_line(n)}" for n in sd.notes]
            with open(moves[-1][0], "x", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(head) + "\n")
                for k, v in entry.items():
                    # free text on one line; import options (headers, sheet names) exactly as given:
                    # dumps_value escapes a line break, so the entry is still one line per key
                    fh.write(f"{k} = {dumps_value(one_line(v) if k in FREE_TEXT and isinstance(v, str) else v)}\n")
            for t, d in moves:
                if os.path.exists(d):
                    raise LibraryError(f"{d} already exists; not overwritten")
                os.replace(t, d)
                placed.append(d)
            return self.get(name)
        except BaseException:
            for f_ in [t for t, _ in moves] + placed:
                try:
                    if os.path.exists(f_):
                        os.remove(f_)
                except OSError:
                    pass
            raise


def _check_fields(entry, where):
    if not isinstance(entry["material"], str) or not entry["material"].strip():
        raise LibraryError(f"{where}: material is needed")
    _positive(entry["density_g_cm3"], "density_g_cm3", where)
    if not 0.5 <= entry["density_g_cm3"] <= 25:
        raise LibraryError(f"{where}: density {entry['density_g_cm3']:g} g/cm3 is outside 0.5 to 25")
    if not isinstance(entry["density_source"], str) or not entry["density_source"].strip():
        raise LibraryError(f"{where}: density_source is needed (pycnometer, handbook, supplier ...)")
    if not valid_date(str(entry["date"])):
        raise LibraryError(f"{where}: date {shown(entry['date'])} must be a real date, YYYY-MM-DD (the size "
                           "measurement's date); give date=")
    for k in ("material", "density_source", "size_source", "notes"):
        if k in entry and not _one_line(entry[k]):
            raise LibraryError(f"{where}: {k} must be one line of text (no line breaks)")


def _date_from(sd):
    """YYYY-MM-DD from a WingSALD header, else an error asking for it."""
    raw = sd.meta.get("measured") or sd.meta.get("Meas Date") or ""
    m = re.match(r"^(\d{2})/(\d{2})/(\d{2})", raw)
    if m:
        return f"20{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.match(r"^(\d{4})/(\d{2})/(\d{2})", raw)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    raise LibraryError("the file does not give the measurement date; give date='YYYY-MM-DD'")
