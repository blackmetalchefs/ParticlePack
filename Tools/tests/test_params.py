import numpy as np

from particula.params import Params
from particula.runner import write_psd


def test_template_has_no_duplicate_keys():
    assert Params.template().duplicates() == {}


def test_get_returns_first_occurrence_and_duplicates_are_reported():
    p = Params(["A = 1", "- comment", "B = x = y", "A = 2"])
    assert p.get("A") == "1"
    assert p.get("B") == "x = y"
    assert p.duplicates() == {"A": [1, 4]}


def test_set_replaces_in_place_and_appends_new_keys():
    p = Params(["A = 1", "B = 2"]).set("A", True).set("C", [1, 2.5, 3])
    assert p.lines == ["A = True", "B = 2", "C = [1 2.5 3]"]


def test_save_and_load_round_trip(tmp_path):
    p = Params.template().set("Grain Count Goal", 321)
    q = Params.load(p.save(str(tmp_path / "sub" / "Parameters.txt")))
    assert q.get("Grain Count Goal") == "321"
    assert q.lines == p.lines


# --- number formatting and line splitting (release review A2, A6) ------------------------------
class OddFloat(float):
    """A float subclass whose repr is not a plain number, like numpy 2's np.float64."""
    def __repr__(self):
        return f"OddFloat({float(self)!r})"


class OddInt(int):
    def __repr__(self):
        return f"OddInt({int(self)!r})"

    __str__ = __repr__


def test_float_subclasses_are_written_as_plain_numbers():
    p = Params(["A = 1"]).set("A", OddFloat(0.1)).set("B", OddInt(3)).set("C", [OddFloat(2.5), 1])
    assert p.lines == ["A = 0.1", "B = 3", "C = [2.5 1]"]


def test_numpy_scalars_and_arrays_are_written_as_plain_values():
    p = Params([]).update({"F": np.float64(0.1), "F32": np.float32(0.5), "I": np.int64(7),
                           "B": np.bool_(True), "S": np.array([10, 20, 10])})
    assert p.lines == ["F = 0.1", "F32 = 0.5", "I = 7", "B = True", "S = [10 20 10]"]


def test_runner_psd_file_has_plain_numbers(tmp_path):
    path = write_psd(str(tmp_path), "Mono", [(OddFloat(0.1), np.float64(1.0))])
    assert open(path).read() == "0.1,1.0\n"


def test_only_newline_splits_lines_so_odd_characters_in_values_survive(tmp_path):
    # The program splits on "\n" only. U+2028, form feed and a lone CR stay inside the value.
    text = "Notes = a\u2028b\x0cc\rd\r\nGrain Count Goal = 5\n"
    f = tmp_path / "p.txt"
    f.write_bytes(text.encode("utf-8"))
    p = Params.load(str(f))
    assert p.lines == ["Notes = a\u2028b\x0cc\rd", "Grain Count Goal = 5"]
    assert p.get("Grain Count Goal") == "5"
    q = Params.load(p.save(str(tmp_path / "q.txt")))
    assert q.lines == p.lines
    assert Params.load(q.save(str(tmp_path / "r.txt"))).text() == p.text()
