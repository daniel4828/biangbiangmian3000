const test = require('node:test');
const assert = require('node:assert/strict');
const { splitChunks, base, pickTarget, cleanWord, wordLang, candidateLangs, certainLang, isChinese, parseGoogle } = require('../static/translate-core.js');

const join = chunks => chunks.map(c => c.text + c.sep).join('');

test('short text is one chunk', () => {
  assert.deepEqual(splitChunks('a\nb'), [{ text: 'a\nb', sep: '' }]);
});

test('cuts at newlines and joins back to the input', () => {
  const input = 'aaaa\nbbbb\n\n\ncccc\n';
  const chunks = splitChunks(input, 9);
  assert.equal(join(chunks), input);
  assert.equal(chunks[0].text, 'aaaa\nbbbb');
  assert.ok(chunks.every(c => c.text.length <= 9));
});

test('an over-long line is cut hard', () => {
  const input = 'x'.repeat(25) + '\nend';
  const chunks = splitChunks(input, 10);
  assert.equal(join(chunks), input);
  assert.ok(chunks.every(c => c.text.length <= 10));
});

test('a surrogate pair is never split', () => {
  const chunks = splitChunks('abc\u{20000}def', 4);
  assert.equal(join(chunks), 'abc\u{20000}def');
  assert.equal(chunks[0].text, 'abc');
});

test('base and pickTarget', () => {
  assert.equal(base('zh-CN'), 'zh');
  assert.equal(base(null), '');
  assert.equal(pickTarget('es', 'de', 'zh'), 'de');
  assert.equal(pickTarget('de', 'de', 'zh'), 'zh');
  assert.equal(pickTarget('zh-CN', 'zh', 'zh'), 'zh');
  assert.equal(pickTarget(null, 'de', 'zh'), 'de');
});

test('cleanWord trims punctuation and whitespace', () => {
  assert.equal(cleanWord('  „Haus“, '), 'Haus');
  assert.equal(cleanWord('¿qué   tal?'), 'qué tal');
  assert.equal(cleanWord('（你好）。'), '你好');
  assert.equal(cleanWord("l'ami"), "l'ami");
  assert.equal(cleanWord(' … '), '');
  assert.equal(cleanWord('x'.repeat(201)), '');
});

test('wordLang', () => {
  assert.equal(wordLang('你好', 'de'), 'zh');
  assert.equal(wordLang('casa', 'es-ES'), 'es');
  assert.equal(wordLang('casa', null), null);
});

test('candidateLangs', () => {
  const all = ['zh', 'es', 'fr'];
  assert.deepEqual(candidateLangs('reprimió', all), ['es']);
  assert.deepEqual(candidateLangs('casa', all), ['es', 'fr']);
  assert.deepEqual(candidateLangs('casa', ['zh', 'es']), ['es']);
  assert.deepEqual(candidateLangs('Straße', all), []);
  assert.deepEqual(candidateLangs('你好', ['zh', 'es']), ['zh']);
  assert.deepEqual(candidateLangs('привет', all), []);
  assert.deepEqual(candidateLangs('123', all), []);
  assert.deepEqual(candidateLangs('où', ['es', 'fr']), ['fr']);
});

test('certainLang only answers when the letters prove the language', () => {
  assert.equal(certainLang('你好', ['zh', 'es', 'fr']), 'zh');
  assert.equal(certainLang('reprimió', ['zh', 'es']), 'es');
  assert.equal(certainLang('casa', ['zh', 'es']), null);
  assert.equal(certainLang('Straße', ['zh', 'es', 'fr']), null);
  assert.equal(certainLang('où', ['zh', 'es']), null);
});

test('parseGoogle joins the segments and keeps the detected language', () => {
  assert.deepEqual(parseGoogle([[['Hallo. ', 'Hola. '], ['Welt', 'Mundo'], [null, null, 'x']], null, 'es']),
    { text: 'Hallo. Welt', detected: 'es' });
  assert.equal(parseGoogle([[['Hallo', 'Hola']]]).detected, null);
  assert.throws(() => parseGoogle({ error: 1 }));
  assert.throws(() => parseGoogle([[]]));
});

test('Chinese text gets pinyin, Japanese does not', () => {
  assert.equal(isChinese('今天', null), true);
  assert.equal(isChinese('Heute 今天', 'de'), true);
  assert.equal(isChinese('日本語です', null), false);
  assert.equal(isChinese('日本', 'ja'), false);
  assert.equal(isChinese('Hallo', 'zh'), false);
});
