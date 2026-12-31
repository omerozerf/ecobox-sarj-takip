// Run: node --test tests/site/  (also run by tests/test_site_prose.py when Node is installed).
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { ChargeMemory, deviceStorage, KEEP_MS } from '../../site/charge-memory.js';

const at = Date.parse('2026-12-31T09:00:00Z');

/** Node has no usable `localStorage` here, so this is also the blocked-browser fallback. */
const memory = () => new ChargeMemory(deviceStorage());

test('an entry comes back with the moment it was typed', () => {
  const m = memory();
  assert.equal(m.load(at), null);
  m.save({ percent: 40, at });
  assert.deepEqual(m.load(at + 60_000), { percent: 40, at });
  m.save({ percent: 0, at });
  assert.deepEqual(m.load(at), { percent: 0, at });
});

test('an entry is forgotten after a day', () => {
  const m = memory();
  m.save({ percent: 40, at });
  assert.notEqual(m.load(at + KEEP_MS - 1), null);
  assert.equal(m.load(at + KEEP_MS), null);
});

test('clearing or mistyping the field forgets the last entry', () => {
  for (const percent of [null, NaN]) {
    const m = memory();
    m.save({ percent: 40, at });
    m.save({ percent, at });
    assert.equal(m.load(at), null);
  }
});
