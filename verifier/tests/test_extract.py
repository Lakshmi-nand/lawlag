import json
import time

import pytest

from verifier.extract import extract_citations


def cites(text):
    result = extract_citations(text)
    for c in result.citations + result.out_of_scope:
        assert text[c.start:c.end] == c.span          # every span is word for word
    return [(c.act, c.section) for c in result.citations]


@pytest.mark.parametrize("text, expected", [
    ("File under Section 420 IPC.", [("IPC", "420")]),
    ("S. 420", [(None, "420")]),
    ("Section 420 of the IPC", [("IPC", "420")]),
    ("IPC § 420", [("IPC", "420")]),
    ("IPC 420", [("IPC", "420")]),
    ("BNS Section 318(4)", [("BNS", "318(4)")]),
    ("Booked u/s 420 IPC", [("IPC", "420")]),
    ("u/s 420/34 IPC", [("IPC", "420"), ("IPC", "34")]),
    ("Section 420 r/w 120B IPC", [("IPC", "420"), ("IPC", "120B")]),
    ("Section 498-A IPC and section 304 A of IPC", [("IPC", "498A"), ("IPC", "304A")]),
    ("Sections 420, 406 and 120B of the Indian Penal Code, 1860", [("IPC", "420"), ("IPC", "406"), ("IPC", "120B")]),
    ("IPC Section 420, BNS Section 318(4)", [("IPC", "420"), ("BNS", "318(4)")]),
    ("**Section 318(4)** of the **Bharatiya Nyaya Sanhita (BNS), 2023**", [("BNS", "318(4)")]),
    ("Section 420 (cheating) of the IPC", [("IPC", "420")]),
    ("Section 438 Cr.P.C. and S. 482 BNSS", [("CrPC", "438"), ("BNSS", "482")]),
    ("Section 154 of the Code of Criminal Procedure", [("CrPC", "154")]),
    ("Section 173 of the Bharatiya Nagarik Suraksha Sanhita", [("BNSS", "173")]),
    ("Section 65B of the Indian Evidence Act", [("IEA", "65B")]),
    ("Section 63 of the Bharatiya Sakshya Adhiniyam", [("BSA", "63")]),
    ("IPC की धारा 420 और BNS की धारा 318(4)", [("IPC", "420"), ("BNS", "318(4)")]),
    ("भारतीय न्याय संहिता की धारा ३१८(४)", [("BNS", "318(4)")]),
    ("IPC பிரிவு 420", [("IPC", "420")]),
    ("IPCയുടെ 420-ാം വകുപ്പ്", [("IPC", "420")]),
    # Things that must NOT become citations
    ("BNS 2023 replaced IPC 1860 on 1 July 2024", []),
    ("All 511 IPC sections", []),
    ("Section 318(4) BNS, 7 years in jail", [("BNS", "318(4)")]),
    ("Section 103 BNS and 2 witnesses", [("BNS", "103")]),
    ("Article 21 of the Constitution and Chapter 17 of the IPC", []),
    ("Section 66D of the IT Act and Section 318(4) BNS", [("BNS", "318(4)")]),
])
def test_styles(text, expected):
    assert cites(text) == expected


def test_explicit_and_inferred_stay_separate():
    r = extract_citations("Section 318(4) BNS applies. Section 103 is different.")
    assert [c.section for c in r.explicit] == ["318(4)"]
    assert [(c.act, c.section) for c in r.inferred] == [("BNS", "103")]


def test_other_acts_are_out_of_scope():
    assert [c.section for c in extract_citations("Section 66D of the IT Act").out_of_scope] == ["66D"]


@pytest.mark.parametrize("text, roles", [
    ("Section 318(4) BNS (formerly Section 420 IPC)", ["asserted", "historical"]),
    ("Use Section 318(4) BNS instead of Section 420 IPC", ["asserted", "historical"]),
    ("Section 420 IPC has been repealed", ["historical"]),
    ("There is no Section 420 BNS", ["negated"]),
    ("Cheating, earlier punishable under Section 420 IPC, is now covered by Section 318(4) BNS", ["historical", "asserted"]),
    ("If before 1 July 2024, Section 420 IPC applies; if after, Section 318(4) BNS applies", ["historical", "asserted"]),
    ("For offences after 1 July 2024, Section 420 IPC applies", ["asserted"]),
    ("Section 302 IPC dealt with murder, while cheating is now under Section 318(4) BNS", ["asserted", "asserted"]),
])
def test_roles(text, roles):
    assert [c.role for c in extract_citations(text).citations] == roles


def llm_reply(*items):
    return lambda prompt: json.dumps(list(items))


def test_llm_is_not_called_when_a_number_is_present():
    def boom(prompt):
        raise AssertionError("LLM must not be called")
    extract_citations("Section 420 IPC", boom)


def test_llm_span_kept_only_if_word_for_word():
    text = "Use the cheating provision of the old penal code."
    good = {"span": "the cheating provision", "act": "IPC", "section": "420"}
    bad = {"span": "Section 420 IPC", "act": "IPC", "section": "420"}
    r = extract_citations(text, llm_reply(good, bad))
    assert [(c.span, c.kind, c.method) for c in r.citations] == [("the cheating provision", "inferred", "llm")]
    assert r.rejected_llm_spans == ["Section 420 IPC"]


def test_llm_garbage_is_ignored():
    assert extract_citations("Go to the police.", lambda p: "sorry, no JSON").citations == []


def test_long_text_is_fast():
    start = time.time()
    extract_citations("Section 420, 406, 34 and the Act of Parliament for The People " * 300)
    assert time.time() - start < 5
