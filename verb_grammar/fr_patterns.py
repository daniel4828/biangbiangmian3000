"""French conjugation patterns (#1717): which pattern a concrete form follows.

Pattern keys as in es_patterns.py: reg:{tense}:{cls}, irr:{tense}:{group},
verb:{base}:{tense}. Derived from the lexicon forms. Unlike the form cards,
spelling counts here: mangeons/achète/paie have their own groups, because they
are what goes wrong when writing.
"""
import logging

import lexicon

from . import fr, labels
from .common import unaccent

logger = logging.getLogger(__name__)

LANG = "fr"
# fut_prox has no pattern: its only irregular word is always the same (aller).
TENSES = ("ind_pres", "perf", "ind_impf", "ind_fut", "ind_cond", "subj_pres",
          "imp_aff", "imp_neg")
SPECIAL = ("être", "avoir", "aller", "faire", "savoir")
# Compounds share the pattern of their model: refaites like faites.
_FAMILIES = (("faire", "faire"), ("dire", "dire"), ("cueillir", "cueillir"),
             ("vaincre", "vaincre"), ("coudre", "coudre"), ("valoir", "valoir"))

REG_CLASSES = {
    "ind_pres": ("er", "ir", "re"),
    "perf": ("er", "ir", "re"),
    "ind_impf": ("all",),
    "ind_fut": ("all",),
    "ind_cond": ("all",),
    "subj_pres": ("er", "other"),
    "imp_aff": ("er", "other"),
}

_CLASS_LABEL = {"er": "-er", "ir": "-ir (finir)", "re": "-re (vendre)",
                "other": "-ir/-re/-oir", "all": None}

GROUPS: dict[tuple[str, str], str] = {
    ("ind_pres", "g_c"): "Présent · -ger/-cer vor -ons (mangeons, commençons)",
    ("ind_pres", "e_grave"): "Présent · Stamm-e im Singular (achète, préfère, appelle, jette)",
    ("ind_pres", "y_i"): "Présent · y→i (paie, nettoie, essuie)",
    ("ind_pres", "ir_er"): "Présent · -ir mit den Endungen von -er (ouvre, offre, cueille)",
    ("ind_pres", "short_sg"): "Présent · kurzer Singular (pars, dors, sers, suis, vis)",
    ("ind_pres", "ien"): "Présent · venir/tenir (viens, venons, viennent)",
    ("ind_pres", "eu"): "Présent · Stammwechsel zu -eu- (peux, veux, meurs)",
    ("ind_pres", "oi"): "Présent · Stammwechsel zu -oi- (dois, reçois, boivent)",
    ("ind_pres", "oi_y"): "Présent · nous/vous mit y (voyons, croyez, fuyons)",
    ("ind_pres", "cour"): "Présent · -ir ohne -iss- (cours, courons, courent)",
    ("ind_pres", "ier"): "Présent · Stammwechsel zu -ier- (acquiers, acquièrent)",
    ("ind_pres", "solv"): "Présent · -soudre (résous, résolvons)",
    ("ind_pres", "prendre"): "Présent · prendre (prenons, prennent)",
    ("ind_pres", "gn"): "Présent · -indre mit gn (craignons, peignent, joignez)",
    ("ind_pres", "ss"): "Présent · -aître mit ss (connaissons, paraissent)",
    ("ind_pres", "s_pl"): "Présent · Plural mit s (lisons, conduisent, plaisent)",
    ("ind_pres", "v_pl"): "Présent · Plural mit v (écrivons, décrivent)",
    ("perf", "etre"): "Passé composé · mit être (est allé, sont venus, me suis levé)",
    ("perf", "u"): "Passé composé · Partizip auf -u (vu, lu, bu, su, reçu, vécu)",
    ("perf", "s_t"): "Passé composé · Partizip auf -s/-t (mis, pris, dit, fait, écrit)",
    ("perf", "i"): "Passé composé · Partizip auf -i bei -re (suivi, ri, suffi)",
    ("perf", "ert"): "Passé composé · Partizip auf -ert (ouvert, offert, souffert)",
    ("perf", "int"): "Passé composé · Partizip auf -int (craint, peint, joint)",
    ("subj_pres", "stem"): "Subjonctif présent · eigener Stamm (puisse, veuille, vaille)",
    ("imp_aff", "subj"): "Impératif · vom Subjonctif (sois, aie, sache, veuillez)",
}
for _t, _name, _a, _b, _c, _d in (
        ("ind_fut", "Futur simple", "achètera, appellera, paiera", "verra, pourra, courra",
         "viendra, voudra, faudra", "devra, recevra"),
        ("ind_cond", "Conditionnel présent", "achèterait, appellerait, paierait",
         "verrait, pourrait, courrait", "viendrait, voudrait, faudrait", "devrait, recevrait")):
    GROUPS[(_t, "ortho")] = f"{_name} · Rechtschreibwechsel bei -er ({_a})"
    GROUPS[(_t, "rr")] = f"{_name} · Stamm mit -rr- ({_b})"
    GROUPS[(_t, "dr")] = f"{_name} · Stamm mit -dr- ({_c})"
    GROUPS[(_t, "vr")] = f"{_name} · -evoir zu -evr- ({_d})"


def reg_label(tense: str, cls: str) -> str:
    suffix = _CLASS_LABEL.get(cls)
    name = labels.tense(tense, LANG)
    return f"{name} · {suffix} (regelmäßig)" if suffix else f"{name} (regelmäßig)"


def verb_pattern(base: str, tense: str, sonder: bool) -> dict:
    label = f"{base} · {labels.tense(tense, LANG)}" + (" (Sonderform)" if sonder else "")
    return {"key": f"verb:{base}:{tense}", "label": label, "kind": "verb"}


def _family(base: str) -> str:
    return next((model for end, model in _FAMILIES if base.endswith(end)), base)


def label_for_key(key: str) -> str:
    """German label of a pattern key (the key itself when it can't be parsed)."""
    try:
        kind, a, b = key.split(":")
        if kind == "reg":
            return reg_label(a, b)
        if kind == "irr":
            return GROUPS.get((a, b)) or key
        if kind == "verb":
            return verb_pattern(a, b, sonder=a not in SPECIAL)["label"]
    except Exception:
        pass
    return key


def regular(base: str, tense: str, person: str) -> str | None:
    return fr.regular_form(base, "part" if tense == "perf" else tense, person)


def lex_form(base: str, tense: str, person: str) -> str | None:
    if tense == "perf":
        return lexicon.form_for(base, "part", "", LANG)
    return lexicon.form_for(base, tense, person, LANG)


def _reg_class(tense: str, base: str) -> str:
    cls = fr.verb_class(base)
    if tense == "ind_pres" or tense == "perf":
        return "re" if cls == "oir" else cls  # voulu like vendu
    if tense in ("subj_pres", "imp_aff"):
        return "er" if cls == "er" else "other"
    return "all"


def _present_group(base: str) -> str | None:
    """Group of a verb's irregular Présent forms, from its je/nous/ils forms."""
    je, nous, ils = (lexicon.form_for(base, "ind_pres", p, LANG) or "" for p in ("1s", "1p", "3p"))
    cls = fr.verb_class(base)
    if cls == "er":
        if base.endswith(("ger", "cer")) and nous.endswith(("geons", "çons")) \
                and je == base[:-1]:
            return "g_c"
        if base.endswith("yer") and je.endswith("ie"):
            return "y_i"
        if unaccent(je).replace("ll", "l").replace("tt", "t") \
                == unaccent(base[:-1]).replace("ll", "l").replace("tt", "t"):
            return "e_grave"
        return None
    stem = base[:-3] if cls == "oir" else base[:-2]
    if cls == "ir" and je == stem + "e":
        return "ir_er"
    if base.endswith(("venir", "tenir")):
        return "ien"
    if base.endswith("prendre"):
        return "prendre"
    if base.endswith(("aindre", "eindre", "oindre")):
        return "gn"
    if "eu" in je and "ou" in nous + stem:
        return "eu"
    if cls != "er" and nous.endswith("yons"):
        return "oi_y"
    if base.endswith("courir"):
        return "cour"
    if base.endswith("quérir"):
        return "ier"
    if base.endswith("soudre"):
        return "solv"
    if "oi" in je and "oi" in ils and "oi" not in nous:
        return "oi"
    if nous == stem + "ons" and je == stem[:-1] + "s":
        return "short_sg"
    if base.endswith(("aître", "aitre")):
        return "ss"
    if cls == "re" and nous == stem + "sons":
        return "s_pl"
    if cls == "re" and nous == stem + "vons":
        return "v_pl"
    return None


def _future_group(base: str, tense: str) -> str | None:
    form = (lexicon.form_for(base, tense, "3s", LANG) or "")
    stem = form[:-3] if tense == "ind_cond" else form[:-1]  # verrait, verra
    if fr.verb_class(base) == "er" and not stem.endswith("rr"):
        return "ortho"
    for end, group in (("rr", "rr"), ("dr", "dr"), ("vr", "vr")):
        if stem.endswith(end):
            return group
    return None


def _participle_group(form: str) -> str | None:
    if form.endswith("ert"):
        return "ert"
    if form.endswith("int"):
        return "int"
    if form.endswith(("u", "û")):
        return "u"
    if form.endswith("i"):
        return "i"
    return "s_t" if form.endswith(("s", "t")) else None


def _classify(base: str, tense: str, person: str, form: str, reflexive: bool) -> dict:
    def group_dict(group: str) -> dict:
        return {"key": f"irr:{tense}:{group}", "label": GROUPS[(tense, group)], "kind": "group"}

    if tense == "perf" and (reflexive or base in fr.ETRE_VERBS):
        return group_dict("etre")  # the auxiliary is the difficulty, whatever the participle
    reg = regular(base, tense, person)
    if reg is not None and form == reg.lower():
        cls = _reg_class(tense, base)
        return {"key": f"reg:{tense}:{cls}", "label": reg_label(tense, cls), "kind": "regular"}
    if tense == "imp_aff":
        if base in ("être", "avoir", "savoir", "vouloir"):
            return group_dict("subj")
        cls = _reg_class(tense, base)  # spelling variant (raie/raye)
        return {"key": f"reg:{tense}:{cls}", "label": reg_label(tense, cls), "kind": "regular"}
    if tense == "perf":
        group = _participle_group(form)
        return group_dict(group) if group else verb_pattern(base, tense, sonder=True)
    if base in SPECIAL:
        return verb_pattern(base, tense, sonder=False)
    group = None
    if tense == "ind_pres":
        # vous dites: the only -re/-ir form without -ez besides être and faire
        group = None if person == "2p" and not form.endswith("ez") else _present_group(base)
    elif tense in ("ind_fut", "ind_cond"):
        group = _future_group(base, tense)
    elif tense == "subj_pres":
        group = "stem"
    if group:
        return group_dict(group)
    model = base if base.endswith("maudire") else _family(base)
    return verb_pattern(model, tense, sonder=model not in SPECIAL)


def pattern_for(lemma: str, tense: str, person: str) -> dict | None:
    """{"key", "label", "kind"} of the pattern the lexicon form of `lemma` in
    (tense, person) follows; None for unknown verbs/tenses or a missing form.
    Never raises."""
    try:
        if tense not in TENSES:
            return None
        if tense == "imp_neg":  # same forms as the affirmative
            tense = "imp_aff"
        base = fr.base_verb(lemma)
        if not fr.verb_class(base):
            return None
        form = lex_form(base, tense, person)
        if not form:
            return None
        return _classify(base, tense, person, form.lower(), fr.is_reflexive(lemma))
    except Exception as e:
        logger.debug("pattern_for(%r, %r, %r) failed — %s", lemma, tense, person, e)
        return None


_PRESENT_NOTES = {
    "ir_er": "Endungen wie bei -er: -e, -es, -e, -ons, -ez, -ent.",
    "short_sg": "Im Singular fällt der letzte Stammkonsonant weg.",
    "ien": "Stamm -ien- im Singular, -ienn- in ils; nous/vous regelmäßig vom Infinitiv.",
    "eu": "Stammwechsel zu -eu- (nicht in nous/vous).",
    "oi": "Stammwechsel zu -oi- (nicht in nous/vous).",
    "oi_y": "nous/vous mit y statt i.",
    "cour": "Kein -iss- im Plural; Endungen -s, -s, -t, -ons, -ez, -ent.",
    "ier": "Stammwechsel zu -ier-/-ièr- (nicht in nous/vous).",
    "solv": "Singular ohne d, Plural mit -solv-.",
    "prendre": "Singular wie vendre; Plural ohne d (prenons, prennent mit nn).",
    "gn": "Singular ohne d, Plural mit -gn-.",
    "ss": "Plural mit -ss-; im Singular nur vor t ein Zirkumflex (il connaît).",
    "s_pl": "Plural mit -s-.",
    "v_pl": "Plural mit -v-.",
}


def present_note(base: str) -> str:
    """German explanation of an irregular Présent; '' when no group fits."""
    if base in SPECIAL:
        return ""
    forms = ", ".join(dict.fromkeys(
        f for f in (lexicon.form_for(base, "ind_pres", p, LANG) for p in ("1s", "1p", "3p")) if f))
    note = _PRESENT_NOTES.get(_present_group(base) or "")
    return f"{note} {forms}." if note else ""


def accent_only(key: str, base: str, tense: str, person: str) -> bool:
    return False


def stem_only(base: str, tense: str) -> bool:
    return False
