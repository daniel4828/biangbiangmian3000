"""Spanish verb grammar (#1295, #1296, #1539, #1540, #1580, #1606).

See verb_grammar/__init__.py for the interface. Reflexive infinitives (quejarse,
#1301) use the base verb's forms with the pronoun in front ("me quejé",
"me he quejado")."""
import logging
import re
import unicodedata

import lexicon

from .common import PERSON_DE, PERSONS, SEP, norm_label, unregular_note

logger = logging.getLogger(__name__)

LANG = "es"


# Fallback for the auxiliary of the perfect tenses if the lexicon lacks haber.
_HABER_PRES = {"1s": "he", "2s": "has", "3s": "ha", "1p": "hemos", "2p": "habéis", "3p": "han"}


# Fallback for the auxiliary of the Presente progresivo (#1606).
_ESTAR_PRES = {"1s": "estoy", "2s": "estás", "3s": "está", "1p": "estamos", "2p": "estáis", "3p": "están"}


TENSE_EN = {
    "ind_pres": "Presente (present)",
    "ind_pret": "Indefinido (preterite)",
    "ind_impf": "Imperfecto (imperfect)",
    "ind_fut": "Futuro (future)",
    "ind_cond": "Condicional (conditional)",
    "perf": "Pretérito perfecto (present perfect)",
    "prog": "Presente progresivo (estar + gerund, an action in progress right now)",
    "subj_pres": "Presente de subjuntivo (present subjunctive — the sentence needs a "
                 "trigger such as 'que', 'ojalá', 'para que')",
    "subj_impf": "Imperfecto de subjuntivo (imperfect subjunctive, -ra form — needs a "
                 "trigger such as 'si', 'quería que', 'como si')",
    "imp_aff": "Imperativo (affirmative command addressed to someone — use the form "
               "exactly as given, without attaching object pronouns)",
    "imp_neg": "Imperativo negativo (negative command: 'no' + the form exactly as "
               "given, e.g. ¡No hables!, without attaching object pronouns)",
    "part": "Participio (past participle)",
    "ger": "Gerundio (gerund)",
}


# Reflexive pronoun in front of the conjugated form (#1301).
_REFLEXIVE_PRONOUN = {"1s": "me", "2s": "te", "3s": "se", "1p": "nos", "2p": "os", "3p": "se"}


# Imperative persons are addressees (#1540): 3s/3p are the formal usted/ustedes.
IMP_PERSON_EN = {"2s": "tú", "3s": "usted (formal)", "1p": "nosotros (let's …)",
                  "2p": "vosotros", "3p": "ustedes"}


def expression_parts(word: str) -> dict | None:
    """Split a multi-word Spanish verb expression (#1546) into its conjugated
    head and its fixed rest: "echar de menos" -> head "echar", rest "de menos";
    "darse cuenta de algo" -> head "darse", rest "cuenta"; "irle bien a alguien"
    -> head "ir", clitic "le", rest "bien", persons ["3s","3p"].

    Returns {"head", "clitic", "rest", "persons"} (persons None = all) or None
    when `word` is not such an expression (single token, form card, other
    language, first token no verb the lexicon conjugates, placeholder not at
    the end, nothing left after the head). Agreeing adjectives in the rest
    ("estar orgulloso", "pasarla lindo") restrict the persons to singular.
    Never raises."""
    try:
        if not word or SEP in word:
            return None
        import expressions
        tokens = word.strip().lower().split()
        if len(tokens) < 2:
            return None
        m = expressions._ES_HEAD.match(tokens[0])
        if not m:
            return None
        inf, clitic_part = m.group(1), m.group(2)
        clitics = expressions._ES_CLITIC.findall(clitic_part)
        if len(clitics) > 1:
            return None
        clitic = clitics[0] if clitics else ""
        candidates = [inf]
        if inf.endswith("ír"):
            stripped = inf[:-2].translate(expressions._ACCENTS)
            candidates += [stripped + "ír", stripped + "ir"]
        else:
            candidates.append(inf.translate(expressions._ACCENTS))
        base = None
        for cand in dict.fromkeys(candidates):
            info = lexicon.lemma_info(cand, LANG)
            if info and info.get("pos") == "v" \
                    and lexicon.form_for(cand, "ind_pres", "1s", LANG) is not None:
                base = cand
                break
        if base is None:
            return None
        placeholders = expressions._PLACEHOLDERS["es"]
        preps = expressions._PREPOSITIONS["es"]
        rest = tokens[1:]
        had_placeholder = False
        while rest and rest[-1] in placeholders:
            rest.pop()
            had_placeholder = True
        if any(t in placeholders for t in rest):
            return None  # placeholder in the middle: no fixed surface form
        if had_placeholder and rest and rest[-1] in preps:
            rest.pop()
        if len(rest) >= 2 and rest[-1] in preps:
            rest.pop()
        if not rest:
            return None
        persons = None
        if clitic in ("le", "les"):
            persons = ["3s", "3p"]
        # only a predicative adjective right after the verb agrees with the
        # subject; one inside a noun phrase ("el mismo significado") does not
        if (lexicon.lemma_info(rest[0], LANG) or {}).get("pos") == "adj":
            sing = ["1s", "2s", "3s"]
            persons = [p for p in persons if p in sing] if persons else sing
        return {"head": base + "se" if clitic == "se" else base,
                "clitic": "" if clitic == "se" else clitic,
                "rest": " ".join(rest), "persons": persons}
    except Exception:
        return None


def _reflexive_nonfinite(lemma: str, tense: str, person: str) -> str | None:
    """Reflexive imperative/gerund attach the pronoun (ríndete, rindiéndose);
    the participle has none (rendido). Lexicon form first, else built."""
    base = lemma[:-2]
    if tense == "part":
        return lexicon.form_for(base, "part", "", LANG)
    form = lexicon.form_for(lemma, tense, person, LANG)
    if form:
        return form
    pron = "se" if tense == "ger" else _REFLEXIVE_PRONOUN.get(person, "")
    plain = lexicon.form_for(base, tense, person, LANG)
    if not plain or not pron:
        return None
    import conj_table  # lazy: conj_table imports this module
    return conj_table._attach(plain, pron)


def target_form(lemma: str, tense: str, person: str) -> str | None:
    """The exact string a sentence must contain for this slot, or None.

    Reflexive infinitives (quejarse) use the base verb's form with the
    pronoun in front: "me quejé", "me he quejado" (#1301)."""
    try:
        lemma = (lemma or "").strip().lower()
        parts = expression_parts(lemma)
        if parts:  # multi-word expression: conjugate the head, keep the rest (#1546)
            if not person or (parts["persons"] and person not in parts["persons"]):
                return None
            if tense in ("imp_aff", "imp_neg") and parts["clitic"]:
                return None
            base_form = target_form(parts["head"], tense, person)
            if not base_form:
                return None
            front = parts["clitic"] + " " if parts["clitic"] else ""
            return f"{front}{base_form} {parts['rest']}"
        if lemma.endswith("se") and len(lemma) > 4 and tense in ("imp_aff", "ger", "part"):
            return _reflexive_nonfinite(lemma, tense, person)
        pronoun = ""
        if lemma.endswith("se") and len(lemma) > 4:
            pronoun = _REFLEXIVE_PRONOUN.get(person, "")
            if not pronoun:
                return None
            lemma = lemma[:-2]
        if tense == "perf":
            aux = lexicon.form_for("haber", "ind_pres", person, LANG) or _HABER_PRES.get(person)
            part = lexicon.form_for(lemma, "part", "", LANG)
            form = f"{aux} {part}" if aux and part else None
        elif tense == "prog":
            aux = lexicon.form_for("estar", "ind_pres", person, LANG) or _ESTAR_PRES.get(person)
            ger = lexicon.form_for(lemma, "ger", "", LANG)
            form = f"{aux} {ger}" if aux and ger else None
        else:
            form = lexicon.form_for(lemma, tense, person, LANG)
        if not form:
            return None
        form = f"{pronoun} {form}" if pronoun else form
        # Negative imperative (#1580): "no hables", "no te quejes"
        return f"no {form}" if tense == "imp_neg" else form
    except Exception:
        return None


# Tense context (#1481): which context makes the tense the ONLY natural choice
# (generation) and how a German translation keeps it recognisable (translation).
# German has no Indefinido/Imperfecto split and uses Perfekt and Präteritum
# almost interchangeably, so the tense must be carried by signal words.
TENSE_CONTEXT = {
    "ind_pres": "a habitual or current action — e.g. normalmente, ahora, cada día",
    "ind_pret": "one completed action at a specific, finished point in the past — "
                "include a marker such as ayer, anoche, el lunes pasado, en 2019, "
                "hace dos años, de repente, una vez",
    "ind_impf": "a past habit, ongoing background or state (not a completed event) — "
                "include a marker such as siempre, cada verano, de niño, antes, "
                "todos los días, mientras, cuando era joven",
    "perf": "a past action within a time frame that still includes now, or life "
            "experience — include a marker such as hoy, esta mañana, esta semana, "
            "este año, ya, todavía no, nunca, alguna vez",
    "prog": "an action in progress at this very moment — include a marker such as "
            "ahora mismo, en este momento, ahora, ¿qué estás haciendo?",
    "ind_fut": "a future event — include a marker such as mañana, el año que viene, pronto",
    "ind_cond": "a hypothetical or polite wish — e.g. with si…, me gustaría, en tu lugar",
    "subj_pres": "a subjunctive trigger such as quiero que, ojalá, para que, es importante que",
    "subj_impf": "a past or unreal subjunctive trigger such as quería que, si yo…, "
                 "como si, ojalá (unreal)",
    "imp_aff": "a direct request or instruction in dialogue, e.g. ¡…, por favor!; "
               "usted/ustedes = polite address, nosotros = let's …",
    "imp_neg": "a direct prohibition or warning in dialogue, e.g. ¡No …!, no …, por favor; "
               "usted/ustedes = polite address, nosotros = let's not …",
    "part": "the past participle, e.g. in a perfect tense (he/ha/hemos …) or as an adjective",
    "ger": "an ongoing action: estar/seguir + gerund, or a simultaneous action",
}


TENSE_CUE_DE = {
    "ind_pres": "Präsens; keep markers like normalerweise, jetzt, jeden Tag",
    "ind_pret": "a single, completed event at a definite past time: the German must "
                "contain a concrete time marker (gestern, letzte Woche, 2019, vor zwei "
                "Jahren, plötzlich, einmal …) so it clearly reads as one finished event, "
                "never as a habit or background",
    "ind_impf": "a habit, repeated action, ongoing background or past state: the German "
                "must make that explicit (früher, damals, immer, jeden Sommer, als Kind, "
                "gerade, während …) so it never reads as one completed event",
    "perf": "a past action inside a period that still includes now, or life experience: "
            "use German Perfekt and keep/add a present-related marker (heute, heute "
            "Morgen, diese Woche, dieses Jahr, schon, noch nie, noch nicht, schon "
            "einmal …) so it never reads as a finished past point like 'gestern'",
    "prog": "an action in progress right now: the German must contain gerade / im Moment / "
            "gerade dabei … so it never reads as a habit",
    "ind_fut": "Futur with werden plus a future marker (morgen, nächstes Jahr, bald …)",
    "ind_cond": "Konjunktiv II with würde / hätte / wäre",
    "subj_pres": "keep the trigger clearly visible (dass, damit, hoffentlich, es ist wichtig, dass …)",
    "subj_impf": "keep the trigger clearly visible (wollte, dass …; wenn … wäre/hätte; als ob …)",
    "imp_aff": "German imperative matching the addressee: du-form (Komm!), Sie-form for "
               "usted/ustedes (Kommen Sie!), 'Lass uns …' for nosotros, ihr-form for vosotros",
    "imp_neg": "negated German imperative matching the addressee: Komm nicht! / Kommen "
               "Sie nicht! / Lass uns nicht … / Kommt nicht!",
    "part": "Perfekt oder Partizip als Adjektiv",
    "ger": "Verlaufsform: gerade dabei …, oder gleichzeitige Handlung",
}


FORM_CARD_TENSES = ("ind_pret", "ind_pres", "ind_fut", "ind_impf")


# Tenses that get an irregular-verb form card (#1539): the four indicative
# tenses, the affirmative imperative and the two non-finite forms. No
# subjunctive/conditional (they follow the indicative), no "perf" (the
# participle card stands for the perfect).
IRREGULAR_CARD_TENSES = ("ind_pres", "ind_pret", "ind_impf", "ind_fut",
                         "imp_aff", "part", "ger")


IMP_PERSONS = ("2s", "3s", "1p", "2p", "3p")


NO_PERSON_TENSES = ("part", "ger")


# Every tense a form-card headword may name (old cards stay parseable): first
# the eight of the "Zeit des Tages" rotation (#1438).
FORM_CARD_ALL_TENSES = ("ind_pres", "ind_pret", "ind_impf", "perf", "ind_fut",
                        "subj_pres", "subj_impf", "ind_cond")
PARSE_TENSES = FORM_CARD_ALL_TENSES + tuple(
    t for t in IRREGULAR_CARD_TENSES if t not in FORM_CARD_ALL_TENSES)


_IMP_LABEL_DE = {"2s": "tú", "3s": "usted", "1p": "nosotros", "2p": "vosotros",
                 "3p": "ustedes"}


_ENDINGS = {
    ("ind_pres", "ar"): ("o", "as", "a", "amos", "áis", "an"),
    ("ind_pres", "er"): ("o", "es", "e", "emos", "éis", "en"),
    ("ind_pres", "ir"): ("o", "es", "e", "imos", "ís", "en"),
    ("ind_pret", "ar"): ("é", "aste", "ó", "amos", "asteis", "aron"),
    ("ind_pret", "er"): ("í", "iste", "ió", "imos", "isteis", "ieron"),
    ("ind_pret", "ir"): ("í", "iste", "ió", "imos", "isteis", "ieron"),
    ("ind_impf", "ar"): ("aba", "abas", "aba", "ábamos", "abais", "aban"),
    ("ind_impf", "er"): ("ía", "ías", "ía", "íamos", "íais", "ían"),
    ("ind_impf", "ir"): ("ía", "ías", "ía", "íamos", "íais", "ían"),
}


_FUT_ENDINGS = ("é", "ás", "á", "emos", "éis", "án")


_COND_ENDINGS = ("ía", "ías", "ía", "íamos", "íais", "ían")


_SUBJ_PRES_ENDINGS = {
    "ar": ("e", "es", "e", "emos", "éis", "en"),
    "er": ("a", "as", "a", "amos", "áis", "an"),
    "ir": ("a", "as", "a", "amos", "áis", "an"),
}


_SUBJ_IMPF_ENDINGS = {
    "ar": (("ara", "aras", "ara", "áramos", "arais", "aran"),
           ("ase", "ases", "ase", "ásemos", "aseis", "asen")),
    "er": (("iera", "ieras", "iera", "iéramos", "ierais", "ieran"),
           ("iese", "ieses", "iese", "iésemos", "ieseis", "iesen")),
}


_SUBJ_IMPF_ENDINGS["ir"] = _SUBJ_IMPF_ENDINGS["er"]


_IMP_ENDINGS = {
    "ar": {"2s": "a", "3s": "e", "1p": "emos", "2p": "ad", "3p": "en"},
    "er": {"2s": "e", "3s": "a", "1p": "amos", "2p": "ed", "3p": "an"},
    "ir": {"2s": "e", "3s": "a", "1p": "amos", "2p": "id", "3p": "an"},
}


def regular_form(lemma: str, tense: str, person: str) -> str | None:
    """Rule-based regular form of an -ar/-er/-ir infinitive; None for anything
    else (other endings, reflexive -se, unknown tense/person). Never raises."""
    try:
        lemma = (lemma or "").strip().lower()
        # len 2 is allowed on purpose: "ir" = empty stem + the -ir endings.
        if person not in PERSONS or len(lemma) < 2 or lemma.endswith("se"):
            return None
        idx = PERSONS.index(person)
        if tense == "ind_fut":
            if lemma[-2:] not in ("ar", "er", "ir"):
                return None
            return lemma + _FUT_ENDINGS[idx]
        endings = _ENDINGS.get((tense, lemma[-2:]))
        if not endings:
            return None
        return lemma[:-2] + endings[idx]
    except Exception:
        return None


def _strip_accents(s: str) -> str:
    """Remove accents but keep ü (güe/güi sounds the u)."""
    s = s.replace("ü", "\0")
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return unicodedata.normalize("NFC", s).replace("\0", "ü")


def _cons(s: str) -> str:
    """Spelling of consonant sounds -> one symbol per sound (g/j, c/z/qu, gu)."""
    s = s.replace("gü", "Gw")
    s = re.sub(r"gu(?=[ei])", "G", s)
    s = re.sub(r"gu(?=[ao])", "Gw", s)
    s = re.sub(r"g(?=[ei])", "X", s)
    s = s.replace("g", "G").replace("j", "X")
    s = re.sub(r"qu(?=[ei])", "K", s)
    s = re.sub(r"c(?=[ei])", "S", s)
    return s.replace("c", "K").replace("z", "S")


def _vow(s: str) -> str:
    """y between vowels = i; ñ/ll swallow a following i."""
    s = re.sub(r"(?<=[aeiou])y(?=[aeiou])", "i", s)
    s = re.sub(r"(?<=ñ)i(?=[aeo])", "", s)
    return re.sub(r"(?<=ll)i(?=[aeo])", "", s)


def _phon(s: str) -> str:
    return _vow(_cons(_strip_accents(s.lower())))


def _sounds_regular(form: str, lemma: str, ending: str) -> bool:
    """Does `form` sound like lemma[:-2] + `ending` (the regular formation)?"""
    stem = _cons(_strip_accents(lemma))[:-2]  # the stem as pronounced in the infinitive
    return _phon(form) == _vow(stem + _strip_accents(ending))


def _regular_endings(end: str, tense: str, person: str) -> tuple[str, ...]:
    """Regular endings of one table cell, relative to lemma[:-2] (futuro and
    condicional: relative to the infinitive's ar/er/ir). () = no verdict."""
    if end not in ("ar", "er", "ir"):
        return ()
    if tense == "part":
        return ("ado" if end == "ar" else "ido",)
    if tense == "ger":
        return ("ando" if end == "ar" else "iendo",)
    if tense == "imp_aff":
        e = _IMP_ENDINGS[end].get(person)
        return (e,) if e else ()
    if person not in PERSONS:
        return ()
    idx = PERSONS.index(person)
    if tense in ("ind_pres", "ind_pret", "ind_impf"):
        return (_ENDINGS[(tense, end)][idx],)
    if tense == "ind_fut":
        return (end + _FUT_ENDINGS[idx],)
    if tense == "ind_cond":
        return (end + _COND_ENDINGS[idx],)
    if tense == "subj_pres":
        return (_SUBJ_PRES_ENDINGS[end][idx],)
    if tense == "subj_impf":
        return tuple(e[idx] for e in _SUBJ_IMPF_ENDINGS[end])
    return ()


def _cell_regular(form: str, lemma: str, tense: str, person: str) -> bool | None:
    """True/False: does this cell sound regular? None = no verdict (not an
    -ar/-er/-ir verb, unknown tense/person)."""
    endings = _regular_endings(_strip_accents(lemma[-2:]), tense, person)
    if not endings or not form:
        return None
    return any(_sounds_regular(form, lemma, e) for e in endings)


def _row_irregular_persons(lemma: str, tense: str, forms: dict) -> list[str]:
    """Persons (given order) of {person: form} that sound irregular."""
    return [p for p, f in forms.items() if _cell_regular(f, lemma, tense, p) is False]


def irregular_persons(lemma: str, tense: str) -> list[str]:
    """Persons (PERSONS order) whose lexicon form does not sound regular, for a
    tense of IRREGULAR_CARD_TENSES. imp_aff only has 2s/3s/1p/2p/3p; part/ger
    answer [""] when irregular, else []. Reflexive verbs are judged by the base
    verb. Persons the lexicon lacks are skipped. Never raises."""
    try:
        if tense not in IRREGULAR_CARD_TENSES:
            return []
        lemma = base_verb(lemma)
        if _strip_accents(lemma[-2:]) not in ("ar", "er", "ir"):
            return []
        if tense in NO_PERSON_TENSES:
            form = lexicon.form_for(lemma, tense, "", LANG)
            return [""] if _cell_regular(form or "", lemma, tense, "") is False else []
        persons = IMP_PERSONS if tense == "imp_aff" else PERSONS
        forms = {p: lexicon.form_for(lemma, tense, p, LANG) for p in persons}
        return _row_irregular_persons(lemma, tense, {p: f for p, f in forms.items() if f})
    except Exception as e:
        logger.debug("irregular_persons(%r, %r) failed — %s", lemma, tense, e)
        return []


# Persons a form card may ask, per tense (#1706): the Imperativo card only asks
# the tú form — usted/nosotros/ustedes are the Presente de subjuntivo, which
# has its own cards already, and vosotros is practically never used.
CARD_PERSONS = {"imp_aff": ("2s",)}


def _unregular(lemma: str, tense: str, row: list[str]) -> str:
    return unregular_note(_row_irregular_persons(
        lemma, tense, {p: f for p, f in zip(PERSONS, row) if f}))


def _stem_change(lemma: str, row: list[str]) -> str | None:
    """Detect e→ie / o→ue / e→i in the present (3rd person singular)."""
    reg = regular_form(lemma, "ind_pres", "3s")
    if not reg or len(row) < 3:
        return None
    stem, ending = lemma[:-2], reg[len(lemma) - 2:]
    got = row[2].lower()
    for old, new, label in (("e", "ie", "e→ie"), ("o", "ue", "o→ue"), ("e", "i", "e→i")):
        i = stem.rfind(old)
        if i >= 0 and got == stem[:i] + new + stem[i + 1:] + ending:
            return label
    return None


def pattern_note(lemma: str, tense: str, row: list[str]) -> str:
    """German note for one form card. `row` = the six forms in PERSONS order
    (None/"" for a missing one); imp_aff/part/ger read the lexicon instead."""
    if tense == "imp_aff":
        parts = []
        for p in irregular_persons(lemma, tense):
            if p not in CARD_PERSONS[tense]:
                continue
            form = lexicon.form_for(base_verb(lemma), tense, p, LANG)
            parts.append(f"{form} ({_IMP_LABEL_DE[p]})")
        return ("Unregelmäßiger Imperativ: " + ", ".join(parts) + "." if parts
                else "Regelmäßiger Imperativ.")
    if tense in NO_PERSON_TENSES:
        form = lexicon.form_for(base_verb(lemma), tense, "", LANG) or ""
        irregular = bool(irregular_persons(lemma, tense))
        if tense == "part":
            if not irregular:
                return "Regelmäßiges Partizip."
            return f"Unregelmäßiges Partizip: {form} (he {form} …)."
        return (f"Unregelmäßiges Gerundio: {form}." if irregular
                else "Regelmäßiges Gerundio.")
    if tense == "perf":
        part = row[0].split()[-1] if row and row[0] else ""
        if part and _cell_regular(part, lemma, "part", "") is False:
            return f"Unregelmäßiges Partizip: {part} (haber + Partizip)."
        return "Regelmäßig in dieser Zeit (haber + Partizip)."
    if tense == "subj_pres":
        return "Subjuntivo: Stamm von der 1. Sg. (yo) des Indikativs abgeleitet."
    if tense == "subj_impf":
        return "Subjuntivo Imperfecto: Stamm von der 3. Pl. Indefinido (-ron → -ra/-ras/…)."
    if tense in ("ind_pres", "ind_pret", "ind_impf", "ind_fut"):
        forms = {p: f for p, f in zip(PERSONS, row) if f}
        if not _row_irregular_persons(lemma, tense, forms):
            return "Regelmäßig in dieser Zeit."
        if len(forms) < len(PERSONS):  # incomplete row: only the generic note is safe
            return _unregular(lemma, tense, row)
    if tense == "ind_pret":
        reg1 = (regular_form(lemma, tense, "1s") or "").lower()
        first = row[0].lower()
        if lemma in ("ser", "ir"):
            return ("ser und ir haben dasselbe Indefinido: "
                    "fui, fuiste, fue, fuimos, fuisteis, fueron.")
        if len(first) < 3:
            # vi/di: monosyllables lose the accent; not a pretérito fuerte.
            note = f"Einsilbige Formen ohne Akzent ({row[0]}, {row[2]})."
            if lemma == "dar":
                note += " dar konjugiert wie ein -er/-ir-Verb (di, diste, dio …)."
            return note
        if first.endswith("e") and first != reg1:
            note = ("Starkes Indefinido (pretérito fuerte): unbetonte Endungen -e, -iste, -o, "
                    "-imos, -isteis, -ieron.")
            if row[5].lower().endswith("eron") and not row[5].lower().endswith("ieron"):
                note += " 3. Pl. auf -eron."
            return note
        return _unregular(lemma, tense, row)
    if tense == "ind_pres":
        parts = []
        reg1 = regular_form(lemma, tense, "1s") or ""
        if row[0].lower().endswith("go") and not reg1.endswith("go"):
            parts.append("yo-Form auf -go.")
        elif row[0].lower().endswith("zco") and not reg1.endswith("zco"):
            parts.append("yo-Form auf -zco.")
        change = _stem_change(lemma, row)
        if change:
            parts.append(f"Stammwechsel {change} (nicht in nosotros/vosotros).")
        if parts:
            return " ".join(parts)
        return _unregular(lemma, tense, row)
    if tense == "ind_fut":
        stem = row[0][:-1] if row[0].endswith("é") else row[0]
        return f"Unregelmäßiger Futurstamm: {stem}- (Endungen regelmäßig)."
    if tense == "ind_impf":
        return "Nur ser, ir und ver haben ein unregelmäßiges Imperfecto."
    if tense == "ind_cond":
        first = row[0].lower() if row and row[0] else ""
        if not first.endswith("ía"):
            return _unregular(lemma, tense, row)
        if first == lemma.lower() + "ía":
            return "Regelmäßig in dieser Zeit (Infinitiv + -ía, -ías …)."
        return (f"Unregelmäßiger Condicionalstamm: {first[:-2]}- "
                "(wie im Futuro, Endungen -ía, -ías, -ía, -íamos, -íais, -ían).")
    return ""


# Tenses whose regularity follows another tense's (the lexicon-based
# irregular_tenses() only covers FORM_CARD_TENSES).
DERIVED_TENSE = {"ind_cond": "ind_fut", "subj_pres": "ind_pres", "subj_impf": "ind_pret"}


_PERSON_PRONOUNS = {
    "yo": "1s", "tu": "2s", "el": "3s", "ella": "3s", "usted": "3s",
    "nosotros": "1p", "nosotras": "1p", "vosotros": "2p", "vosotras": "2p",
    "ellos": "3p", "ellas": "3p", "ustedes": "3p",
}


def tense_code_for_label(label) -> str | None:
    """Map a free-text conjugation tense label ("Pretérito indefinido",
    "Imperfecto de subjuntivo", …) to a slot tense code; None for tenses that
    are never drilled (Participio, Gerundio, Imperativo, pluscuamperfecto,
    compound/perfect subjunctive, future perfect, …). Never raises."""
    try:
        s = norm_label(label)
        if not s or "pluscuamperfecto" in s or "anterior" in s or "compuesto" in s:
            return None
        if "progresivo" in s or "continuo" in s:
            return "prog"
        perfecto = re.search(r"\bperfecto\b", s) is not None  # not "imperfecto"
        if "subjuntivo" in s:
            if perfecto or "futuro" in s:
                return None
            if "imperfecto" in s or "preterito" in s:
                return "subj_impf"
            return "subj_pres"
        if "imperativo" in s:
            return None
        if perfecto:
            return None if ("futuro" in s or "condicional" in s) else "perf"
        if "indefinido" in s or ("preterito" in s and "imperfecto" not in s):
            return "ind_pret"
        if "imperfecto" in s:
            return "ind_impf"
        if "futuro" in s:
            return "ind_fut"
        if "condicional" in s:
            return "ind_cond"
        if "presente" in s:
            return "ind_pres"
        return None
    except Exception:
        return None


def person_code_for_label(label) -> str | None:
    """"yo" -> "1s", "él/ella/usted" -> "3s", "nosotros/as" -> "1p", … None if
    the label is not a person pronoun. Never raises."""
    try:
        tokens = re.split(r"[\s/]+", norm_label(label))
        return _PERSON_PRONOUNS.get(tokens[0]) if tokens else None
    except Exception:
        return None


def base_verb(lemma: str) -> str:
    """Lower-cased infinitive; reflexive -arse/-erse/-irse loses the "se"
    (same rule as verb_regularity)."""
    lemma = (lemma or "").strip().lower()
    # irse (4 letters) and reírse/oírse (accented) are reflexive too
    if len(lemma) >= 4 and _strip_accents(lemma).endswith(("arse", "erse", "irse")):
        lemma = lemma[:-2]
    return lemma


_PRONOUN_PREFIXES = ("me ", "te ", "se ", "nos ", "os ")


def _label_tense_code(label) -> str | None:
    s = norm_label(label)
    if s.startswith("participio"):
        return "part"
    if s.startswith("gerundio"):
        return "ger"
    if s.startswith("imperativo"):
        return None if "negativ" in s else "imp_aff"
    return tense_code_for_label(label)


def form_is_irregular(lemma: str, tense_label, person_label, form) -> bool | None:
    """Does this one conjugation-table cell sound different from the regular
    formation (#1537, #1539)? True/False, or None when there is no verdict
    (not Spanish, unknown tense such as the negative imperative, not an
    -ar/-er/-ir verb).

    Pronunciation only, like irregular_persons(): resuelvo, tengo, traiga are
    irregular; busqué, cojo, leyó are not. Perfecto = haber + participle:
    irregular iff the participle is. Reflexive verbs are judged by the base
    verb with the pronoun stripped. Cells listing variants ("resolviera /
    resolviese") are irregular if any variant is. Never raises."""
    try:
        reflexive = base_verb(lemma) != (lemma or "").strip().lower()
        lemma = base_verb(lemma)
        tense = _label_tense_code(tense_label)
        if tense is None:
            return None
        person = person_code_for_label(person_label) if person_label else ""
        if tense in NO_PERSON_TENSES:
            person = ""
        text = (form or "").strip().lower()
        variants = [v.strip() for v in re.split(r"[/,]", text) if v.strip()]
        if tense == "imp_aff" and reflexive and person:
            # quéjate carries the pronoun at the end: judge the bare imperative
            bare = lexicon.form_for(lemma, tense, person, LANG)
            variants = [bare] if bare else []
        if not variants:
            return None
        verdicts = []
        for v in variants:
            for pron in _PRONOUN_PREFIXES:
                if v.startswith(pron):
                    v = v[len(pron):]
                    break
            if tense == "perf":  # haber + participle: only the participle can be irregular
                verdict = _cell_regular(v.split()[-1], lemma, "part", "")
            elif tense == "prog":  # estar + gerund: only the gerund can be irregular
                verdict = _cell_regular(v.split()[-1], lemma, "ger", "")
            else:
                verdict = _cell_regular(v, lemma, tense, person or "")
            if verdict is None:
                return None
            verdicts.append(verdict)
        return not all(verdicts)
    except Exception:
        return None


def is_reflexive(word: str) -> bool:
    """quejarse: an infinitive with attached "se" (#1301)."""
    w = (word or "").strip().lower()
    return len(w.split()) == 1 and w.endswith("se") and len(w) > 4


def is_verb(word: str) -> bool:
    """Is this single word an infinitive the lexicon can conjugate? A reflexive
    one is judged by its base verb."""
    w = word[:-2] if is_reflexive(word) else word
    info = lexicon.lemma_info(w, LANG)
    if not info or info.get("pos") != "v":
        return False
    return lexicon.form_for(w, "ind_pres", "1s", LANG) is not None


def has_verb_pos(lemma: str) -> bool:
    info = lexicon.lemma_info(base_verb(lemma), LANG)
    return bool(info) and info.get("pos") == "v"
