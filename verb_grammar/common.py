"""Constants and tiny helpers shared by the engine and every grammar module."""
import unicodedata

PERSONS = ("1s", "2s", "3s", "1p", "2p", "3p")
PERSON_DE = {"1s": "1. Sg.", "2s": "2. Sg.", "3s": "3. Sg.",
             "1p": "1. Pl.", "2p": "2. Pl.", "3p": "3. Pl."}
# Separator of a form-card headword: "tener · Presente"
SEP = " · "


def norm_label(label) -> str:
    """Lower-case, without accents, stripped."""
    s = unicodedata.normalize("NFKD", str(label or "").lower())
    return "".join(ch for ch in s if not unicodedata.combining(ch)).strip()


def unaccent(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s)
                   if not unicodedata.combining(ch))


def unregular_note(persons: list[str]) -> str:
    """Generic German note listing the irregular persons. Person labels already
    end in "." ("3. Sg."), so the sentence period is only added when needed."""
    text = "Unregelmäßig in: " + (", ".join(PERSON_DE[p] for p in persons)
                                  or "einzelnen Formen")
    return text if text.endswith(".") else text + "."
