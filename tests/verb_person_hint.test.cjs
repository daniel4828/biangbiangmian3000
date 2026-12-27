// #1976: the German person in front of the verb hint in the cloze blank
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

const source = require('./frontend_source.cjs').appSource();
function slice(from, to) {
  const start = source.indexOf(from);
  const end = source.indexOf(to);
  assert.ok(start !== -1 && end > start, `${from} … ${to} not found`);
  return source.slice(start, end);
}
const context = {};
vm.createContext(context);
vm.runInContext(slice('const _ROMANCE_ARTICLE_PREFIXES = {', 'function buildWordBankOrder')
  + slice('function formCardLemma', 'async function renderWordBankUI'), context);

const ES = {
  hablo: ['1s'], hablas: ['2s'], habla: ['3s', 'i2s'], hablamos: ['1p'], hablan: ['3p'],
  hablaste: ['2s'], hablaba: ['1s', '3s'], 'ha hablado': ['3s'], hable: ['1s', '3s', 'i3s'],
};
const FR = {
  parle: ['1s', '3s', 'i2s'], parles: ['2s'], parlons: ['1p', 'i1p'], parlez: ['2p', 'i2p'],
};

function hint(lang, zh, extra = {}) {
  const forms = lang === 'es' ? ES : FR;
  const card = {
    word_zh: lang === 'es' ? 'hablar' : 'parler',
    word_forms: Object.keys(forms),
    form_persons: forms,
  };
  return context.verbPersonHint(card, {sentence_zh: zh, ...extra}, lang);
}

test('the sentence slot decides the person', () => {
  assert.equal(hint('es', 'Hablas mucho.', {verb_slot: 'ind_pres:2s'}), 'du');
  assert.equal(hint('es', 'Habla mucho.', {verb_slot: 'ind_pres:3s'}), 'er/sie/es');
  assert.equal(hint('es', 'Usted habla mucho.', {verb_slot: 'ind_pres:3s'}), 'Sie');
  assert.equal(hint('es', 'Hable más alto, por favor.', {verb_slot: 'imp_aff:3s'}), 'Sie');
  assert.equal(hint('es', 'Hablado.', {verb_slot: 'part:'}), '');
});

test('a subject pronoun or the form itself gives the person', () => {
  assert.equal(hint('es', 'Ella habla mucho.'), 'sie');
  assert.equal(hint('es', 'Ayer hablaste mucho.'), 'du');
  assert.equal(hint('es', 'Pedro ha hablado hoy.'), 'er/sie/es');
});

test('the German sentence narrows ambiguous forms', () => {
  assert.equal(hint('es', 'Hablaba mucho.', {sentence_de: 'Ich sprach viel.'}), 'ich');
  assert.equal(hint('es', 'Hablaba mucho.'), 'ich/er/sie/es');
});

test('French pronouns, clitics, inversion and vous', () => {
  assert.equal(hint('fr', 'Je parle.'), 'ich');
  assert.equal(hint('fr', 'Nous nous parlons.'), 'wir');
  assert.equal(hint('fr', 'Parles-tu français ?'), 'du');
  assert.equal(hint('fr', 'Vous parlez bien.'), 'ihr/Sie');
});

test('imperative', () => {
  assert.equal(hint('es', '¡Habla más alto!'), 'du');
});

test('no hint for infinitives, Chinese and cards without form_persons', () => {
  assert.equal(hint('es', 'Quiero hablar.'), '');
  assert.equal(context.verbPersonHint({word_zh: '说', form_persons: {}}, {sentence_zh: '我说。'}, 'zh'), '');
  assert.equal(context.verbPersonHint({word_zh: 'hablar'}, {sentence_zh: 'Hablo.'}, 'es'), '');
});

test('postposed usted and split compound tenses', () => {
  assert.equal(hint('es', '¿Habla usted español?'), 'Sie');
  assert.equal(hint('es', 'Pedro ha ya hablado hoy.'), 'er/sie/es');
});
