// The page «Речь в текст» without a browser: phrases of a transcript, a mended phrase given its times, the word under the sound.
import assert from 'node:assert/strict';
import test from 'node:test';

import { baseName, madeTexts, phrasesOf, retime, savedTexts, stamp, wordAt, wordsOf } from '../src/buildbible/extensions/speech_studio/ui/rules.mjs';

const w = (word, start, end, after) => ({ word, start, end, ...(after ? { after } : {}) });

test('a transcript is cut into phrases at breaks, pauses and the ends of sentences', () => {
  const words = [w('Привет,', 0, .4), w('как', .5, .7), w('дела?', .8, 1.2), w('Хорошо.', 2.5, 3), w('А', 3.1, 3.2), w('у', 3.3, 3.4),
    w('тебя', 3.5, 3.8), w('как?', 3.9, 4.2, '\n\n'), w('Тоже', 4.3, 4.6)];
  const phrases = phrasesOf(words);
  assert.deepEqual(phrases.map(p => [p.from, p.to]), [[0, 3], [3, 8], [8, 9]], 'a pause of 1.3 s ends one; a short sentence does not end the next; the paragraph does');
  assert.deepEqual([phrases[0].start, phrases[0].end], [0, 1.2]);
  const long = Array.from({ length: 50 }, (_, i) => w(`слово${i}`, i * .3, i * .3 + .2));
  assert.ok(phrasesOf(long).every(p => p.to - p.from <= 24), 'speech without a pause is still cut');
  assert.deepEqual(phrasesOf([]), []);
});

test('a mended phrase keeps the times of the words that stayed and shares the rest', () => {
  const old = [w('мама', 1, 1.4), w('мыла', 1.5, 1.9), w('раму', 2, 2.5, '\n')];
  const same = retime(old, 'Мама мыла раму.');
  assert.deepEqual(same.map(x => [x.word, x.start, x.end]), [['Мама', 1, 1.4], ['мыла', 1.5, 1.9], ['раму.', 2, 2.5]], 'case and punctuation do not lose a word');
  assert.equal(same[2].after, '\n', 'the break after the phrase stays');

  const replaced = retime(old, 'мама вымыла окно');
  assert.deepEqual(replaced[0], { word: 'мама', start: 1, end: 1.4 });
  assert.equal(replaced[1].start, 1.5, 'new words take the time of those they replaced');
  assert.equal(replaced[2].end, 2.5);
  assert.ok(replaced[1].end <= replaced[2].start + 1e-9 && replaced[1].end > replaced[1].start);

  const more = retime(old, 'мама очень мыла раму');
  assert.equal(more.length, 4);
  assert.ok(more[1].start >= 1.4 && more[1].end <= 1.5 + 1e-9, 'a word put between two goes into the gap between them');
  for (let i = 1; i < more.length; i += 1) assert.ok(more[i].start >= more[i - 1].start, 'times go forward');

  assert.deepEqual(retime(old, '   '), [], 'an empty phrase is removed');
  const fewer = retime(old, 'мама раму');
  assert.deepEqual(fewer.map(x => x.start), [1, 2]);
});

test('the word under the sound and what a report gives', () => {
  const words = [w('а', 0, .2), w('б', .5, .7), w('в', 1, 1.2)];
  assert.deepEqual([wordAt(words, -1), wordAt(words, 0), wordAt(words, .6), wordAt(words, .9), wordAt(words, 5)], [-1, 0, 1, 1, 2]);
  const read = wordsOf({ words: [w('да', 0, .3, '\n'), { word: '', start: 1, end: 2 }, { word: 'нет', start: 'x', end: 2 }, w('ну', .5, .9), w('ой', .2, .3)] });
  assert.deepEqual(read, [w('да', 0, .3, '\n'), w('ну', .5, .9)], 'a word that goes back in time or has no time is left out');
  assert.deepEqual([stamp(7.9), stamp(723), stamp(3723)], ['0:07', '12:03', '1:02:03']);
  assert.deepEqual([baseName('Интервью 01.mp4'), baseName('...'), baseName('a/b?.wav')], ['Интервью-01', 'speech', 'a-b']);
  const job = { id: 'j1', operation: 'speech-to-text', status: 'preview', at: '2026-12-31', params: { engine: 'speech-tinyasr' }, inputs: { media: { asset: 'take', sha: 'x' } },
    outputs: { report: { file: 'transcript.json' }, text: { file: 'transcript.txt' }, subtitles: { file: 'subtitles.srt' } } };
  assert.deepEqual(madeTexts([job, { ...job, status: 'failed' }]), [{ job: 'j1', at: '2026-12-31', engine: 'speech-tinyasr', title: 'take',
    report: 'jobs/j1/transcript.json', text: 'jobs/j1/transcript.txt', subtitles: 'jobs/j1/subtitles.srt' }]);
});

test('the texts he kept are found by their three files, the newest first', () => {
  const kept = (asset, file, at) => ({ asset, file, sha: 's', log: [{ at: '2026-01-01' }, { at }] });
  const assets = [kept('a-words', 'assets/a-words/revs/s/a.json', '2026-12-30'), kept('a-text', 'assets/a-text/revs/s/a.txt', '2026-12-30'),
    kept('a-subtitles', 'assets/a-subtitles/revs/s/a.srt', '2026-12-30'), kept('b-words', 'assets/b-words/revs/s/b.json', '2026-12-31'),
    kept('b-text', 'assets/b-text/revs/s/b.txt', '2026-12-31'), kept('lone-words', 'assets/lone-words/revs/s/l.json', '2026-12-31'),
    kept('take', 'assets/take/revs/s/take.wav', '2026-12-31')];
  assert.deepEqual(savedTexts(assets), [
    { saved: 'b-words', name: 'b', at: '2026-12-31', file: 'assets/b-words/revs/s/b.json', text: 'assets/b-text/revs/s/b.txt', subtitles: '' },
    { saved: 'a-words', name: 'a', at: '2026-12-30', file: 'assets/a-words/revs/s/a.json', text: 'assets/a-text/revs/s/a.txt', subtitles: 'assets/a-subtitles/revs/s/a.srt' }],
  'a words file without its text is not one of the kept texts');
});
