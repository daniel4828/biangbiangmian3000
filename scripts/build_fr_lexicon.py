"""Build resources/fr-lexicon.json.gz — the bundled French form -> lemma lexicon
(#1717), the counterpart of build_es_lexicon.py (#1293/#1305). Same output
format (see lexicon.py), so every consumer works for both languages.

Usage:
    python scripts/build_fr_lexicon.py <Lexique383.tsv> <kaikki-fr.jsonl> \
        <kaikki-de-fr.jsonl> <kaikki-de-de.jsonl> \
        [--out resources/fr-lexicon.json.gz]

Sources (licenses and checksums in resources/README.md):
  * Lexique383.tsv     — lemma list, part of speech, noun gender, surface forms
                         and film-subtitle frequencies (= the rank).
  * kaikki-fr.jsonl    — en.wiktionary French entries: full conjugation tables,
                         noun genders, short English glosses.
  * kaikki-de-fr.jsonl — de.wiktionary French entries: direct German glosses.
  * kaikki-de-de.jsonl — de.wiktionary German entries, inverted through their
                         French translations: more German glosses. May be
                         pre-filtered to lines containing `"lang_code": "fr"`.

Differences from the Spanish build:
  * A slot can have several spellings (paie/paye, assieds/assois). `verbs` tags
    exactly one per slot — the one most frequent in Lexique — because
    lexicon.form_for() must be unambiguous; the others stay in `forms`.
  * Lexique writes oe for œ (coeur). The ligature is restored wherever
    Wiktionary has the word with it; the oe spelling stays as a form.
  * ind_pret = passé simple, subj_impf = subjonctif imparfait, ger = participe
    présent: tagged for the reader (tap a word), never drilled.
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_es_lexicon import (  # noqa: E402
    MAX_GLOSS_CHARS, MAX_GLOSSES, PERSONS, TENSE_ORDER, VERSION, _clean_form,
    _iter_jsonl, _sha256, german_gloss, parse_de_de, parse_de_es, write_lexicon)

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "resources" / "fr-lexicon.json.gz"

# Lemmas rarer than this (films + books, per million) are left out.
MIN_FREQ = 0.2

# Lexique category -> the pos codes of the Spanish lexicon.
_POS = {"VER": "v", "AUX": "v", "NOM": "n", "ADJ": "adj", "ADV": "adv", "PRE": "prep",
        "CON": "conj", "ONO": "interj", "PRO": "pron", "ART": "art"}
# en.wiktionary pos -> the same codes (for picking the gloss).
_WIKT_POS = {"verb": "v", "noun": "n", "adj": "adj", "adv": "adv", "prep": "prep",
             "conj": "conj", "intj": "interj", "pron": "pron", "article": "art", "det": "adj",
             "num": "adj"}
_PERSON_TAGS = {"first-person": "1", "second-person": "2", "third-person": "3"}
_SKIP_TAGS = {"table-tags", "inflection-template", "infinitive"}
# Where the modern spoken form is not the most frequent spelling of the slot:
# the imperative of vouloir is "veuille/veuillez", not "veux/voulez".
_PREFERRED = {("vouloir", "imp_aff", "2s"): "veuille", ("vouloir", "imp_aff", "1p"): "veuillons",
              ("vouloir", "imp_aff", "2p"): "veuillez"}


def _one_paradigm(lemma: str, options):
    """Verbs with two full paradigms keep one, so a table never mixes them:
    assieds/asseyons (not assois/assoyons), paie/paierai (not paye/payerai)."""
    if lemma.endswith("asseoir"):
        kept = [o for o in options if "assoi" not in o and "assoy" not in o]
    elif lemma.endswith("ayer"):
        kept = [o for o in options if not re.search(r"ay(?:e|es|ent|er[aio].*)$", o)]
    else:
        return options
    return kept or options


# Form-of glosses ("inflection of parler:") describe a form, not a meaning.
_FORM_OF = {"form-of", "alt-of"}


def _freq(raw) -> float:
    try:
        return float(raw or 0)
    except ValueError:
        return 0.0


def _slot(tags: set[str]):
    """kaikki tag set of one conjugation cell -> (tense, person) or None."""
    if "participle" in tags:
        if "past" in tags:
            return "part", ""
        return ("ger", "") if "present" in tags else None
    person = next((n for t, n in _PERSON_TAGS.items() if t in tags), None)
    number = "s" if "singular" in tags else "p" if "plural" in tags else None
    if person is None or number is None:
        return None
    slot = person + number
    if "imperative" in tags:
        return "imp_aff", slot
    if "subjunctive" in tags:
        return ("subj_impf" if "imperfect" in tags else "subj_pres"), slot
    if "conditional" in tags:
        return "ind_cond", slot
    if "historic" in tags:
        return "ind_pret", slot
    for tag, code in (("imperfect", "ind_impf"), ("future", "ind_fut"), ("present", "ind_pres")):
        if tag in tags:
            return code, slot
    return None


def parse_kaikki_fr(path: Path) -> dict:
    """-> {"ligatures": {coeur: cœur}, "conj": {lemma: {(tense, person): [form]}},
    "glosses": {lemma: {pos: [gloss]}}, "gender": {lemma: {"m", "f"}}}."""
    ligatures: dict[str, str] = {}
    conj: dict[str, dict] = {}
    genders: dict[str, set[str]] = {}
    glosses: dict[str, dict[str, list[str]]] = {}
    for entry in _iter_jsonl(path, '"word"'):
        word = entry.get("word")
        if not isinstance(word, str) or not word:
            continue
        low = word.strip().lower()
        if "œ" in low:
            ligatures[low.replace("œ", "oe")] = low
        pos = entry.get("pos")
        # Purely pronominal verbs may only have a "se/s'" page.
        lemma = low
        if pos == "verb":
            for prefix in ("se ", "s'", "s’"):
                if lemma.startswith(prefix):
                    lemma = lemma[len(prefix):]
        lemma = _clean_form(lemma)
        if not lemma:
            continue
        code = _WIKT_POS.get(pos)
        if code and word.strip() == low:  # no proper-noun spelling
            for sense in entry.get("senses") or []:
                if not isinstance(sense, dict) or _FORM_OF & set(sense.get("tags") or []):
                    continue
                for g in (sense.get("glosses") or [])[:1]:
                    if isinstance(g, str) and g.strip():
                        glosses.setdefault(lemma, {}).setdefault(code, []).append(g.strip())
        if pos == "noun" and word.strip() == low:
            for head in entry.get("head_templates") or []:
                arg = ((head or {}).get("args") or {}).get("1") or ""
                if (head or {}).get("name") == "fr-noun" and arg[:1] in ("m", "f"):
                    genders.setdefault(lemma, set()).update(
                        "mf" if arg.startswith("mf") else arg[0])
        if pos != "verb":
            continue
        table = conj.setdefault(lemma, {})
        for item in entry.get("forms") or []:
            if not isinstance(item, dict) or item.get("source") != "conjugation":
                continue
            tags = set(item.get("tags") or [])
            text = (item.get("form") or "").strip().lower()
            if tags & _SKIP_TAGS or "multiword-construction" in tags:
                continue
            slot = _slot(tags)
            for prefix in ("me ", "te ", "se ", "nous ", "vous ", "m'", "t'", "s'"):
                if text.startswith(prefix):
                    text = text[len(prefix):]
                    break
            form = _clean_form(text)
            if form and slot and form not in table.setdefault(slot, []):
                table[slot].append(form)
    return {"ligatures": ligatures, "conj": {k: v for k, v in conj.items() if v},
            "gender": genders, "glosses": glosses}


def parse_lexique(path: Path, ligatures: dict[str, str]):
    """-> (stats, forms, form_freq). stats: lemma -> {pos: {"f": films, "b": both,
    "g": {gender}}}; forms: form -> {lemma}; form_freq: (lemma, form) -> f."""
    def lig(word: str | None) -> str | None:
        return ligatures.get(word, word) if word else word

    stats: dict[str, dict] = {}
    forms: dict[str, set[str]] = {}
    form_freq: dict[tuple[str, str], float] = {}
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            raw_form, raw_lemma = _clean_form(row.get("ortho")), _clean_form(row.get("lemme"))
            cat = (row.get("cgram") or "").strip()
            pos = _POS.get(cat) or _POS.get(cat.split(":")[0])
            if not raw_form or not raw_lemma or not pos:
                continue
            form, lemma = lig(raw_form), lig(raw_lemma)
            s = stats.setdefault(lemma, {}).setdefault(pos, {"cats": {}, "g": set()})
            # freqlem* repeat on every row of one lemma + category
            s["cats"][cat] = (_freq(row.get("freqlemfilms2")), _freq(row.get("freqlemlivres")))
            own = _freq(row.get("freqfilms2"))
            if pos == "n":
                s["g"].add(row.get("genre") if row.get("genre") in ("m", "f") else "")
            forms.setdefault(form, set()).add(lemma)
            if raw_form != form:
                forms.setdefault(raw_form, set()).add(lemma)
            if pos == "v":
                form_freq[(lemma, form)] = form_freq.get((lemma, form), 0.0) + own
    return stats, forms, form_freq


def _gender(lexique: set[str], wikt: set[str]) -> str | None:
    """Lexique's gender; where it leaves one open (élève, maison, livre) the
    genders of all Wiktionary entries: "m", "f" or "mf"."""
    found = lexique if lexique and "" not in lexique else (wikt or lexique - {""})
    return "".join(sorted(found, reverse=True)) or None


# Function-like words whose Wiktionary glosses are unusable.
_GERMAN_OVERRIDES = {"falloir": "müssen, nötig sein, brauchen", "bien": "gut, wohl, sehr",
                     "être": "sein", "avoir": "haben", "aller": "gehen, fahren",
                     "monter": "hinaufgehen, einsteigen", "pas": "nicht, Schritt",
                     "se": "sich", "souvenir": "sich erinnern, Erinnerung, Andenken"}


def _german(lemma: str, direct: list[str], inverse: dict[str, int]) -> str | None:
    """Short equivalents only. de.wiktionary often has a definition whose last
    part is the translation ("sich zum Sprecher bewegen; kommen, herkommen");
    parts of more than three words are definitions and are used only when
    nothing else exists. Of the inverted glosses the ones seen once are noise
    next to better evidence (bourse: Börse 3x, Katze 1x)."""
    if lemma in _GERMAN_OVERRIDES:
        return _GERMAN_OVERRIDES[lemma]
    short, long_ = [], []
    for text in direct:
        tail = re.split(r"[;:]", text)[-1].strip(" .")
        for part in (p.strip() for p in tail.split(",")):
            (short if len(part.split()) <= 3 else long_).append(part)
    common = {w: n for w, n in inverse.items() if n >= 2}
    if short or common:
        return german_gloss(lemma, short, common)
    return german_gloss(lemma, [], inverse) or german_gloss(lemma, long_, {})


def _english(glosses: dict[str, list[str]], pos: str) -> str | None:
    found = glosses.get(pos) or next(iter(glosses.values()), None)
    if not found:
        return None
    text = "; ".join(list(dict.fromkeys(found))[:MAX_GLOSSES])
    return text[:MAX_GLOSS_CHARS].rstrip()


def build_lexicon(lexique: Path, kaikki_fr: Path, kaikki_de_fr: Path, kaikki_de_de: Path) -> dict:
    wikt = parse_kaikki_fr(kaikki_fr)
    stats, raw_forms, form_freq = parse_lexique(lexique, wikt["ligatures"])

    ranked = []
    for lemma, by_pos in stats.items():
        films = {p: sum(c[0] for c in s["cats"].values()) for p, s in by_pos.items()}
        total = sum(films.values())
        books = sum(c[1] for s in by_pos.values() for c in s["cats"].values())
        if total + books < MIN_FREQ:
            continue
        pos = max(films, key=lambda p: (films[p], p))
        ranked.append((-total, -books, lemma, pos))
    ranked.sort()

    direct_de = parse_de_es(kaikki_de_fr)
    names = {r[2] for r in ranked}
    inverse_de = parse_de_de(kaikki_de_de, names, "fr")

    lemmas: dict[str, dict] = {}
    for rank, (_t, _b, lemma, pos) in enumerate(ranked, 1):
        entry = {"r": rank, "p": pos}
        noun = stats[lemma].get("n")
        if noun and pos == "n":
            g = _gender(noun["g"], wikt["gender"].get(lemma, set()))
            if g:
                entry["g"] = g
        en = _english(wikt["glosses"].get(lemma, {}), pos)
        if en:
            entry["en"] = en
        de = _german(lemma, direct_de.get(lemma, []), inverse_de.get(lemma, {}))
        if de:
            entry["de"] = de
        lemmas[lemma] = entry

    forms: dict[str, set[str]] = {}
    for form, found in raw_forms.items():
        kept = found & names
        if kept:
            forms[form] = kept

    tags: dict[str, set[tuple[str, str, str]]] = {}
    for lemma, table in wikt["conj"].items():
        if lemma not in lemmas or "v" not in stats[lemma]:
            continue
        for (tense, person), options in table.items():
            for form in options:
                forms.setdefault(form, set()).add(lemma)
            best = _PREFERRED.get((lemma, tense, person))
            if best not in options:
                # max() keeps the first of equals = Wiktionary's own order
                best = max(_one_paradigm(lemma, options), key=lambda o: form_freq.get((lemma, o), 0.0))
            tags.setdefault(best, set()).add((lemma, tense, person))

    for form in forms:
        if form in lemmas:
            forms[form].add(form)

    def key(lemma: str):
        return (lemmas[lemma]["r"], lemma)

    out_forms = {}
    for form, found in forms.items():
        ordered = sorted(found, key=key)
        if ordered != [form]:
            out_forms[form] = ordered
    tense_idx = {c: i for i, c in enumerate(TENSE_ORDER)}
    person_idx = {p: i for i, p in enumerate(PERSONS)}
    out_verbs = {form: [list(e) for e in sorted(
        found, key=lambda e: (key(e[0]), tense_idx[e[1]], person_idx[e[2]]))]
        for form, found in tags.items()}
    return {"version": VERSION, "lemmas": lemmas, "forms": out_forms, "verbs": out_verbs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in ("lexique", "kaikki_fr", "kaikki_de_fr", "kaikki_de_de"):
        ap.add_argument(name, type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    paths = (args.lexique, args.kaikki_fr, args.kaikki_de_fr, args.kaikki_de_de)
    for path in paths:
        print(f"SHA-256 {path.name}: {_sha256(path)}")
    lexicon = build_lexicon(*paths)
    size = write_lexicon(lexicon, args.out)
    lemmas = lexicon["lemmas"]
    tagged = {t[0] for found in lexicon["verbs"].values() for t in found}
    print(json.dumps({
        "lemmas": len(lemmas), "gender": sum("g" in v for v in lemmas.values()),
        "en": sum("en" in v for v in lemmas.values()),
        "de": sum("de" in v for v in lemmas.values()),
        "forms": len(lexicon["forms"]), "verb_forms": len(lexicon["verbs"]),
        "verb_lemmas": len(tagged), "bytes": size}))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
