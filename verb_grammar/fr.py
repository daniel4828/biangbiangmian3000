"""French verb grammar (#1717). See verb_grammar/__init__.py for the interface.

Reflexive infinitives are two words or elided: "se souvenir", "s'asseoir".
"Regular" means: the form follows from the textbook rule (verbs in -er like
parler, -ir like finir, -re like vendre; Imparfait and Subjonctif from the
Présent, Futur from the infinitive). Only the SOUND counts, as in Spanish
(#1539): mangeons, commençons, achète, appelle, paie are regular.
"""
import logging
import re

import lexicon

from .common import PERSONS, SEP, norm_label, unaccent, unregular_note

logger = logging.getLogger(__name__)

LANG = "fr"

# --- Prompt texts -------------------------------------------------------------

TENSE_EN = {
    "ind_pres": "Présent (present)",
    "ind_pret": "Passé simple (literary past)",
    "ind_impf": "Imparfait (imperfect)",
    "ind_fut": "Futur simple (simple future)",
    "ind_cond": "Conditionnel présent (conditional)",
    "perf": "Passé composé (avoir/être + past participle; with être the subject must be "
            "masculine so that the participle agrees exactly as given)",
    "fut_prox": "Futur proche (aller + infinitive, a near or planned future)",
    "subj_pres": "Subjonctif présent (present subjunctive — the sentence needs a trigger "
                 "such as 'il faut que', 'je veux que', 'pour que', 'bien que')",
    "subj_impf": "Subjonctif imparfait (literary)",
    "imp_aff": "Impératif (affirmative command addressed to someone, without subject "
               "pronoun — use the form exactly as given)",
    "imp_neg": "Impératif négatif (negative command 'ne … pas', without subject pronoun — "
               "use the words exactly as given, e.g. Ne parle pas !)",
    "part": "Participe passé (past participle)",
    "ger": "Participe présent (present participle)",
}

IMP_PERSON_EN = {"2s": "tu", "1p": "nous (let's …)", "2p": "vous (plural or polite)"}

TENSE_CONTEXT = {
    "ind_pres": "a habitual or current action — e.g. normalement, maintenant, chaque jour",
    "perf": "one completed event in the past — include a marker such as hier, ce matin, "
            "lundi dernier, en 2019, il y a deux ans, soudain, une fois, déjà",
    "ind_impf": "a past habit, ongoing background or state (not a completed event) — "
                "include a marker such as toujours, chaque été, quand j'étais petit, "
                "avant, tous les jours, pendant que, d'habitude",
    "fut_prox": "something planned or about to happen — include a marker such as ce soir, "
                "tout de suite, dans cinq minutes, bientôt",
    "ind_fut": "a future event, promise or prediction that is further away — include a "
               "marker such as l'année prochaine, un jour, dans dix ans, quand tu seras grand",
    "ind_cond": "a hypothetical or polite wish — e.g. with si + imparfait, j'aimerais, à ta place",
    "subj_pres": "a subjunctive trigger such as il faut que, je veux que, pour que, bien que, "
                 "je suis content que",
    "imp_aff": "a direct request or instruction in dialogue, e.g. … , s'il te plaît !; "
               "vous = several people or polite address, nous = let's …",
    "imp_neg": "a direct prohibition or warning in dialogue, e.g. Ne … pas !; "
               "vous = several people or polite address, nous = let's not …",
    "part": "the past participle in the passé composé (j'ai … / je suis …) or as an adjective",
    "ger": "a simultaneous action: en + participe présent",
}

TENSE_CUE_DE = {
    "ind_pres": "Präsens; keep markers like normalerweise, jetzt, jeden Tag",
    "perf": "one completed event: the German must contain a concrete time marker (gestern, "
            "heute Morgen, letzten Montag, 2019, vor zwei Jahren, plötzlich, einmal, schon …) "
            "so it clearly reads as one finished event, never as a habit or background",
    "ind_impf": "a habit, repeated action, ongoing background or past state: the German "
                "must make that explicit (früher, damals, immer, jeden Sommer, als Kind, "
                "gerade, während …) so it never reads as one completed event",
    "fut_prox": "a plan or something about to happen: German gleich / heute Abend / bald + "
                "Präsens or 'werde gleich …', so it reads as near and already decided",
    "ind_fut": "Futur with werden plus a marker of a distant future (nächstes Jahr, eines "
               "Tages, in zehn Jahren …) so it never reads as something about to happen",
    "ind_cond": "Konjunktiv II with würde / hätte / wäre",
    "subj_pres": "keep the trigger clearly visible (es muss sein, dass; ich will, dass; "
                 "damit; obwohl …)",
    "imp_aff": "German imperative matching the addressee: du-form (Komm!) for tu, "
               "Kommt! / Kommen Sie! for vous, 'Lass uns …' for nous",
    "imp_neg": "negated German imperative matching the addressee: Komm nicht! / Kommt "
               "nicht! / Kommen Sie nicht! / Lass uns nicht …",
    "part": "Perfekt oder Partizip als Adjektiv",
    "ger": "gleichzeitige Handlung: während, indem, beim …",
}

# --- Form cards ---------------------------------------------------------------

# Tenses irregular_tenses() looks at, and the ones that get a form card. No
# Conditionnel (same stem as the Futur simple) and no Passé composé (the
# participle card stands for it).
FORM_CARD_TENSES = ("ind_pres", "ind_impf", "ind_fut", "subj_pres")
IRREGULAR_CARD_TENSES = ("ind_pres", "ind_impf", "ind_fut", "subj_pres", "imp_aff", "part")
PARSE_TENSES = IRREGULAR_CARD_TENSES + ("ind_cond", "perf")
# The imperative has tu/nous/vous only. Just four verbs have an irregular one
# (être, avoir, savoir, vouloir), so their cards ask all of them (veuillez!).
IMP_PERSONS = ("2s", "1p", "2p")
CARD_PERSONS: dict[str, tuple] = {}
NO_PERSON_TENSES = ("part", "ger")
DERIVED_TENSE = {"ind_cond": "ind_fut"}

_IMP_LABEL = {"2s": "tu", "1p": "nous", "2p": "vous"}

# --- Auxiliary, pronouns, elision ----------------------------------------------

_AVOIR_PRES = {"1s": "ai", "2s": "as", "3s": "a", "1p": "avons", "2p": "avez", "3p": "ont"}
_ETRE_PRES = {"1s": "suis", "2s": "es", "3s": "est", "1p": "sommes", "2p": "êtes", "3p": "sont"}
_ALLER_PRES = {"1s": "vais", "2s": "vas", "3s": "va", "1p": "allons", "2p": "allez", "3p": "vont"}

# Closed class: verbs that build the passé composé with être (in their normal,
# intransitive use — "je suis monté", although "j'ai monté l'escalier").
ETRE_VERBS = frozenset("""
    aller venir devenir redevenir revenir parvenir survenir intervenir provenir advenir
    arriver partir repartir entrer rentrer sortir ressortir monter remonter descendre
    redescendre tomber retomber rester retourner passer repasser naître renaître mourir
    décéder apparaître réapparaître demeurer échoir
""".split())

_REFLEXIVE = {"1s": "me", "2s": "te", "3s": "se", "1p": "nous", "2p": "vous", "3p": "se"}
# Stressed pronoun after an affirmative imperative: souviens-toi
_REFLEXIVE_IMP = {"2s": "toi", "1p": "nous", "2p": "vous"}
_REFLEXIVE_HEAD = re.compile(r"^(?:se\s+|s['’]\s*)(?=\S)")

# Words with h aspiré: no elision (se heurter, le héros). Every other h is mute
# (s'habiller, l'homme, l'héroïne, l'haleine). Beginnings of words.
_H_ASPIRE = re.compile("^(?:" + "|".join("""
    hach haddock hagard hai haï haler halet halèt hall(?!uc) halo$ halte hamac hamburger
    hameau hammam hampe hamster hanch hand hangar hanneton hant happ harangu haras harcel
    harcèl hard harem hareng hargn haricot harnach harnais harp hasard hât hauss haut havr
    heaum hennir hériss hernie héron héros$ hers heurt hêtr hibou hideu hiérarch hi-fi high
    hip- hippie hiss hit hobby hoch hockey hold holland homard hongr hont hoquet hord hors
    hot- hotte houbl houe houle houpp hourra houspill housse houx hublot huch hue hué huit
    hulul hurl hussard hutt""".split()) + ")")
_VOWELS = "aeiouœæ"


def elides(word: str) -> bool:
    """Does a preceding me/te/se/ne/le/je lose its vowel before `word`?"""
    w = (word or "").lower()
    if not w:
        return False
    first = unaccent(w[0])
    if first == "y":
        return False  # le yaourt
    if first in _VOWELS:
        return True
    return w[0] == "h" and not _H_ASPIRE.match(w)


def _before(pronoun: str, rest: str) -> str:
    """"me" + "asseoir" -> "m'asseoir"; "me" + "lever" -> "me lever"."""
    if pronoun in ("me", "te", "se", "ne") and elides(rest):
        return f"{pronoun[0]}'{rest}"
    return f"{pronoun} {rest}"


def is_reflexive(word: str) -> bool:
    return bool(_REFLEXIVE_HEAD.match((word or "").strip().lower()))


def base_verb(lemma: str) -> str:
    """Lower-cased infinitive without the reflexive pronoun: "s'asseoir" -> "asseoir"."""
    return _REFLEXIVE_HEAD.sub("", (lemma or "").strip().lower())


def has_verb_pos(lemma: str) -> bool:
    """Is the headword a verb? Homographs that are mostly nouns (dîner, rire) only
    count with a reflexive pronoun, which nouns cannot have (se coucher)."""
    info = lexicon.lemma_info(base_verb(lemma), LANG)
    return bool(info) and (info.get("pos") == "v" or is_reflexive(lemma))


def _conjugates(base: str) -> bool:
    # 3s: impersonal verbs (falloir, pleuvoir) have no je
    return any(lexicon.form_for(base, "ind_pres", p, LANG) for p in ("1s", "3s"))


def is_verb(word: str) -> bool:
    """Is this one infinitive (plain or reflexive) the lexicon can conjugate?"""
    base = base_verb(word)
    return len(base.split()) == 1 and has_verb_pos(word) and _conjugates(base)


def expression_parts(word: str) -> dict | None:
    """Split a multi-word verb expression: "avoir besoin de" -> head "avoir", rest
    "besoin"; "se rendre compte de qch" -> head "se rendre", rest "compte"; "se
    souvenir de" -> rest "de". None for anything else, a bare reflexive
    infinitive included. {"head", "clitic": "", "rest", "persons"}. Never raises."""
    try:
        if not word or SEP in word:
            return None
        import expressions
        w = word.strip().lower().replace("’", "'")
        reflexive = is_reflexive(w)
        tokens = base_verb(w).split()
        if len(tokens) < 2:
            return None
        info = lexicon.lemma_info(tokens[0], LANG)
        if not info or not _conjugates(tokens[0]) or not (
                info.get("pos") == "v" or reflexive):
            return None
        placeholders = expressions._PLACEHOLDERS[LANG]
        preps = expressions._PREPOSITIONS[LANG]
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
        # A predicative adjective right after the verb agrees with the subject
        # (être fatigué): only the singular keeps its form.
        persons = None
        if (lexicon.lemma_info(rest[0], LANG) or {}).get("pos") == "adj":
            persons = ["1s", "2s", "3s"]
        head = _before("se", tokens[0]) if reflexive else tokens[0]
        return {"head": head, "clitic": "", "rest": " ".join(rest), "persons": persons}
    except Exception:
        return None


def uses_etre(lemma: str) -> bool:
    """Passé composé with être: the closed class and every reflexive verb."""
    return is_reflexive(lemma) or base_verb(lemma) in ETRE_VERBS


def _perfect(base: str, person: str, etre: bool) -> str | None:
    part = lexicon.form_for(base, "part", "", LANG)
    if not part:
        return None
    if not etre:
        aux = lexicon.form_for("avoir", "ind_pres", person, LANG) or _AVOIR_PRES.get(person)
        return f"{aux} {part}" if aux else None
    aux = lexicon.form_for("être", "ind_pres", person, LANG) or _ETRE_PRES.get(person)
    # être: the participle agrees with the (masculine) subject — ils sont venus
    if person in ("1p", "2p", "3p") and not part.endswith(("s", "x")):
        part += "s"
    return f"{aux} {part}" if aux else None


def target_form(lemma: str, tense: str, person: str) -> str | None:
    """The exact string a sentence must contain for this slot, without subject
    pronoun, or None: "parle", "ai parlé", "sommes venus", "me souviens",
    "t'es levé", "vais m'asseoir", "souviens-toi", "ne te lève pas"."""
    try:
        lemma = (lemma or "").strip().lower().replace("’", "'")
        parts = expression_parts(lemma)
        if parts:  # conjugate the head, keep the rest
            if not person or (parts["persons"] and person not in parts["persons"]):
                return None
            head = target_form(parts["head"], tense, person)
            return f"{head} {parts['rest']}" if head else None
        base, reflexive = base_verb(lemma), is_reflexive(lemma)
        if tense in NO_PERSON_TENSES:
            return lexicon.form_for(base, tense, "", LANG)
        if person not in PERSONS:
            return None
        pronoun = _REFLEXIVE[person] if reflexive else ""
        if tense == "fut_prox":
            if not _conjugates(base) or not (
                    lexicon.form_for(base, "ind_pres", person, LANG)):
                return None  # impersonal verbs: il va falloir only
            aux = lexicon.form_for("aller", "ind_pres", person, LANG) or _ALLER_PRES[person]
            return f"{aux} {_before(pronoun, base) if pronoun else base}"
        if tense == "perf":
            if not lexicon.form_for(base, "ind_pres", person, LANG):
                return None
            form = _perfect(base, person, uses_etre(lemma))
        elif tense in ("imp_aff", "imp_neg"):
            # Verbs that are only used reflexively have no entry: souviens-toi
            form = lexicon.form_for(base, "imp_aff", person, LANG) or (
                regular_form(base, "imp_aff", person) if reflexive else None)
        else:
            form = lexicon.form_for(base, tense, person, LANG)
        if not form:
            return None
        if tense == "imp_aff":
            return f"{form}-{_REFLEXIVE_IMP[person]}" if reflexive else form
        if pronoun:
            form = _before(pronoun, form)
        if tense == "imp_neg":
            # "ne t'assieds pas": ne elides only before the next word itself
            return f"{_before('ne', form)} pas"
        return form
    except Exception:
        return None


# --- Regular formation -----------------------------------------------------------

_PRES_ENDINGS = {"er": ("e", "es", "e", "ons", "ez", "ent"),
                 "ir": ("s", "s", "t", "ssons", "ssez", "ssent"),  # after the i/ï
                 "re": ("s", "s", "t", "ons", "ez", "ent")}
_IMPF_ENDINGS = ("ais", "ais", "ait", "ions", "iez", "aient")
_FUT_ENDINGS = ("ai", "as", "a", "ons", "ez", "ont")
_SUBJ_ENDINGS = ("e", "es", "e", "ions", "iez", "ent")


def verb_class(base: str) -> str | None:
    """"er" | "ir" | "re" | "oir" by the infinitive ending."""
    end = unaccent(base)
    if end.endswith("oir"):
        return "oir"
    return end[-2:] if len(end) > 2 and end[-2:] in ("er", "ir", "re") else None


def _present_stem(base: str, person: str, ending: str) -> str | None:
    form = lexicon.form_for(base, "ind_pres", person, LANG)
    return form[:-len(ending)] if form and form.endswith(ending) else None


def _join(stem: str, ending: str) -> str:
    """Attach an ending to a Présent stem, keeping the spelling of the sound:
    mange- + ions -> mangions, commenç- + iez -> commenciez."""
    if ending[0] in "ei":
        if stem.endswith("ge"):
            stem = stem[:-1]
        elif stem.endswith("ç"):
            stem = stem[:-1] + "c"
    return stem + ending


def regular_form(lemma: str, tense: str, person: str) -> str | None:
    """Rule-based form of an infinitive; None when the rule gives none (-oir verbs
    in the Présent, unknown endings, tenses that are never drilled). Imparfait,
    Subjonctif, Impératif and Participe présent are built on the verb's own
    Présent, as taught. Never raises."""
    try:
        base = base_verb(lemma)
        cls = verb_class(base)
        if not cls:
            return None
        if tense == "part":
            if cls == "er":
                return base[:-2] + "é"
            if cls == "ir":
                return base[:-1]
            stem = base[:-3] if cls == "oir" else base[:-2]
            return stem if stem.endswith("u") else stem + "u"
        if tense == "ger":
            stem = _present_stem(base, "1p", "ons")
            return stem + "ant" if stem else None
        if person not in PERSONS:
            return None
        idx = PERSONS.index(person)
        if tense == "ind_pres":
            if cls == "oir":
                return None
            stem = base[:-1] if cls == "ir" else base[:-2]
            ending = _PRES_ENDINGS[cls][idx]
            if cls == "re" and person == "3s" and stem.endswith(("d", "t", "c")):
                ending = ""  # il vend, il met, il vainc
            return stem + ending
        if tense == "ind_impf":
            stem = _present_stem(base, "1p", "ons")
            return _join(stem, _IMPF_ENDINGS[idx]) if stem else None
        if tense in ("ind_fut", "ind_cond"):
            stem = base[:-1] if cls == "re" else base
            return stem + (_FUT_ENDINGS if tense == "ind_fut" else _IMPF_ENDINGS)[idx]
        if tense == "subj_pres":
            stem = (_present_stem(base, "1p", "ons") if person in ("1p", "2p")
                    else _present_stem(base, "3p", "ent"))
            return _join(stem, _SUBJ_ENDINGS[idx]) if stem else None
        if tense in ("imp_aff", "imp_neg"):
            if person not in IMP_PERSONS:
                return None
            form = lexicon.form_for(base, "ind_pres", person, LANG)
            # parle, ouvre, va: no -s
            if form and person == "2s" and form.endswith(("es", "vas")):
                form = form[:-1]
            return form
        return None
    except Exception:
        return None


def _phon(s: str, cls: str) -> str:
    """Rough "sound spelling": equal results = the difference is spelling only."""
    s = s.lower().replace("œ", "oe").replace("ç", "s").replace("ï", "1")
    s = unaccent(s)
    s = re.sub(r"ge(?=[aoui])", "j", s)
    s = re.sub(r"g(?=[eiy])", "j", s)
    s = re.sub(r"c(?=[eiy])", "s", s)
    s = s.replace("qu", "c")
    if cls == "er":  # appelle/appeler, paie/payer
        s = re.sub(r"([bcdfglmnprt])\1", r"\1", s).replace("y", "i")
    return s


def _sounds_like(form: str, reg: str, cls: str, tense: str, person: str) -> bool:
    a, b = _phon(form, cls), _phon(reg, cls)
    if cls == "re" and tense == "ind_pres" and person in ("1s", "2s", "3s"):
        # silent final consonants: mets/metts, crains/crainds, vainc/vainct
        a, b = (re.sub(r"[cdpst]+$", "", x) for x in (a, b))
    return a == b


def _cell_regular(form: str, base: str, tense: str, person: str) -> bool | None:
    """True/False: does this cell sound regular? None = no verdict."""
    cls = verb_class(base)
    if not cls or not form:
        return None
    if base == "être" and tense in ("ind_pres", "ind_impf", "subj_pres"):
        return False  # no rule applies; "es"/"êts" only look alike
    reg = regular_form(base, tense, person)
    if reg is not None and tense == "ind_pres" and person == "1p":
        # mangeons, commençons: spelling only
        reg = re.sub(r"(?<=g)ons$", "eons", reg) if base.endswith("ger") else (
            re.sub(r"cons$", "çons", reg) if base.endswith("cer") else reg)
    if reg is None:
        # The rule starts from nous -ons / ils -ent; a verb whose Présent does
        # not end like that (vont, font, ont) has its own Subjonctif.
        if tense == "subj_pres" and lexicon.form_for(
                base, "ind_pres", "1p" if person in ("1p", "2p") else "3p", LANG):
            return False
        # -oir verbs have no model in the Présent; the Subjonctif of a verb
        # without an ils-form (falloir: faille) has nothing to derive from
        return False if cls == "oir" and tense in ("ind_pres", "subj_pres") else None
    return _sounds_like(form, reg, cls, tense, person)


def irregular_persons(lemma: str, tense: str) -> list[str]:
    """Persons whose lexicon form does not sound regular, for a tense of
    IRREGULAR_CARD_TENSES; [""] for an irregular participle. Never raises."""
    try:
        if tense not in IRREGULAR_CARD_TENSES:
            return []
        base = base_verb(lemma)
        persons = ("",) if tense in NO_PERSON_TENSES else (
            IMP_PERSONS if tense == "imp_aff" else PERSONS)
        return [p for p in persons if _cell_regular(
            lexicon.form_for(base, tense, p, LANG) or "", base, tense, p) is False]
    except Exception as e:
        logger.debug("irregular_persons(%r, %r) failed — %s", lemma, tense, e)
        return []


# --- Notes -------------------------------------------------------------------------

def _stems(base: str, tense: str) -> str:
    """"aill-/all-": the stems of je and nous in the Subjonctif."""
    je = lexicon.form_for(base, tense, "1s", LANG) or lexicon.form_for(base, tense, "3s", LANG) or ""
    nous = lexicon.form_for(base, tense, "1p", LANG) or ""
    found = [je[:-1] if je.endswith("e") else je,
             nous[:-4] if nous.endswith("ions") else nous]
    return "/".join(f"{s}-" for s in dict.fromkeys(s for s in found if s))


def pattern_note(lemma: str, tense: str, row: list[str]) -> str:
    """German note for one form card (`row` = the six forms, unused: the notes
    read the lexicon)."""
    base = base_verb(lemma)
    irregular = irregular_persons(lemma, tense)
    if tense == "imp_aff":
        if not irregular:
            return "Regelmäßiger Impératif."
        forms = [f"{lexicon.form_for(base, tense, p, LANG)} ({_IMP_LABEL[p]})" for p in irregular]
        return "Unregelmäßiger Impératif (vom Subjonctif): " + ", ".join(forms) + "."
    if tense in ("part", "perf"):
        part = lexicon.form_for(base, "part", "", LANG) or ""
        kind = "Unregelmäßiges" if irregular_persons(lemma, "part") else "Regelmäßiges"
        perfect = target_form(lemma, "perf", "1s") or target_form(lemma, "perf", "3s") or ""
        return f"{kind} Partizip: {part} ({perfect} …)."
    if not irregular:
        return "Regelmäßig in dieser Zeit."
    if tense == "ind_impf":
        return "Nur être hat ein unregelmäßiges Imparfait (Stamm ét-, Endungen regelmäßig)."
    if tense in ("ind_fut", "ind_cond"):
        je = (lexicon.form_for(base, "ind_fut", "1s", LANG) or "")[:-2] \
            or (lexicon.form_for(base, "ind_fut", "3s", LANG) or "")[:-1]
        return (f"Unregelmäßiger Futurstamm: {je}- (Endungen regelmäßig; "
                "derselbe Stamm im Conditionnel).")
    if tense == "subj_pres":
        return f"Subjonctif mit eigenem Stamm: {_stems(base, tense)} (nicht vom Présent abgeleitet)."
    from . import fr_patterns  # lazy: fr_patterns imports this module
    note = fr_patterns.present_note(base)
    return note or unregular_note(irregular)


# Same labels and order as the tables the AI writes for new French verbs.
_TABLE = (
    ("ind_pres", "présent"), ("ind_impf", "imparfait"), ("ind_fut", "futur simple"),
    ("ind_cond", "conditionnel présent"), ("perf", "passé composé"),
    ("subj_pres", "subjonctif présent"), ("imp_aff", "impératif"),
    ("part", "participe passé"), ("ger", "participe présent"),
)
_TABLE_PERSONS = {"1s": "je", "2s": "tu", "3s": "il/elle", "1p": "nous", "2p": "vous",
                  "3p": "ils/elles"}


def conjugation_table(lemma: str) -> list[dict]:
    """Full table from the lexicon, shaped like the stored rows ({tense, person,
    form, position}); [] when the verb is unknown. Never raises."""
    rows: list[dict] = []
    if not is_verb(lemma):
        return rows
    for tense, label in _TABLE:
        persons = ("",) if tense in NO_PERSON_TENSES else (
            IMP_PERSONS if tense == "imp_aff" else PERSONS)
        for p in persons:
            form = target_form(lemma, tense, p)
            if form:
                rows.append({"tense": label, "person": _TABLE_PERSONS.get(p, ""),
                             "form": form, "position": len(rows)})
    return rows


# --- Conjugation-table labels --------------------------------------------------------

_PERSON_PRONOUNS = {"je": "1s", "j'": "1s", "j": "1s", "tu": "2s", "il": "3s", "elle": "3s",
                    "on": "3s", "nous": "1p", "vous": "2p", "ils": "3p", "elles": "3p"}


def tense_code_for_label(label) -> str | None:
    """Map a conjugation-table label ("subjonctif présent", "futur simple") to a
    slot tense code; None for tenses that are never drilled, participles and the
    imperative. Never raises."""
    try:
        s = norm_label(label)
        if not s or "parfait" in s.replace("imparfait", "") or "anterieur" in s \
                or s.startswith(("participe", "gerondif", "infinitif", "imperatif")):
            return None
        if "subjonctif" in s:
            if "imparfait" in s:
                return "subj_impf"
            return None if "passe" in s else "subj_pres"
        if "conditionnel" in s:
            return None if "passe" in s else "ind_cond"
        if "futur" in s:
            return "fut_prox" if "proche" in s else "ind_fut"
        if "imparfait" in s:
            return "ind_impf"
        if "passe" in s:
            return "perf" if "compose" in s else "ind_pret" if "simple" in s else None
        return "ind_pres" if "present" in s else None
    except Exception:
        return None


def _label_tense_code(label) -> str | None:
    s = norm_label(label)
    if s.startswith("participe"):
        return "ger" if "present" in s else "part"
    if s.startswith("imperatif"):
        return None if ("negatif" in s or "passe" in s) else "imp_aff"
    return tense_code_for_label(label)


def person_code_for_label(label) -> str | None:
    """"je" -> "1s", "qu'il/elle" -> "3s", "que nous" -> "1p". Never raises."""
    try:
        s = re.sub(r"^qu(?:e\s+|['’]\s*)", "", norm_label(label).replace("’", "'"))
        tokens = re.split(r"[\s/(]+", s)
        return _PERSON_PRONOUNS.get(tokens[0]) if tokens else None
    except Exception:
        return None


_LEADING = re.compile(
    r"^(?:qu(?:e\s+|'))?(?:(?:je|tu|il/elle|ils/elles|il|elle|on|nous|vous|ils|elles)\s+|j')?"
    r"(?:(?:me|te|se|nous|vous)\s+|[mts]')?")


def form_is_irregular(lemma: str, tense_label, person_label, form) -> bool | None:
    """Does this conjugation-table cell sound different from the regular
    formation? None when there is no verdict. Subject and reflexive pronouns are
    ignored, a Passé composé is judged by its participle. Never raises."""
    try:
        base = base_verb(lemma)
        tense = _label_tense_code(tense_label)
        if tense is None:
            return None
        person = person_code_for_label(person_label) if person_label else ""
        if tense in NO_PERSON_TENSES:
            person = ""
        text = re.sub(r"\([^)]*\)", "", (form or "").strip().lower().replace("’", "'"))
        verdicts = []
        for v in (x.strip() for x in re.split(r"/|,", text)):
            if not v:
                continue
            if tense in ("perf", "part"):
                word = v.split()[-1]
                # agreement: allées -> allé (never turns an irregular form into a regular one)
                cands = {word, re.sub(r"s$", "", word), re.sub(r"es?$", "", word)}
                found = [_cell_regular(c, base, "part", "") for c in cands if c]
                verdict = None if None in found else any(found)
            elif tense == "fut_prox":
                verdict = True
            else:
                if tense == "imp_aff":
                    v = v.split("-")[0]
                elif len(v.split()) > 1 or "'" in v:
                    v = _LEADING.sub("", v)
                verdict = _cell_regular(v, base, tense, person or "")
            if verdict is None:
                return None
            verdicts.append(verdict)
        return not all(verdicts) if verdicts else None
    except Exception:
        return None
