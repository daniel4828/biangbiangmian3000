"""Tense and addressee labels per language. Dependency-free on purpose:
lexicon.py (tap panel) and the grammar modules both read them, so the card tag
and the tap panel can never name a tense differently.

The tense labels are also part of the form-card headwords ("tener · Presente",
"venir · Présent"): no label may be shared by two languages (a test guards
this), because a headword alone then tells its language. Never rename one
without migrating entries.word_zh."""

TENSE = {
    "es": {
        "ind_pres": "Presente",
        "ind_pret": "Indefinido",
        "ind_impf": "Imperfecto",
        "ind_fut": "Futuro",
        "ind_cond": "Condicional",
        "subj_pres": "Subjuntivo presente",
        "subj_impf": "Subjuntivo imperfecto",
        "subj_fut": "Subjuntivo futuro",
        "imp_aff": "Imperativo",
        "imp_neg": "Imperativo negativo",
        "ger": "Gerundio",
        "part": "Participio",
        # Composed tenses, not lexicon codes: haber + participle, estar + gerund.
        "perf": "Perfecto",
        "prog": "Presente progresivo",
    },
    "fr": {
        "ind_pres": "Présent",
        "ind_pret": "Passé simple",
        "ind_impf": "Imparfait",
        "ind_fut": "Futur simple",
        "ind_cond": "Conditionnel présent",
        "subj_pres": "Subjonctif présent",
        "subj_impf": "Subjonctif imparfait",
        "imp_aff": "Impératif",
        "imp_neg": "Impératif négatif",
        "ger": "Participe présent",
        "part": "Participe passé",
        # Composed: avoir/être + participle, aller + infinitive.
        "perf": "Passé composé",
        "fut_prox": "Futur proche",
    },
}

PERSON = {"1s": "1. Sg.", "2s": "2. Sg.", "3s": "3. Sg.",
          "1p": "1. Pl.", "2p": "2. Pl.", "3p": "3. Pl."}

# Imperative persons are addressees (#1540): "3. Sg." would hide that it is usted.
IMP_PERSON = {
    "es": {"2s": "tú", "3s": "usted", "1p": "nosotros", "2p": "vosotros", "3p": "ustedes"},
    "fr": {"2s": "tu", "1p": "nous", "2p": "vous"},
}


def tense(code: str, lang: str) -> str:
    return TENSE.get(lang, {}).get(code, code)
