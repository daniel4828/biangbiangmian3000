-- SRS Database Schema (multi-language; Chinese-specific tables are unused for other languages)

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- deck_presets
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS deck_presets (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    name                    TEXT NOT NULL,

    -- Daily limits
    new_per_day             INTEGER NOT NULL DEFAULT 20,
    reviews_per_day         INTEGER NOT NULL DEFAULT 100,

    -- Learning steps in minutes, space-separated e.g. "1 10"
    learning_steps          TEXT NOT NULL DEFAULT '1 10',

    -- Graduation intervals in days
    graduating_interval     INTEGER NOT NULL DEFAULT 1,
    easy_interval           INTEGER NOT NULL DEFAULT 4,

    -- Relearning steps in minutes, space-separated e.g. "10"
    relearning_steps        TEXT NOT NULL DEFAULT '10',

    -- Review scheduling
    minimum_interval        INTEGER NOT NULL DEFAULT 1,

    -- learned_interval: minimum interval (in days) a card must reach before it
    -- counts as "learned/mature". Reviews of cards below this interval (plus all
    -- relearn cards) are treated as "still learning" in retention stats and deck
    -- badge counts. Does NOT change the SRS state machine or queue order.
    learned_interval        INTEGER NOT NULL DEFAULT 4,

    -- Unused since probation was removed; kept so old databases and sync keep working.
    enable_probation       INTEGER NOT NULL DEFAULT 1,

    -- ── FSRS scheduling ──────────────────────────────────────────────────────
    -- desired_retention: target recall probability that sets every interval
    -- maximum_interval: hard cap on any computed interval (days)
    -- fsrs_weights: space-separated 19-param vector (NULL = use built-in defaults)
    -- enable_fsrs: 1 = FSRS memory model, 0 = legacy SM-2 (ease-based)
    desired_retention       REAL NOT NULL DEFAULT 0.9,
    maximum_interval        INTEGER NOT NULL DEFAULT 36500,
    fsrs_weights            TEXT,
    enable_fsrs             INTEGER NOT NULL DEFAULT 1,
    -- When 1, a single-step learning/relearn card's "Hard" schedules
    -- learning_hard_days (default 1 day) instead of step×1.5, so a
    -- half-remembered card returns after that many days.
    learning_hard_1d        INTEGER NOT NULL DEFAULT 1,
    -- How many days "Hard" delays a learning/relearn card when learning_hard_1d
    -- is on. Fractional allowed (e.g. 0.5 = half a day).
    learning_hard_days      REAL NOT NULL DEFAULT 1,
    -- When 1, Good graduates early between a 1d Hard and Easy if Hard and the
    -- normal Good would both show 1d (#1242). 0 = Good keeps its normal step.
    learning_good_compromise     INTEGER NOT NULL DEFAULT 1,
    -- Where that early Good sits, as % of the way from Hard (1d) to Easy (#1376).
    learning_good_compromise_pct REAL NOT NULL DEFAULT 35,

    -- New card insertion order (legacy; superseded by new_gather_order)
    insertion_order         TEXT NOT NULL DEFAULT 'sequential'
                                CHECK(insertion_order IN ('sequential', 'random')),

    -- Mark one preset as the default for new decks
    is_default              INTEGER NOT NULL DEFAULT 0,

    -- Bury siblings (legacy; superseded by per-state options below)
    bury_siblings           INTEGER NOT NULL DEFAULT 1,

    -- Randomize word order when generating stories
    randomize_story_order   INTEGER NOT NULL DEFAULT 0,

    -- Leech settings
    -- leech_threshold: review-state lapses before a card is flagged as a leech
    leech_threshold         INTEGER NOT NULL DEFAULT 3,
    -- learning_leech_threshold: Again presses in learning/relearn before flagging
    learning_leech_threshold INTEGER NOT NULL DEFAULT 6,
    -- enable_learning_leech: whether learning/relearn Again presses count toward leech
    enable_learning_leech   INTEGER NOT NULL DEFAULT 1,
    leech_action            TEXT NOT NULL DEFAULT 'suspend'
                                CHECK(leech_action IN ('suspend', 'tag')),

    -- ── Display Order ────────────────────────────────────────────────────────

    new_gather_order        TEXT NOT NULL DEFAULT 'ascending_position'
                                CHECK(new_gather_order IN (
                                    'deck', 'deck_random_notes',
                                    'ascending_position', 'descending_position',
                                    'random_notes', 'random_cards')),

    new_sort_order          TEXT NOT NULL DEFAULT 'card_type_gathered'
                                CHECK(new_sort_order IN (
                                    'card_type_gathered', 'gathered',
                                    'card_type_random', 'random_note_card_type', 'random')),

    new_review_order        TEXT NOT NULL DEFAULT 'mixed'
                                CHECK(new_review_order IN ('mixed', 'new_first', 'reviews_first')),

    interday_learning_review_order TEXT NOT NULL DEFAULT 'mixed'
                                CHECK(interday_learning_review_order IN (
                                    'mixed', 'learning_first', 'reviews_first')),

    -- Custom queue mix (#1694): JSON {"learning":[s,e],"review":[s,e],"new":[s,e]}
    -- (percent of the session); NULL = use the two order settings above.
    queue_mix               TEXT,

    review_sort_order       TEXT NOT NULL DEFAULT 'due_random'
                                CHECK(review_sort_order IN (
                                    'due_random', 'due_deck', 'deck_due',
                                    'ascending_intervals', 'descending_intervals',
                                    'ascending_ease', 'descending_ease',
                                    'relative_overdueness')),

    -- ── Burying ──────────────────────────────────────────────────────────────

    bury_new_siblings       INTEGER NOT NULL DEFAULT 0,
    bury_review_siblings    INTEGER NOT NULL DEFAULT 0,
    bury_interday_siblings  INTEGER NOT NULL DEFAULT 0,

    -- Quick-access bury mode overrides the three per-state options above:
    --   'all'    = bury all siblings (default)
    --   'none'   = bury no siblings
    --   'custom' = use bury_new/review/interday_siblings individually
    bury_quick_mode         TEXT NOT NULL DEFAULT 'all'
                                CHECK(bury_quick_mode IN ('all', 'none', 'custom')),

    -- Order of L/R/C category pills shown in the deck list
    category_order          TEXT NOT NULL DEFAULT 'listening,reading,creating',

    -- When 0, the category is fully disabled for decks using this preset: no
    -- L/R/C pill, no due counts, excluded from mixed/unfinished queues. Cards
    -- are kept and come back untouched when re-enabled. reading defaults off
    -- (opt-in feature); listening/creating default on (core categories).
    reading_enabled         INTEGER NOT NULL DEFAULT 0,
    listening_enabled       INTEGER NOT NULL DEFAULT 1,
    creating_enabled        INTEGER NOT NULL DEFAULT 1,

    -- Minimum days between sibling card reviews (R/T/C of the same word)
    sibling_separation      INTEGER NOT NULL DEFAULT 3,

    -- Fraction of current interval applied as additional sibling separation
    -- effective_separation = max(sibling_separation, floor(interval * sibling_factor))
    sibling_factor          REAL NOT NULL DEFAULT 0.2,

    -- Delay (ms) before auto-playing audio when a new card is flipped.
    -- Only affects auto-play; manual replay is never delayed.
    autoplay_delay_ms       INTEGER NOT NULL DEFAULT 1000
);

-- ---------------------------------------------------------------------------
-- decks
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS decks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    parent_id   INTEGER REFERENCES decks(id) ON DELETE CASCADE,
    preset_id   INTEGER NOT NULL REFERENCES deck_presets(id),
    -- NULL for parent decks; set for category leaf decks
    category    TEXT CHECK(category IN ('listening', 'reading', 'creating')),
    -- target language of this deck's content (see languages.py registry);
    -- child decks inherit the parent's lang at creation time
    lang        TEXT NOT NULL DEFAULT 'zh',
    -- soft delete: set when moved to trash, hard-deleted after 30 days
    deleted_at  TEXT,
    UNIQUE(name, parent_id)
);

-- ---------------------------------------------------------------------------
-- entries  (formerly 'words' — deck-agnostic vocabulary entries)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entries (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    -- word_zh holds the target-language headword for ALL languages (the _zh
    -- suffix is historical). Unique per (word_zh, lang) — not globally unique
    -- (issue #803): French and Spanish share many identical surface forms
    -- (capital, animal, total, region...), so a global constraint would
    -- either reject a genuinely new word or silently collide with an
    -- unrelated language's entry.
    word_zh         TEXT NOT NULL,
    -- target language of this entry (see languages.py registry)
    lang            TEXT NOT NULL DEFAULT 'zh',
    pinyin          TEXT,
    definition      TEXT,           -- English definition
    pos             TEXT,           -- part of speech
    hsk_level       INTEGER,        -- 1-6, NULL for 超纲 (or CEFR A1-C2 for non-zh langs)
    traditional     TEXT,
    definition_zh   TEXT,
    date_added      TEXT NOT NULL DEFAULT (datetime('now')),
    date_yaml       TEXT,           -- date string from YAML file, e.g. "03/27"
    source          TEXT NOT NULL DEFAULT 'kouyu',
    notes           TEXT,           -- usage notes / explanations from YAML `note` field
    source_sentence TEXT,           -- original source-language sentence (e.g. German) for sentence notes
    grammar_notes   TEXT,           -- grammar explanation (e.g. grammar_de from YAML)
    definition_de   TEXT,           -- German translation / definition
    definition_fr   TEXT,           -- French translation / definition
    note_type       TEXT NOT NULL DEFAULT 'vocabulary',
                        -- vocabulary | sentence | chengyu | expression | grammar
    register        TEXT CHECK(register IN ('spoken', 'written', 'both', 'spoken_colloquial', 'spoken_neutral', 'neutral', 'formal_written', 'literary')),
                        -- language register: spoken=口语, written=书面语, both=通用, spoken_colloquial=口语俚语, spoken_neutral=中性口语, neutral=通用, formal_written=正式书面语, literary=文学语体
    gender          TEXT,           -- 'm' | 'f' | 'mf' | NULL — noun grammatical gender (French/Spanish; #803)
    -- Word origin, German prose (issue #906). Romance languages only: a French
    -- word has no characters to break down, so the review card's right-hand
    -- panel shows this instead of the Chinese "Word Analysis" block. Chinese
    -- entries keep NULL here — their etymology lives per character in
    -- characters.etymology, which is a different thing entirely.
    etymology       TEXT,
    UNIQUE(word_zh, lang)
);

-- ---------------------------------------------------------------------------
-- entry_measure_words  (量词 — classifiers/measure words for a vocabulary entry)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entry_measure_words (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id     INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    measure_zh  TEXT NOT NULL,      -- simplified Chinese, e.g. 种
    pinyin      TEXT,               -- e.g. zhǒng
    meaning     TEXT,               -- English gloss, e.g. "kind, type"
    position    INTEGER NOT NULL DEFAULT 0,
    UNIQUE(word_id, measure_zh)
);

-- ---------------------------------------------------------------------------
-- entry_relations  (synonyms + antonyms — joint table)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entry_relations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id         INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    related_zh      TEXT NOT NULL,      -- simplified Chinese of the related word
    related_pinyin  TEXT,
    related_de      TEXT,               -- German gloss
    relation_type   TEXT NOT NULL CHECK(relation_type IN ('synonym', 'antonym')),
    UNIQUE(word_id, related_zh, relation_type)
);

-- ---------------------------------------------------------------------------
-- entry_conjugations  (verb conjugation forms — generic tense × person grid,
-- used by French (issue #596) and any future conjugating language; person is
-- '' for impersonal forms like participles/infinitives)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entry_conjugations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id     INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    tense       TEXT NOT NULL,      -- e.g. 'présent', 'passé composé', 'participe passé'
    person      TEXT NOT NULL DEFAULT '',  -- e.g. 'je', 'tu', 'il/elle', '' for impersonal
    form        TEXT NOT NULL,      -- the conjugated form, e.g. 'parle'
    position    INTEGER NOT NULL DEFAULT 0, -- preserves the YAML tense/person order
    UNIQUE(word_id, tense, person)
);
-- NOTE (#803): entry_conjugations is kept around but no longer read or
-- written by application code — its rows were migrated into entry_forms
-- below (one-time, see database/core.py's migrated_entry_conjugations
-- marker). entry_forms is the single source of truth going forward.

-- ---------------------------------------------------------------------------
-- entry_forms  (morphological forms — generalizes entry_conjugations to also
-- cover noun/adjective inflection: plural, gender agreement, etc. Two uses,
-- distinguished by `kind` (issue #803, docs/multilang.md has the full model):
--   kind='conjugation': paradigm=tense (e.g. 'présent'), slot=person
--                        (e.g. 'je', '' for impersonal forms)
--   kind='inflection':  paradigm=dimension (e.g. 'nombre', 'genre'),
--                        slot=value (e.g. 'pluriel', 'féminin')
-- idx_entry_forms_form is required for forms_lookup(): the knowledge-base
-- annotator runs "is this surface form one Daniel already knows" hundreds of
-- times per article.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entry_forms (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id  INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    kind     TEXT NOT NULL DEFAULT 'conjugation',
    paradigm TEXT NOT NULL,
    slot     TEXT NOT NULL DEFAULT '',
    form     TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    UNIQUE(word_id, paradigm, slot)
);
CREATE INDEX IF NOT EXISTS idx_entry_forms_form ON entry_forms(form);
CREATE INDEX IF NOT EXISTS idx_entry_forms_word ON entry_forms(word_id);

-- ---------------------------------------------------------------------------
-- entry_examples
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entry_examples (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id         INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    example_zh      TEXT NOT NULL,
    example_pinyin  TEXT,
    example_en      TEXT,           -- English translation of the example
    example_de      TEXT,
    position        INTEGER NOT NULL,
    example_type    TEXT NOT NULL DEFAULT 'example'
                        CHECK(example_type IN ('example', 'similar'))
                        -- 'example': normal usage example; 'similar': similar sentence (sentence type)
    -- Note: deduplication enforced in application layer (INSERT OR IGNORE check on example_zh)
);

-- ---------------------------------------------------------------------------
-- entry_grammar_structures  (grammar patterns within sentence entries)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entry_grammar_structures (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id     INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    structure   TEXT NOT NULL,      -- e.g. "忘记如何 + 动词"
    explanation TEXT,               -- prose explanation
    example_zh  TEXT,               -- short example phrase
    position    INTEGER NOT NULL DEFAULT 0
);

-- ---------------------------------------------------------------------------
-- characters
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS characters (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    char            TEXT NOT NULL UNIQUE,
    traditional     TEXT,
    pinyin          TEXT,
    hsk_level       INTEGER,
    etymology       TEXT,
    other_meanings  TEXT,   -- JSON array
    compounds       TEXT    -- DEPRECATED: use character_compounds table; kept for migration only
);

-- ---------------------------------------------------------------------------
-- character_compounds  (normalised compound rows linked to a character)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS character_compounds (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    char_id     INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    compound_zh TEXT NOT NULL,      -- simplified Chinese compound, e.g. 绝望
    pinyin      TEXT,
    meaning     TEXT,               -- English/German gloss
    position    INTEGER NOT NULL DEFAULT 0,
    UNIQUE(char_id, compound_zh)
);

-- ---------------------------------------------------------------------------
-- entry_characters  (junction table — formerly word_characters)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entry_characters (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id             INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    char_id             INTEGER NOT NULL REFERENCES characters(id),
    position            INTEGER NOT NULL,
    meaning_in_context  TEXT,
    UNIQUE(word_id, char_id)
);

-- ---------------------------------------------------------------------------
-- cards  (owns deck_id — one card per entry per category, globally unique)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cards (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id     INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    deck_id     INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
    category    TEXT NOT NULL CHECK(category IN ('listening', 'reading', 'creating')),
    state       TEXT NOT NULL DEFAULT 'new'
                    CHECK(state IN ('new', 'learning', 'review', 'relearn', 'suspended')),

    -- due: ISO datetime for learning/relearn, ISO date for new/review
    due         TEXT NOT NULL DEFAULT (date('now')),

    step_index  INTEGER NOT NULL DEFAULT 0,
    interval    INTEGER NOT NULL DEFAULT 0,     -- days
    ease        REAL    NOT NULL DEFAULT 2.5,   -- SM-2 legacy; unused under FSRS scheduling
    repetitions INTEGER NOT NULL DEFAULT 0,
    lapses      INTEGER NOT NULL DEFAULT 0,

    -- FSRS memory state (NULL until the card first graduates out of learning)
    stability   REAL,                            -- days-to-90%-retention
    difficulty  REAL,                            -- 1–10 intrinsic hardness
    last_review TEXT,                            -- ISO date of the previous review (for elapsed-days / R)

    -- Again presses while in new/learning/relearn (drives the learning leech check)
    learning_again_count INTEGER NOT NULL DEFAULT 0,

    -- set to 1 when the card was suspended by leech detection (vs. manual suspend)
    is_leech    INTEGER NOT NULL DEFAULT 0,

    -- when the leech flag was set (NULL when not a leech); drives the Leeched
    -- browse sort. Cleared back to NULL whenever the leech flag is cleared.
    leeched_at  TEXT,

    -- Temporary burial: card is hidden until this date (resets automatically next day)
    buried_until TEXT,

    -- soft delete: set when moved to trash, hard-deleted after 30 days
    deleted_at   TEXT,

    -- saved before suspension so it can be restored on unsuspend
    pre_suspend_state TEXT,

    -- free-text note the user leaves for the next time this card comes up
    next_note TEXT,

    -- Unused since probation was removed; kept so old databases and sync keep working.
    probationINTEGER NOT NULL DEFAULT 0,

    UNIQUE(word_id, category)
);

-- ---------------------------------------------------------------------------
-- review_log
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS review_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id         INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    reviewed_at     TEXT NOT NULL DEFAULT (datetime('now')),
    rating          INTEGER NOT NULL CHECK(rating IN (1, 2, 3, 4)),
    user_response   TEXT,       -- what the user typed (creating category)
    ai_score        INTEGER,    -- future: AI evaluation score
    duration_ms     INTEGER,    -- time spent on this review in milliseconds (NULL for legacy rows)
    state           TEXT,       -- card state at review time (new/learning/review/relearn) — NULL for legacy rows
    last_interval   INTEGER     -- the interval (days) the card had when shown, i.e. the interval being tested
                                -- (used to tell "learned/mature" reviews apart) — NULL for legacy rows
);

-- ---------------------------------------------------------------------------
-- stories
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stories (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    date            TEXT NOT NULL,  -- YYYY-MM-DD
    -- 'again' = sentinel category for single-sentence regenerations triggered by an
    -- Again rating; kept out of the normal per-category story queries (see stories.py).
    category        TEXT NOT NULL CHECK(category IN ('listening', 'reading', 'creating', 'unified', 'again')),
    deck_id         INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
    generated_at    TEXT NOT NULL DEFAULT (datetime('now')),
    prompt_text     TEXT,         -- full AI prompt used to generate this story (NULL for legacy rows)
    topic           TEXT,         -- user-specified topic/theme (NULL if none given)
    gen_params      TEXT,         -- JSON of the generation settings (mode/model/grammar/max_hsk/chapter_ids)
                                  -- so the "Again" regeneration can match the deck's style (NULL for legacy rows)
    lang            TEXT          -- target language of this story (issue #436); NULL = legacy row, treated as 'zh'.
                                  -- Needed because an aggregate deck (e.g. "All") can hold stories of several
                                  -- languages for the same (date, category, deck_id) — lang disambiguates them.
    -- NO unique constraint: multiple stories per (date, category, deck) allowed
    -- active story = latest generated_at
    -- stories are NEVER auto-deleted
);

-- ---------------------------------------------------------------------------
-- story_sentences  (formerly 'sentences')
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS story_sentences (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    story_id    INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,
    sentence_zh TEXT NOT NULL,
    sentence_en TEXT NOT NULL DEFAULT '',
    sentence_de TEXT,
    sentence_fr TEXT,
    tokens      TEXT,
    concept_en  TEXT,
    concept_zh  TEXT,
    reasoning_zh TEXT,
    source_url  TEXT,
    context_de  TEXT,
    source_title TEXT,
    source_name TEXT,
    -- starred during review as a good example to learn from when tuning prompts (#692)
    starred     INTEGER NOT NULL DEFAULT 0,
    starred_at  TEXT,
    -- flagged during review as a bad example — grammar mistakes / awkward
    -- phrasing worth fixing in the prompt (#854, the mirror image of starred)
    flagged     INTEGER NOT NULL DEFAULT 0,
    flagged_at  TEXT,
    -- verb slot rotation (#1295): "ind_pret:3s" + its card label ("Indefinido · 3. Sg.")
    verb_slot   TEXT,
    grammar_hint TEXT,
    -- why this tense (German, written together with the LLM translation, #1485)
    tense_reason TEXT,
    -- legacy, feature removed (#1536; was Folgesatz #1401): old rows are filtered
    -- out (followup_word_id IS NULL), nothing writes this column any more
    followup_word_id INTEGER,
    -- language of this sentence in a multi-language story (#1378); NULL = the story's lang
    lang        TEXT,
    UNIQUE(story_id, position)
);

-- ---------------------------------------------------------------------------
-- story_sentence_words  (many-to-many: sentences ↔ vocab entries)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS story_sentence_words (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sentence_id INTEGER NOT NULL REFERENCES story_sentences(id) ON DELETE CASCADE,
    word_id     INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    UNIQUE(sentence_id, word_id)
);

-- ---------------------------------------------------------------------------
-- api_call_log
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS api_call_log (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    called_at            TEXT NOT NULL DEFAULT (datetime('now')),
    model                TEXT NOT NULL,
    input_tokens         INTEGER NOT NULL,
    output_tokens        INTEGER NOT NULL,
    purpose              TEXT NOT NULL DEFAULT 'story',
    cached_input_tokens  INTEGER NOT NULL DEFAULT 0,
    action_id            TEXT,
    action_label         TEXT,
    prompt               TEXT,
    response             TEXT
);

-- ---------------------------------------------------------------------------
-- prompt_templates — user-edited story prompt templates (issue #581);
-- no row for a mode = built-in default (ai.DEFAULT_PROMPT_TEMPLATES)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS prompt_templates (
    mode        TEXT PRIMARY KEY,
    template    TEXT NOT NULL,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------------------------------------------------------------------------
-- prompt_presets — 每个故事模式可保存多个命名提示词版本（issue #610）；
-- 每个 mode 最多一行 is_active=1；无生效行 = 用 ai.DEFAULT_PROMPT_TEMPLATES
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS prompt_presets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    mode        TEXT NOT NULL,
    name        TEXT NOT NULL,
    template    TEXT NOT NULL,
    is_active   INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(mode, name)
);

-- ---------------------------------------------------------------------------
-- entry_components  (formerly note_components — links sentences/chengyu to their component vocabulary)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entry_components (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id     INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    word_id     INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,
    UNIQUE(note_id, word_id)
);

-- ---------------------------------------------------------------------------
-- structures  (future)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS structures (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern     TEXT NOT NULL,
    description TEXT,
    example_zh  TEXT,
    example_en  TEXT
);

-- ---------------------------------------------------------------------------
-- grammar_points  (type: grammar — reference only, no SRS cards)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS grammar_points (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL UNIQUE,   -- display name, e.g. "所 (suǒ) – Nominalisierung"
    level           TEXT,                   -- e.g. "5-6"
    structure       TEXT,                   -- e.g. "所 + Verb + 的 (+ Nomen)"
    meaning         TEXT,                   -- short gloss
    usage           TEXT,                   -- long prose explanation
    cultural_note   TEXT,
    date_added      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------------------------------------------------------------------------
-- grammar_examples
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS grammar_examples (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    grammar_id  INTEGER NOT NULL REFERENCES grammar_points(id) ON DELETE CASCADE,
    example_zh  TEXT NOT NULL,
    pinyin      TEXT,
    example_de  TEXT,
    structure   TEXT,                       -- structural annotation, e.g. "我 + 所 + 知道 + 的"
    position    INTEGER NOT NULL DEFAULT 0
);

-- ---------------------------------------------------------------------------
-- grammar_patterns  (common_patterns in YAML)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS grammar_patterns (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    grammar_id  INTEGER NOT NULL REFERENCES grammar_points(id) ON DELETE CASCADE,
    pattern     TEXT NOT NULL,              -- e.g. "所 + V + 的"
    meaning     TEXT,
    example     TEXT,
    position    INTEGER NOT NULL DEFAULT 0
);

-- ---------------------------------------------------------------------------
-- grammar_comparisons  (comparisons in YAML)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS grammar_comparisons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    grammar_id  INTEGER NOT NULL REFERENCES grammar_points(id) ON DELETE CASCADE,
    title       TEXT,
    explanation TEXT,
    position    INTEGER NOT NULL DEFAULT 0
);

-- ---------------------------------------------------------------------------
-- grammar_expressions  (fixed_expressions in YAML)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS grammar_expressions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    grammar_id  INTEGER NOT NULL REFERENCES grammar_points(id) ON DELETE CASCADE,
    expression  TEXT NOT NULL,
    meaning     TEXT,
    position    INTEGER NOT NULL DEFAULT 0
);

-- ---------------------------------------------------------------------------
-- preset_category_overrides
-- Per-category scheduling overrides for a preset.
-- NULL fields mean "use the preset default".
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS preset_category_overrides (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    preset_id           INTEGER NOT NULL REFERENCES deck_presets(id) ON DELETE CASCADE,
    category            TEXT NOT NULL CHECK(category IN ('listening', 'reading', 'creating')),
    new_per_day         INTEGER,
    reviews_per_day     INTEGER,
    learning_steps      TEXT,
    graduating_interval INTEGER,
    easy_interval       INTEGER,
    relearning_steps    TEXT,
    minimum_interval    INTEGER,
    leech_threshold     INTEGER,
    learning_leech_threshold INTEGER,
    leech_action        TEXT CHECK(leech_action IN ('suspend', 'tag')),
    UNIQUE(preset_id, category)
);

-- ---------------------------------------------------------------------------
-- category_presets (#1372)
-- Binds (language, category) to a preset. When a row exists, cards/decks of
-- that category in that language use the bound preset instead of
-- decks.preset_id. decks.preset_id is never rewritten.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS category_presets (
    lang      TEXT NOT NULL,
    category  TEXT NOT NULL CHECK (category IN ('listening','reading','creating')),
    preset_id INTEGER NOT NULL REFERENCES deck_presets(id),
    PRIMARY KEY (lang, category)
);

-- ---------------------------------------------------------------------------
-- lang_presets (#1900)
-- Which preset is a non-Chinese language's default (Chinese uses is_default).
-- Two languages may share one preset.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS lang_presets (
    lang      TEXT PRIMARY KEY,
    preset_id INTEGER NOT NULL REFERENCES deck_presets(id)
);

-- ---------------------------------------------------------------------------
-- Performance indexes
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_cards_deck_cat_state
    ON cards(deck_id, category, state);

CREATE INDEX IF NOT EXISTS idx_cards_word_id
    ON cards(word_id);

CREATE INDEX IF NOT EXISTS idx_cards_due
    ON cards(due);

CREATE INDEX IF NOT EXISTS idx_review_log_card_date
    ON review_log(card_id, reviewed_at);

-- Supports calendar-stats / card-evolution date-range scans over review_log
-- that aren't filtered by a specific card_id (issue #513).
CREATE INDEX IF NOT EXISTS idx_review_log_reviewed_at
    ON review_log(reviewed_at);

-- ---------------------------------------------------------------------------
-- review_operations (#1748, T21/T22): one row per rating. The client-made
-- op_id makes a retried request idempotent; undo_json is the persisted Undo
-- record (so Undo survives a restart). Additive: older code ignores the table.
-- Lives in each account's own database, hence no account column.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS review_operations (
    op_id          TEXT PRIMARY KEY,
    card_id        INTEGER NOT NULL,
    log_id         INTEGER,
    client_session TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    response_json  TEXT NOT NULL,
    undo_json      TEXT NOT NULL,
    undone_at      TEXT,
    -- how the operation was closed: 'undone' (reverted), 'skipped' (card changed
    -- since, nothing reverted, the review stays stored), 'card_deleted'
    undo_outcome   TEXT
);
CREATE INDEX IF NOT EXISTS idx_review_operations_session
    ON review_operations(client_session, created_at);

-- ---------------------------------------------------------------------------
-- Morning pregen configuration (issue #473): per deck+category story mode the
-- 06:00 pregen uses — independent of whatever was regenerated during the day
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pregen_config (
    deck_id  INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK(category IN ('listening', 'reading', 'creating', 'unified')),
    lang     TEXT NOT NULL DEFAULT 'zh',
    mode     TEXT NOT NULL,
    max_hsk  INTEGER NOT NULL DEFAULT 3,
    PRIMARY KEY (deck_id, category, lang)
);

-- ---------------------------------------------------------------------------
-- Generic key/value app settings (issue #528): global scalar toggles that
-- don't belong to any deck/category. First key: pregen_enabled — the master
-- switch for morning pre-generation (POST /api/pregen-today short-circuits
-- when it's not '1').
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS app_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- ---------------------------------------------------------------------------
-- Words Daniel already knows without ever having studied them here (#710).
-- Pure marker: no card, no deck, no scheduling — the only thing this table
-- does is widen zh_annotate's "already known" test, which until now was
-- "exists in entries.word_zh". Everything downstream (inline annotations in
-- both summaries, the HSK word table under an episode) follows from that one
-- test, so a word marked here quietly stops being flagged everywhere at once.
-- ---------------------------------------------------------------------------
-- lang (#803): known_words was PK'd on word_zh alone, which is wrong for the
-- same reason entries.word_zh is — French/Spanish share surface forms, so
-- marking a French word known must not silently mark an identical-looking
-- Spanish word known too.
CREATE TABLE IF NOT EXISTS known_words (
    word_zh  TEXT NOT NULL,
    lang     TEXT NOT NULL DEFAULT 'zh',
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (word_zh, lang)
);

-- ---------------------------------------------------------------------------
-- In-app AI dictionary (#746): Daniel used to paste words into a chat AI and
-- copy the answer into the add-word box by hand. This table stores each
-- lookup's full structured result (see ai.dictionary_lookup()) so the /dict
-- page can show a searchable history below the query box. Adding a word from
-- a result still goes through /api/add-word-ai (#643's single add pipeline)
-- — this table only remembers what the dictionary said, not any card state.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dict_queries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    query       TEXT NOT NULL,              -- user's raw input, verbatim
    lang        TEXT NOT NULL DEFAULT 'zh', -- target vocabulary language (only 'zh' for now)
    input_lang  TEXT,                       -- AI-detected input language: zh|de|en|fr
    kind        TEXT,                       -- chinese|word|phrase|sentence
    headline    TEXT,                       -- short display title, denormalized so the
                                             -- history list doesn't need to parse result_json for every row
    result_json TEXT NOT NULL,              -- full JSON returned by ai.dictionary_lookup()
    model       TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_dict_queries_created ON dict_queries(created_at DESC);

-- Mac quick panel chat history (#1584): the client owns the turns and PUTs the
-- whole conversation after every successful send; the server only stores it.
CREATE TABLE IF NOT EXISTS quick_chats (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lang       TEXT NOT NULL DEFAULT 'zh',
    title      TEXT NOT NULL DEFAULT '',
    turns_json TEXT NOT NULL,                -- JSON array of turns
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_quick_chats_updated ON quick_chats(updated_at DESC);

-- ---------------------------------------------------------------------------
-- Sentence-block translation cache (#1177): the read-along full-screen "译"
-- toggle asks routes/knowledge.py's translate_sentences() to gloss every
-- block with a German translation. Without a cache, re-opening the same
-- article/chapter — or two readers of the same knowledge item — pays for the
-- same Google Translate round trip every time. Keyed on the exact source
-- text (a hash, since text can be long), not on any episode/book id: the
-- same sentence appearing in two places should hit the same cache row.
-- Only successful, non-empty translations are stored — an empty result means
-- the source-language check in translate_sentences() rejected it as
-- same-as-source, and remembering that would be wrong to reuse if the
-- translator later recovers.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sentence_translations (
    lang        TEXT NOT NULL,     -- source reading language (zh/fr/es)
    target      TEXT NOT NULL,     -- 'de'
    text_hash   TEXT NOT NULL,     -- sha256 of the exact source text
    text        TEXT NOT NULL,
    translation TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (lang, target, text_hash)
);

-- ---------------------------------------------------------------------------
-- Conjugation pattern scheduler (#1395). A Spanish verb card's story sentence
-- carries a (tense, person) slot; besides the vocabulary rating the user rates
-- the CONJUGATION (right/wrong). That rating feeds a separate FSRS scheduler
-- whose items are conjugation PATTERNS (conj_patterns.py: "reg:ind_pres:ar",
-- "irr:ind_pret:strong_u", ...), not verbs: a miss brings the same pattern
-- back with another verb. Each pattern has two independent states: 'recog'
-- (reading + listening cards) and 'prod' (creating cards).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS conj_patterns (
    lang         TEXT NOT NULL,
    pattern      TEXT NOT NULL,
    mode         TEXT NOT NULL CHECK(mode IN ('recog','prod')),
    state        TEXT NOT NULL DEFAULT 'new',   -- new | learning | review
    stability    REAL,
    difficulty   REAL,
    due          TEXT,                          -- ISO date
    last_review  TEXT,                          -- ISO date
    reps         INTEGER NOT NULL DEFAULT 0,
    lapses       INTEGER NOT NULL DEFAULT 0,
    -- Same-day rule: only the first rating of a day counts as a success, a
    -- first failure can still be corrected once. day_before = JSON snapshot of
    -- the state fields before that day's first rating (NULL = brand new).
    day          TEXT,
    day_before   TEXT,
    day_failed   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (lang, pattern, mode)
);

CREATE TABLE IF NOT EXISTS conj_review_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    lang         TEXT NOT NULL,
    pattern      TEXT NOT NULL,
    mode         TEXT NOT NULL,
    ok           INTEGER NOT NULL,
    card_id      INTEGER,
    sentence_id  INTEGER,
    slot         TEXT,
    lemma        TEXT,
    form         TEXT,
    reviewed_day TEXT NOT NULL,
    reviewed_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_conj_review_log_pattern
    ON conj_review_log(lang, mode, pattern);

-- ---------------------------------------------------------------------------
-- Language errors (#1935): corrections of the owner's foreign-language
-- mistakes, sent by a hook on his Mac, and the daily analysis per language.
-- received_at / analyzed_at / attempted_at are UTC; occurred_at is as sent.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS language_errors (
    id          TEXT PRIMARY KEY,
    lang        TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    wrong       TEXT NOT NULL,
    correct     TEXT NOT NULL,
    pinyin      TEXT NOT NULL DEFAULT '',
    explanation TEXT NOT NULL DEFAULT '',
    message     TEXT,
    received_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_language_errors_lang
    ON language_errors(lang, occurred_at);

-- A failed attempt only sets attempted_at/last_error: the old report stays.
CREATE TABLE IF NOT EXISTS language_error_reports (
    lang            TEXT PRIMARY KEY,
    analyzed_at     TEXT,
    errors_analyzed INTEGER,
    payload         TEXT,
    attempted_at    TEXT,
    last_error      TEXT
);
