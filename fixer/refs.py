"""Section references: one spelling for acts and sections, and a strict reader
for citations in text.

This does not replace Gokul's extractor. The fix engine uses it as a second,
independent look at the rewritten answer, so a citation that one reader misses
can still be caught by the other.
"""
import re
import unicodedata
from typing import NamedTuple, Optional

# old act -> new act that replaced it on 1 July 2024
PAIRS = {"IPC": "BNS", "CrPC": "BNSS", "IEA": "BSA"}
PARTNER = {**PAIRS, **{new: old for old, new in PAIRS.items()}}
OLD_ACTS = set(PAIRS)
NEW_ACTS = set(PAIRS.values())

# Order matters: BNSS and the longer names come before BNS.
_ACTS = [
    ("BNSS", r"bharatiya\s+nagarik\s+suraksha\s+sanhita|b\.?n\.?s\.?s\b\.?|भारतीय\s+नागरिक\s+सुरक्षा\s+संहिता|बीएनएसएस"),
    ("BNS", r"bharatiya\s+nyaya\s+sanhita|b\.?n\.?s\b\.?|भारतीय\s+न्याय\s+संहिता|बीएनएस"),
    ("BSA", r"bharatiya\s+sakshya\s+(?:adhiniyam|bill)|b\.?s\.?a\b\.?|भारतीय\s+साक्ष्य\s+अधिनियम|बीएसए"),
    ("CrPC", r"(?:code\s+of\s+criminal\s+procedure|criminal\s+procedure\s+code)|cr\.?\s?p\.?\s?c\b\.?|दंड\s+प्रक्रिया\s+संहिता|सीआरपीसी"),
    ("IPC", r"indian\s+penal\s+code|i\.?p\.?c\b\.?|भारतीय\s+दंड\s+संहिता|आईपीसी"),
    ("IEA", r"(?:indian\s+)?evidence\s+act|i\.?e\.?a\b\.?|भारतीय\s+साक्ष्य\s+कानून"),
]
_ACT_RES = [(a, re.compile(r"(?<![A-Za-z«])(?:" + p + ")", re.I)) for a, p in _ACTS]

# Any other Act, such as the IT Act. Recognised only so its sections are not read as ours.
OTHER = "OTHER"
_OTHER_RE = re.compile(
    # The name starts with a word, so "2(1)(g) Consumer Protection Act" does not lose its "(g)".
    r"(?<![A-Za-z0-9«(])[A-Z][A-Za-z&.]*\s+(?:(?:[A-Z][A-Za-z&.]*|of|and|for|to|the|from|\([^)\n]{1,40}\))\s+){0,9}Act(?![A-Za-z])"
    r"|(?<![A-Za-z])(?:POCSO|NDPS|PMLA|UAPA|CPC)(?![A-Za-z])"
    r"|(?:आईटी|सूचना\s+प्रौद्योगिकी|मोटर\s+वाहन)\s+(?:एक्ट|अधिनियम)")

_WORD = (r"(?:\b(?:sections?|secs?\.?|ss?\.|u/s\.?)|§+|धाराओं|धारा|सेक्शन|"
         r"பிரிவுகள்|பிரிவு|செக்ஷன்|വകുപ്പുകൾ|വകുപ്പ്|സെക്ഷൻ)")
_NUM = (r"\d{1,3}(?!\d)(?:(?:-?[A-Za-z]{1,2}|\s?-?\s?(?-i:[A-Z]))(?![A-Za-z]))?(?:\s?\([0-9A-Za-z]{1,4}\))*"
        r"(?!\s*(?:years?|months?|days?|lakhs?|crores?|hours?|%|वर्ष|साल))")
_NUMS = rf"{_NUM}(?:\s*(?:,|/|&|\band\b|\bor\b|\bread\s+with\b|\br/w\b|और|या)+\s*{_NUM})*"
_ACT = r"«(?P<{}>\w+)»"
_CITE = re.compile(
    rf"(?:{_WORD}\s*)?(?P<n1>{_NUMS})[\s,]*(?:of|under|in)?\s*(?:the\s+)?{_ACT.format('a1')}"
    rf"|{_ACT.format('a2')}(?:[\s,:\-\u0900-\u0D7F]{{0,15}}?{_WORD})?\s*(?P<n2>{_NUMS})"
    rf"|{_WORD}\s*(?P<n3>{_NUMS})", re.I)


class Ref(NamedTuple):
    act: Optional[str]  # None: a number with no act. OTHER: an act LawLag does not cover
    section: str

    def __str__(self):
        return f"{self.act or '?'} {self.section}"


def canon_act(value) -> Optional[str]:
    """'Indian Penal Code, 1860' -> 'IPC'. None for an act we do not cover."""
    text = str(value or "").strip()
    for act, rx in _ACT_RES:
        if rx.match(text):
            return act
    return None


def canon_section(value) -> str:
    """'318 (4)' -> '318(4)', '376-ab' -> '376AB'. Always text, never a number."""
    text = re.sub(r"[\s\-]", "", str(value or ""))
    base, paren, rest = text.partition("(")
    return base.upper() + (paren + rest).lower()


def base(section: str) -> str:
    return section.split("(")[0]


def split_sections(value) -> list:
    """A mapping cell can hold several sections: '303(2), 304' -> two entries."""
    return [canon_section(m) for m in re.findall(_NUM, str(value or ""), re.I)]


def _mark_acts(text: str) -> str:
    """The text with every act name turned into one token: «BNS», «CrPC», «OTHER»."""
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c
                   for c in text or "")
    for act, rx in _ACT_RES:
        text = rx.sub(f"«{act}»", text)
    text = _OTHER_RE.sub(f"«{OTHER}»", text)
    text = re.sub(r"«(\w+)»(?:\s*\(\s*«\1»\s*\))", r"«\1»", text)        # Full Name (BNS)
    return re.sub(r"(«\w+»)\s*,?\s*\(?(?:18|19|20)\d\d\)?", r"\1", text)  # the year


# 'CrPC की Section 47 BNSS': the old act's name was left beside the new section.
_OF = r"(?:[\s*_),:]|की|के|का|में|कि|இன்|யின்|ன்|ന്റെ|യുടെ|ലെ|\bof\b|\bthe\b|\bunder\b|'s)*"
_MIXED = re.compile(rf"«(?P<before>\w+)»{_OF}(?:{_WORD}\s*{_NUM}[\s,*]*(?:of\s+)?(?:the\s+)?«(?P<a>\w+)»"
                    rf"|«(?P<b>\w+)»[\s*]*{_WORD}?\s*{_NUM})"
                    rf"|{_NUM}[\s,]*(?:of\s+)?(?:the\s+)?«(?P<c>\w+)»[\s*]*(?:of|in|under)\s+(?:the\s+)?«(?P<after>\w+)»", re.I)
_REPLACED = re.compile(r"replac|repeal|instead|supersed|\bnot\b|जगह|बजाय|स्थान|निरस्त|பதில|மாற்ற|പകര", re.I)


def mixed_acts(text: str) -> set:
    """Old and new act names both attached to one section, such as 'CrPC Section 47 BNSS'."""
    text, found = _mark_acts(text), set()
    for m in _MIXED.finditer(text):
        old, new = m["before"] or m["after"], m["a"] or m["b"] or m["c"]
        if PAIRS.get(old) == new and not _REPLACED.search(text[max(0, m.start() - 40):m.end()]):
            found.add(f"{old} and {new}")
    return found


# "Act" in the four languages, and the words that make it one of our six acts after all.
_ACT_WORD = re.compile(r"«OTHER»|(?P<six>«\w+»)|अधिनियम|சட்டம்|சட்டத்த|നിയമം|നിയമത്ത|ആക്ട്|ஆக்ட்")
_SIX_WORDS = re.compile(r"(?:दंड|दण्ड|साक्ष्य|தண்டனை|நடைமுறை|சாட்சி|ശിക്ഷ|നടപടി|തെളിവ)\S*\s*$")


def under_other_law(text: str, span: str) -> bool:
    """True when the nearest act named earlier on the line is none of our six: 'ഗൃഹഹിംസാ ... നിയമം ... (Section 12)'.
    It must hold everywhere the same words appear."""
    places = [m.start() for m in re.finditer(re.escape(span) + r"(?![0-9A-Za-z(])", text)] if span else []
    for start in places:
        line = _mark_acts(text[text.rfind("\n", 0, start) + 1:start])
        names = list(_ACT_WORD.finditer(line))
        if not names or names[-1]["six"] or _SIX_WORDS.search(line[:names[-1].start()]):
            return False
    return bool(places)


def extract(text: str) -> list:
    """Every section reference in the text, in order, without repeats."""
    text, found = _mark_acts(text), []
    for m in _CITE.finditer(text):
        act = m.group("a1") or m.group("a2")
        for section in split_sections(m.group("n1") or m.group("n2") or m.group("n3")):
            ref = Ref(act, section)
            if ref not in found:
                found.append(ref)
    return found
