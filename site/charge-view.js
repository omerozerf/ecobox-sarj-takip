// "Şarjım ne zaman dolar?": one field, one row per target. The estimate is tied to the moment
// the percent was typed, so it does not drift later while the page stays open or is reloaded.

import { detail, finishTimes, INVALID, minutesPerPercent, moment, parsePercent, REACHED, spoken, TARGETS } from './charge.js';
import { h, put } from './dom.js';
import { clock, dayWord, decimal } from './format.js';

/** A screen reader hears the answer once typing pauses, not after every digit. */
const SPEAK_AFTER_MS = 600;

const row = (target, finish, duration) => h('div', { class: 'charge-row' },
  h('dt', { text: `%${target}` }), finish, h('dd', { class: 'charge-duration', text: duration }));

const idle = (text) => h('dd', { class: 'charge-finish is-idle', text });

function finishCell(finishAt, now) {
  const day = dayWord(finishAt, now);
  return h('dd', { class: 'charge-finish' },
    day ? h('span', { class: 'charge-day', text: `${day} ` }) : null, clock(finishAt));
}

/** Wires the field, filled from `memory` when it kept an entry; returns {render(now)} so the day words can follow midnight. */
export function renderCharge(root, charge, memory) {
  const part = (name) => root.querySelector(`[data-charge=${name}]`);
  const [input, results, note, basis, status] = ['input', 'results', 'note', 'basis', 'status'].map(part);
  const kept = memory.load(Date.now());
  let entry = kept ?? { percent: null, at: null };
  let speaking = null;

  function rows(now) {
    if (!Number.isInteger(entry.percent)) return TARGETS.map((t) => row(t, idle('–'), ''));
    return finishTimes(charge, entry.percent, entry.at).map((f) => (f.finishAt == null
      ? row(f.target, idle(REACHED), '')
      : row(f.target, finishCell(f.finishAt, now), detail(f, now))));
  }

  function noteText(now) {
    if (Number.isNaN(entry.percent)) return INVALID;
    return entry.percent == null ? '' : `${moment(entry.at, now)} itibarıyla %${entry.percent}`;
  }

  function render(now = Date.now()) {
    const invalid = Number.isNaN(entry.percent);
    put(results, h('dl', { class: 'charge-rows' }, rows(now)));
    note.textContent = noteText(now);
    note.dataset.kind = invalid ? 'error' : 'anchor';
    input.setAttribute('aria-invalid', String(invalid));
  }

  input.addEventListener('input', () => {
    const at = Date.now();
    entry = { percent: parsePercent(input.value), at };
    render(at);
    memory.save(entry);
    clearTimeout(speaking);
    speaking = setTimeout(() => { status.textContent = spoken(charge, entry, Date.now()); }, SPEAK_AFTER_MS);
  });
  input.addEventListener('focus', () => input.select());
  basis.textContent = `Tek bir aracın AC şarj ölçümlerine göre (%1 yaklaşık ${decimal(minutesPerPercent(charge))} dk); senin aracında farklı olabilir.`;
  if (kept) input.value = String(kept.percent);
  input.disabled = false;
  render();
  return { render };
}
