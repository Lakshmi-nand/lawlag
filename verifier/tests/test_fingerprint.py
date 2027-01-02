from verifier.fingerprint import find_shared

CASES = {"A": {"id": "A", "topic": "theft"}, "B": {"id": "B", "topic": "murder"}}


def v(case, model, *citations):
    return {"id": case, "model": model, "repro_id": f"{case}-{model}", "citations": [
        {"span": f"Section {s} {a}", "act": a, "section": s, "label": label, "mapped_to": to}
        for a, s, label, to in citations]}


OLD = ("IPC", "379", "REPEALED", "BNS 303(2)")


def test_two_models_with_the_same_error():
    f = find_shared([v("A", "m2", OLD), v("A", "m1", OLD), v("A", "m3", ("BNS", "303(2)", "CURRENT", None))], CASES)
    s = f["shared_errors"][0]
    assert (s["id"], s["topic"], s["model_count"], s["models_answered"]) == ("A", "theft", 2, 3)
    assert [m["repro_id"] for m in s["models"]] == ["A-m1", "A-m2"]
    assert (f["cases_compared"], f["cases_with_shared_error"]) == (1, 1)


def test_one_model_repeating_itself_is_not_shared():
    assert find_shared([v("A", "m1", OLD, OLD), v("A", "m2")], CASES)["shared_errors"] == []


def test_same_error_in_different_cases_is_not_shared():
    f = find_shared([v("A", "m1", OLD), v("B", "m2", OLD)], CASES)
    assert f["shared_errors"] == [] and f["cases_compared"] == 0


def test_different_errors_are_not_shared():
    f = find_shared([v("A", "m1", OLD), v("A", "m2", ("BNS", "379", "FRANKEN", "BNS 303(2)"))], CASES)
    assert f["shared_errors"] == []


def test_labels_that_are_not_errors_are_ignored():
    for label in ("CURRENT", "CONTEXT_DEPENDENT", "UNVERIFIED"):
        c = ("IPC", "379", label, "BNS 303(2)")
        assert find_shared([v("A", "m1", c), v("A", "m2", c)], CASES)["shared_errors"] == []


def test_most_shared_first_and_grouped_over_the_run():
    murder = ("IPC", "302", "REPEALED", "BNS 103")
    f = find_shared([v("A", "m1", OLD), v("A", "m2", OLD), v("B", "m1", murder, OLD), v("B", "m2", murder, OLD),
                     v("B", "m3", murder)], CASES)
    assert [(s["id"], s["section"], s["model_count"]) for s in f["shared_errors"]] == [
        ("B", "302", 3), ("A", "379", 2), ("B", "379", 2)]
    assert f["by_citation"][0]["section"] == "379" and f["by_citation"][0]["cases"] == ["A", "B"]
    assert f["cases_with_shared_error"] == 2
