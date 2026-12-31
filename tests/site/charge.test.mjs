// Run: node --test tests/site/  (also run by tests/test_site_prose.py when Node is installed).
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { detail, finishTimes, parsePercent, spoken } from '../../site/charge.js';
import { dayWord } from '../../site/format.js';

// Five minutes a percent up to 84, ten above: easy to check by hand.
const CHARGE = {
  power_kw: 10,
  minutes_from_empty: Array.from({ length: 101 }, (_, p) => Math.min(p, 84) * 5 + Math.max(p - 84, 0) * 10),
};
const at = Date.parse('2026-12-31T09:00:00Z'); // 12:00 in Istanbul

test('the typed percent', () => {
  assert.equal(parsePercent('40'), 40);
  assert.equal(parsePercent(' %40 '), 40);
  assert.equal(parsePercent('0'), 0);
  assert.equal(parsePercent('100'), 100);
  assert.equal(parsePercent(''), null);
  assert.equal(parsePercent('%'), null);
  for (const bad of ['101', '40,5', '-5', 'kırk', '1000']) assert.ok(Number.isNaN(parsePercent(bad)), bad);
});

test('both targets count from the given moment', () => {
  assert.deepEqual(finishTimes(CHARGE, 40, at), [
    { target: 80, minutes: 200, finishAt: at + 200 * 60_000 },
    { target: 100, minutes: 380, finishAt: at + 380 * 60_000 },
  ]);
});

test('a target already reached has no time', () => {
  const reached = (percent) => finishTimes(CHARGE, percent, at).map((f) => f.finishAt == null);
  assert.deepEqual(reached(79), [false, false]);
  assert.deepEqual(reached(80), [true, false]);
  assert.deepEqual(reached(100), [true, true]);
});

test('the spoken line: both times, a finished one, a mistake', () => {
  assert.equal(spoken(CHARGE, 40, at), '%80: 15:20. %100: 18:20.');
  assert.equal(spoken(CHARGE, 90, at), '%80: zaten ulaştı. %100: 13:40.');
  assert.equal(spoken(CHARGE, NaN, at), '0 ile 100 arasında tam sayı yaz.');
  assert.equal(spoken(CHARGE, null, at), '');
});

test('later on, the same percent takes as long but finishes later', () => {
  const later = at + 45 * 60_000;
  const [eighty] = finishTimes(CHARGE, 40, later);
  assert.equal(detail(eighty), '3 sa 20 dk sürer');
  assert.equal(spoken(CHARGE, 40, later), '%80: 16:05. %100: 19:05.');
});

test('the day word follows the Istanbul calendar, across the year too', () => {
  assert.equal(dayWord(Date.parse('2026-12-31T20:59:00Z'), at), ''); // 23:59
  assert.equal(dayWord(Date.parse('2026-12-31T21:00:00Z'), at), 'yarın'); // 00:00
  assert.equal(dayWord(at, Date.parse('2026-12-31T21:00:00Z')), 'dün');
  assert.equal(dayWord(at, Date.parse('2027-01-03T09:00:00Z')), '31 Ara');
});
