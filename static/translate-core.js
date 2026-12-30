// DOM-free helpers of the Mac translate window (#1933, translate.html). Loaded
// as a plain script there; tests/translate_core.test.cjs requires it in Node.

// Cut at `max` characters without splitting a surrogate pair.
function cutPoint(text, max) {
  const c = text.charCodeAt(max - 1);
  return c >= 0xd800 && c <= 0xdbff ? max - 1 : max;
}

// [{text, sep}] with every text <= max, cut at newlines (an over-long line is
// cut hard). Joining text + sep gives the input back.
function splitChunks(input, max = 4000) {
  const chunks = [];
  let current = null;
  const flush = () => {
    if (current !== null) chunks.push({ text: current, sep: '\n' });
    current = null;
  };
  for (let line of String(input).split('\n')) {
    if (line.length > max) {
      flush();
      while (line.length > max) {
        const n = cutPoint(line, max);
        chunks.push({ text: line.slice(0, n), sep: '' });
        line = line.slice(n);
      }
      current = line;
    } else if (current === null) {
      current = line;
    } else if (current.length + 1 + line.length <= max) {
      current += '\n' + line;
    } else {
      flush();
      current = line;
    }
  }
  if (current !== null) chunks.push({ text: current, sep: '' });
  return chunks;
}

// Primary subtag: 'zh-CN' -> 'zh'.
function base(code) {
  return String(code || '').split('-')[0].toLowerCase();
}

// The language to translate into: `second` when the source already is `target`.
function pickTarget(source, target, second) {
  if (source && base(source) === base(target) && base(second) !== base(source)) return second;
  return target;
}

// Selected text -> the word to add; '' if nothing usable is left.
function cleanWord(text) {
  const edge = '[\\s.,;:!?…¿¡。，、；：！？·"\'„“”‘’«»‹›()\\[\\]{}（）【】《》「」『』]+';
  const word = String(text || '').replace(/\s+/g, ' ')
    .replace(new RegExp(`^${edge}|${edge}$`, 'g'), '');
  return word.length > 200 ? '' : word;
}

// Language of a selected word: Han characters win, else the box's language.
function wordLang(word, boxLang) {
  if (/\p{Script=Han}/u.test(word)) return 'zh';
  return base(boxLang) || null;
}

// Learning languages a text may be in while its language is still unknown.
function candidateLangs(text, learnLangs) {
  if (!/\p{L}/u.test(text)) return [];
  if (/\p{Script=Han}/u.test(text)) return learnLangs.filter(l => l === 'zh');
  const latin = learnLangs.filter(l => l !== 'zh');
  if (/[äöß]/i.test(text) || /[^\p{Script=Latin}\P{L}]/u.test(text)) return [];
  if (/[ñáíóú¿¡]/i.test(text)) return latin.filter(l => l === 'es');
  if (/[àâçèêëîïôœùû]/i.test(text)) return latin.filter(l => l === 'fr');
  return latin;
}

// The learning language the letters alone prove; null when they fit several languages.
function certainLang(text, learnLangs) {
  const found = candidateLangs(text, ['zh', 'es', 'fr', 'en']);
  return found.length === 1 && learnLangs.includes(found[0]) ? found[0] : null;
}

// Does this text get pinyin? Kanji next to kana, or a text known to be
// Japanese, does not.
function isChinese(text, lang) {
  return /\p{Script=Han}/u.test(text) && !/[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(text)
    && base(lang) !== 'ja';
}

// Answer of Google's translate_a/single -> {text, detected}.
function parseGoogle(data) {
  const parts = Array.isArray(data) && Array.isArray(data[0]) ? data[0] : [];
  const text = parts.map(p => (Array.isArray(p) && typeof p[0] === 'string' ? p[0] : '')).join('');
  if (!text.trim()) throw new Error('empty translation');
  return { text, detected: typeof data[2] === 'string' ? data[2] : null };
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { cutPoint, splitChunks, base, pickTarget, cleanWord, wordLang, candidateLangs, certainLang, isChinese, parseGoogle };
}
