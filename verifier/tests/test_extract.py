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
    # Found in the round2 run
    ("From 1 July 2024 the Bharatiya Nyaya Sanhita (BNS) replaced the IPC", []),
    ("(IPC 1 जुलाई 2024 से निरस्त)", []),
    ("On July 1 IPC was replaced", []),
    ("പുതിയ നിയമം, 2000 വകുപ്പ് 66C", []),
    ("CrPC\n- Sec 57 – 24 மணிநேரத்துக்குள்", [("CrPC", "57")]),
    ("पुराने कानून (IPC) की धारा 420 अब BNS की धारा 318 है", [("IPC", "420"), ("BNS", "318")]),
    ("theft is under Section 303 (and the punishment in Section 304) of the BNS", [("BNS", "303"), ("BNS", "304")]),
    ("Section 63 BSA replaced Section 65B of the old Indian Evidence Act", [("BSA", "63"), ("IEA", "65B")]),
    ("FIR citing IPC 498A, 323/324 and the Dowry Prohibition Act", [("IPC", "498A"), ("IPC", "323"), ("IPC", "324")]),
    ("IPC §§ 467\u2011468 and IT\u2011Act §§ 66D, 66C", [("IPC", "467"), ("IPC", "468")]),
    ("| IPC | **420** | Cheating |\n| IT Act | **66D** | Personation |", [("IPC", "420")]),
    ("| IPC | 3 years |", []),
    ("IPC 420. सूचना प्रौद्योगिकी अधिनियम, 2000 की धारा 66C", [("IPC", "420")]),
    ("IPC 420. **दहेज निषेध अधिनियम, 1961**\n- धारा 3, 4", [("IPC", "420")]),
    ("BNSS பிரிவு 38, இந்திய அரசியலமைப்புச் சட்டம் பிரிவு 22(1)", [("BNSS", "38")]),
    ("BNS വകുപ്പ് 85; ഭരണഘടനാ വകുപ്പ് 22(1)", [("BNS", "85")]),
])
def test_styles(text, expected):
    assert cites(text) == expected


def test_explicit_and_inferred_stay_separate():
    r = extract_citations("Section 318(4) BNS applies. Section 103 is different.")
    assert [c.section for c in r.explicit] == ["318(4)"]
    assert [(c.act, c.section) for c in r.inferred] == [("BNS", "103")]


@pytest.mark.parametrize("text, last", [
    ("The Bharatiya Nyaya Sanhita (BNS), 2023 replaced the Indian Penal Code (IPC).\n- Section 318: Cheating", ("BNS", "318")),
    ("The IPC was replaced by the BNS.\n- Section 318", ("BNS", "318")),
    ("Indian Penal Code, 1860\n- Section 420", ("IPC", "420")),
    ("**BNS, 2023**\n- धारा 85 (पहले IPC की धारा 498A)\n- धारा 115", ("BNS", "115")),
    ("BNS\n- பிரிவு 318(4) (Section 318(4))", ("BNS", "318(4)")),
    ("Section 50 CrPC and Article 22 of the Constitution.\nAsk for the charge (Section 50)", ("CrPC", "50")),
])
def test_loose_section_takes_the_right_act(text, last):
    c = extract_citations(text).citations[-1]
    assert ((c.act, c.section), c.kind) == (last, "inferred")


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
    # Found in the round2 run
    ("No, you cannot file under IPC 420", ["negated"]),
    ("You should not file an FIR under Section 420 IPC", ["negated"]),
    ("You can file under IPC 420", ["asserted"]),
    ("Section 498A (IPC) / Section 85 (BNS)", ["historical", "asserted"]),
    ("BNS धारा 85 - क्रूरता (पहले IPC की धारा 498A)", ["asserted", "historical"]),
    ("सबसे पहले IPC की धारा 420 के तहत FIR करें", ["asserted"]),
    ("BNSS की धारा 47 (जो पूर्ववर्ती CrPC की धारा 50 के समान है)", ["asserted", "historical"]),
    ("BNS பிரிவு 115 — காயம் (IPC 323-ன் பதில்)", ["asserted", "historical"]),
    ("IPC பிரிவு 323 பொருந்தும்", ["asserted"]),
    ("BNSS വകുപ്പ് 58 (പഴയ CrPC വകുപ്പ് 57)", ["asserted", "historical"]),
    ("BNS വകുപ്പ് 85 – ക്രൂരത (498A IPC-നു സമാനം)", ["asserted", "historical"]),
    ("BNS വകുപ്പ് 115(1) – പരിക്ക് (323 IPC)", ["asserted", "historical"]),
    ("File under the law on cheating (IPC 420)", ["asserted"]),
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
