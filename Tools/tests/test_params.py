from particula.params import Params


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
