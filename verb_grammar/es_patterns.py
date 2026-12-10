"""Spanish conjugation patterns (#1395): which pattern a concrete form follows.

Pattern keys:
    reg:{tense}:{cls}      regular endings (cls: ar|er|ir|er_ir|all)
    irr:{tense}:{group}    a group of irregular verbs (yo_go, strong_u, ...)
    verb:{base}:{tense}    a single verb (SPECIAL, or the "Sonderform" fallback
                           for anything no detector caught)

Derived from the lexicon forms, never hand-listed."""
import logging
import os

import lexicon

from . import es, labels
from .common import PERSONS, unaccent

logger = logging.getLogger(__name__)

LANG = "es"


TENSES = ("ind_pres", "ind_pret", "ind_impf", "ind_fut", "ind_cond",
          "perf", "subj_pres", "subj_impf", "imp_aff", "imp_neg")


SPECIAL = ("ser", "ir", "estar", "haber", "dar", "ver")


_SER_IR_TENSES = ("ind_pret", "subj_impf")


_COND = ("ía", "ías", "ía", "íamos", "íais", "ían")


_SUBJ_PRES = {"ar": ("e", "es", "e", "emos", "éis", "en"),
              "er": ("a", "as", "a", "amos", "áis", "an")}


_SUBJ_IMPF = {"ar": ("ara", "aras", "ara", "áramos", "arais", "aran"),
              "er": ("iera", "ieras", "iera", "iéramos", "ierais", "ieran")}


def regular(base: str, tense: str, person: str) -> str | None:
    """Rule-based regular form (perf: the regular participle); None when the
    verb is no plain -ar/-er/-ir infinitive."""
    if len(base) < 2 or base[-2:] not in ("ar", "er", "ir") or person not in PERSONS:
        return None
    idx = PERSONS.index(person)
    stem = base[:-2]
    kind = "ar" if base.endswith("ar") else "er"
    if tense in ("ind_pres", "ind_pret", "ind_impf", "ind_fut"):
        return es.regular_form(base, tense, person)
    if tense == "ind_cond":
        return base + _COND[idx]
    if tense == "subj_pres":
        return stem + _SUBJ_PRES[kind][idx]
    if tense == "subj_impf":
        return stem + _SUBJ_IMPF[kind][idx]
    if tense == "perf":
        return stem + ("ado" if kind == "ar" else "ido")
    if tense == "imp_aff":  # #1540: no yo; tú = él-Presente, vosotros = -d,
        if person == "1s":  # usted/nosotros/ustedes = Subjuntivo presente
            return None
        if person == "2s":
            return es.regular_form(base, "ind_pres", "3s")
        if person == "2p":
            return base[:-1] + "d"
        return stem + _SUBJ_PRES[kind][idx]
    return None


def lex_form(base: str, tense: str, person: str) -> str | None:
    if tense == "perf":
        return lexicon.form_for(base, "part", "", LANG)
    return lexicon.form_for(base, tense, person, LANG)


REG_CLASSES = {
    "ind_pres": ("ar", "er", "ir"),
    "ind_pret": ("ar", "er_ir"),
    "ind_impf": ("ar", "er_ir"),
    "ind_fut": ("all",),
    "ind_cond": ("all",),
    "perf": ("ar", "er_ir"),
    "subj_pres": ("ar", "er_ir"),
    "subj_impf": ("ar", "er_ir"),
    "imp_aff": ("ar", "er_ir"),
}


_CLASS_LABEL = {"ar": "-ar", "er": "-er", "ir": "-ir", "er_ir": "-er/-ir", "all": None}


GROUPS: dict[tuple[str, str], str] = {
    ("ind_pres", "yo_go"): "Presente · yo auf -go (tengo, hago, pongo)",
    ("ind_pres", "yo_zco"): "Presente · yo auf -zco (conozco, parezco)",
    ("ind_pres", "e_ie"): "Presente · Stammwechsel e→ie (tienes, piensa)",
    ("ind_pres", "o_ue"): "Presente · Stammwechsel o→ue (puedo, duerme)",
    ("ind_pres", "e_i"): "Presente · Stammwechsel e→i (pido, dice)",
    ("ind_pres", "u_ue"): "Presente · Stammwechsel u→ue (juego)",
    ("ind_pres", "uir_y"): "Presente · -uir mit y (construyo, huyes)",
    ("ind_pres", "ortho"): "Presente · Rechtschreibwechsel (escojo, venzo, distingo)",
    ("ind_pret", "strong_u"): "Indefinido · starker Stamm mit -u- (tuve, pude, puse, supe)",
    ("ind_pret", "strong_i"): "Indefinido · starker Stamm mit -i- (hice, quise, vine)",
    ("ind_pret", "strong_j"): "Indefinido · starker Stamm auf -j (dije, traje, conduje)",
    ("ind_pret", "stem_3rd"): "Indefinido · Stammwechsel in der 3. Person (pidió, durmió)",
    ("ind_pret", "y_3rd"): "Indefinido · i→y / Akzent (leyó, oyeron, leíste)",
    ("ind_pret", "ortho"): "Indefinido · Rechtschreibwechsel in der 1. Sg. (busqué, llegué, empecé)",
    ("ind_fut", "stem"): "Futuro · unregelmäßiger Stamm (tendr-, har-, dir-)",
    ("ind_cond", "stem"): "Condicional · unregelmäßiger Stamm (tendría, haría, diría)",
    ("perf", "participle"): "Perfecto · unregelmäßiges Partizip (hecho, dicho, visto, puesto)",
    ("subj_pres", "yo_stem"): "Subjuntivo presente · vom yo-Stamm (tenga, haga, conozca, pida)",
    ("subj_pres", "ortho"): "Subjuntivo presente · Rechtschreibwechsel (busque, llegue, empiece, escoja)",
    ("subj_impf", "strong_u"): "Subjuntivo imperfecto · starker Stamm mit -u- (tuviera, pudiera)",
    ("subj_impf", "strong_i"): "Subjuntivo imperfecto · starker Stamm mit -i- (hiciera, quisiera)",
    ("subj_impf", "strong_j"): "Subjuntivo imperfecto · starker Stamm auf -j (dijera, trajera)",
    ("subj_impf", "stem_3rd"): "Subjuntivo imperfecto · Stammwechsel (pidiera, durmiera)",
    ("subj_impf", "y_3rd"): "Subjuntivo imperfecto · i→y (leyera, oyera, construyera)",
    ("imp_aff", "short_tu"): "Imperativo · kurze tú-Form (ten, pon, haz, di, sal, ven)",
    ("imp_aff", "stem"): "Imperativo · Stammwechsel in der tú-Form (piensa, duerme, pide)",
    ("imp_aff", "subj"): "Imperativo · usted/nosotros/ustedes vom unregelmäßigen "
                         "Subjuntivo (tenga, hagamos, busquen)",
}


def _tense_name(tense: str) -> str:
    return labels.tense(tense, LANG)


def reg_label(tense: str, cls: str) -> str:
    suffix = _CLASS_LABEL.get(cls)
    name = _tense_name(tense)
    return f"{name} · {suffix} (regelmäßig)" if suffix else f"{name} (regelmäßig)"


def _reg_class(tense: str, base: str) -> str:
    if tense in ("ind_fut", "ind_cond"):
        return "all"
    if tense == "ind_pres":
        return base[-2:]
    return "ar" if base.endswith("ar") else "er_ir"


def verb_pattern(base: str, tense: str, sonder: bool) -> dict:
    if base in ("ser", "ir") and tense in _SER_IR_TENSES:
        name, disp = "ser_ir", "ser/ir"
    else:
        name = disp = base
    label = f"{disp} · {_tense_name(tense)}" + (" (Sonderform)" if sonder else "")
    return {"key": f"verb:{name}:{tense}", "label": label, "kind": "verb"}


def label_for_key(key: str) -> str:
    """German label of a pattern key (the key itself when it can't be parsed)."""
    try:
        parts = key.split(":")
        if parts[0] == "reg" and len(parts) == 3:
            return reg_label(parts[1], parts[2])
        if parts[0] == "irr" and len(parts) == 3:
            return GROUPS.get((parts[1], parts[2])) or key
        if parts[0] == "verb" and len(parts) == 3:
            name, tense = parts[1], parts[2]
            sonder = name not in SPECIAL and name != "ser_ir"
            disp = "ser/ir" if name == "ser_ir" else name
            return f"{disp} · {_tense_name(tense)}" + (" (Sonderform)" if sonder else "")
    except Exception:
        pass
    return key


def _vowel_change(stem: str, ending: str, form: str, pairs) -> str | None:
    """Label of the first (old, new) stem-vowel replacement that turns the
    regular form into `form` (last matching vowel first)."""
    for old, new, label in pairs:
        for i in range(len(stem) - 1, -1, -1):
            if stem[i] == old and form == stem[:i] + new + stem[i + 1:] + ending:
                return label
    return None


def _spell_before_e(base: str) -> str | None:
    """Stem spelling in front of e (-car/-gar/-zar/-guar)."""
    stem = base[:-2]
    if base.endswith("car"):
        return stem[:-1] + "qu"
    if base.endswith("gar"):
        return stem + "u"
    if base.endswith("zar"):
        return stem[:-1] + "c"
    if base.endswith("guar"):
        return stem[:-1] + "ü"
    return None


def _spell_before_ao(base: str) -> str | None:
    """Stem spelling in front of a/o (-ger/-gir/-cer/-cir after a consonant,
    -guir, -quir)."""
    stem = base[:-2]
    if base.endswith(("ger", "gir")):
        return stem[:-1] + "j"
    if base.endswith(("cer", "cir")) and len(stem) >= 2 and stem[-2] not in "aeiouáéíóú":
        return stem[:-1] + "z"
    if base.endswith("guir"):
        return stem[:-1]
    if base.endswith("quir"):
        return stem[:-2] + "c"
    return None


def _ortho(base: str, tense: str, person: str, form: str, reg: str) -> bool:
    stem = base[:-2]
    end = reg[len(stem):]
    ar = base.endswith("ar")
    if tense == "ind_pret":
        alt = _spell_before_e(base) if (person == "1s" and ar) else None
    elif tense == "ind_pres":
        alt = _spell_before_ao(base) if person == "1s" else None
    elif tense == "subj_pres":
        alt = _spell_before_e(base) if ar else _spell_before_ao(base)
    else:
        alt = None
    return alt is not None and form == alt + end


def _strong_pret_group(base: str) -> str | None:
    """strong_u / strong_i / strong_j when the verb's 1s preterite is a strong
    one (ends in unaccented -e and differs from the regular form)."""
    first = lexicon.form_for(base, "ind_pret", "1s", LANG)
    reg1 = regular(base, "ind_pret", "1s")
    if not first or not reg1:
        return None
    first = first.lower()
    if not first.endswith("e") or first == reg1:
        return None
    stem = first[:-1]
    if stem.endswith("j"):
        return "strong_j"
    for ch in reversed(unaccent(stem)):
        if ch in "aeiou":
            return {"u": "strong_u", "i": "strong_i"}.get(ch)
    return None


def _group_pres(base, person, form, reg):
    stem = base[:-2]
    end = reg[len(stem):]
    if person == "1s":
        if form.endswith("go") and not reg.endswith("go"):
            return "yo_go"
        if form.endswith("zco") and not reg.endswith("zco"):
            return "yo_zco"
    if base.endswith("uir") and not base.endswith(("guir", "quir")) \
            and form == stem + "y" + end:
        return "uir_y"
    change = _vowel_change(stem, end, form, (
        ("e", "ie", "e_ie"), ("o", "ue", "o_ue"), ("e", "i", "e_i"), ("u", "ue", "u_ue")))
    if change:
        return change
    if _ortho(base, "ind_pres", person, form, reg):
        return "ortho"
    return None


def _group_pret(base, person, form, reg):
    strong = _strong_pret_group(base)
    if strong:
        return strong
    stem = base[:-2]
    end = reg[len(stem):]
    if person in ("3s", "3p"):
        if _vowel_change(stem, end, form, (("e", "i", "e_i"), ("o", "u", "o_u"))):
            return "stem_3rd"
        if end.startswith("i") and form == stem + "y" + end[1:]:
            return "y_3rd"
    if unaccent(form) == unaccent(reg):
        return "y_3rd"
    if person == "1s" and _ortho(base, "ind_pret", person, form, reg):
        return "ortho"
    return None


def _group_subj_pres(base, person, form, reg):
    if _ortho(base, "subj_pres", person, form, reg):
        return "ortho"
    yo = lexicon.form_for(base, "ind_pres", "1s", LANG)
    if yo and yo.lower().endswith("o") and form.startswith(yo.lower()[:-1]):
        return "yo_stem"
    return None


def _group_imp(base, person, form, reg):
    """#1540: tú = short form (ten, haz, di) or stem change (piensa);
    usted/nosotros/ustedes inherit any Subjuntivo irregularity (tenga, busque)."""
    if person == "2s":
        if len(form) <= 2 or not form.endswith(("a", "e")):
            return "short_tu"
        stem = base[:-2]
        if _vowel_change(stem, reg[len(stem):], form, (
                ("e", "ie", "e_ie"), ("o", "ue", "o_ue"), ("e", "i", "e_i"),
                ("u", "ue", "u_ue"))):
            return "stem"
        return None
    if person in ("3s", "1p", "3p"):
        return "subj"
    return None


def _group_subj_impf(base):
    f3 = lexicon.form_for(base, "ind_pret", "3p", LANG)
    if not f3:
        return None
    pat = _classify(base, "ind_pret", "3p", f3.lower())
    if pat and pat["kind"] == "group":
        return pat["key"].split(":")[-1]
    return None


def _classify(base: str, tense: str, person: str, form: str) -> dict:
    reg = regular(base, tense, person)
    if reg is not None and form == reg.lower():
        cls = _reg_class(tense, base)
        return {"key": f"reg:{tense}:{cls}", "label": reg_label(tense, cls),
                "kind": "regular"}
    # #1468: in Perfecto only the participle can be irregular (haber changes with
    # the person, identically for every verb), so even ser/ir/ver/... follow the
    # shared participle group instead of becoming single-verb patterns.
    if tense == "perf" and reg is not None and ("perf", "participle") in GROUPS:
        return {"key": "irr:perf:participle", "label": GROUPS[("perf", "participle")],
                "kind": "group"}
    if base in SPECIAL:
        return verb_pattern(base, tense, sonder=False)
    group = None
    if reg is not None:
        reg = reg.lower()
        if tense == "ind_pres":
            group = _group_pres(base, person, form, reg)
        elif tense == "ind_pret":
            group = _group_pret(base, person, form, reg)
        elif tense in ("ind_fut", "ind_cond"):
            group = "stem"
        elif tense == "subj_pres":
            group = _group_subj_pres(base, person, form, reg)
        elif tense == "subj_impf":
            group = _group_subj_impf(base)
        elif tense == "perf":
            group = "participle"
        elif tense == "imp_aff":
            group = _group_imp(base, person, form, reg)
    if group and (tense, group) in GROUPS:
        return {"key": f"irr:{tense}:{group}", "label": GROUPS[(tense, group)],
                "kind": "group"}
    return verb_pattern(base, tense, sonder=True)


def pattern_for(lemma: str, tense: str, person: str) -> dict | None:
    """{"key", "label", "kind"} of the pattern the lexicon form of `lemma` in
    (tense, person) follows; None for non-Spanish, unknown verbs/tenses or a
    missing form. Reflexive verbs are judged by the base verb. Never raises."""
    try:
        if tense not in TENSES:
            return None
        if tense == "imp_neg":  # #1580: the form IS the Subjuntivo presente
            if person == "1s":
                return None
            tense = "subj_pres"
        base = es.base_verb(lemma)
        if len(base) < 2 or base[-2:] not in ("ar", "er", "ir"):
            return None
        form = lex_form(base, tense, person)
        if not form:
            return None
        return _classify(base, tense, person, form.lower())
    except Exception as e:
        logger.debug("pattern_for(%r, %r, %r) failed — %s", lemma, tense, person, e)
        return None


def accent_only(key: str, base: str, tense: str, person: str) -> bool:
    """True for a person of the y_3rd group whose lexicon form has no new "y"
    (creíste, creímos: only the accent differs). The real exceptions (leyó,
    creyeron) are False. Such persons count as the regular contrast group."""
    if not key.endswith(":y_3rd"):
        return False
    form = lex_form(base, tense, person)
    return not (bool(form) and "y" in form.lower() and "y" not in base[:-2])


def stem_only(base: str, tense: str) -> bool:
    """True when every person = (some stem) + the REGULAR ending of that person
    (accents ignored): a pure stem change, no irregular endings (#1470).
    False when unsure (missing forms, no usable common prefix, perf)."""
    try:
        if tense == "perf":
            return False
        forms: dict[str, str] = {}
        regs: dict[str, str] = {}
        for person in PERSONS:
            form = lex_form(base, tense, person)
            reg = regular(base, tense, person)
            if not form or not reg:
                return False
            forms[person] = unaccent(form.lower())
            regs[person] = unaccent(reg.lower())
        # longest common prefix, capped so that no regular ending is empty
        prefix = os.path.commonprefix(list(regs.values()))
        prefix = prefix[:max(0, min(len(r) for r in regs.values()) - 1)]
        # an empty prefix (e.g. ir: stem "") is fine: the ending is then the
        # whole regular form
        for person in PERSONS:
            ending = regs[person][len(prefix):]
            if not ending:
                return False
            form = forms[person]
            if not form.endswith(ending) or not form[:-len(ending)]:
                return False
        return True
    except Exception:
        return False
