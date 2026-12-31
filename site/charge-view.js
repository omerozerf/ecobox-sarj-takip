// "Şarjım ne zaman dolar?": one field, one row per target. The percent stays as typed; the
// finish times always count from the present moment, on a reload and while the page stays open.

import { detail, finishTimes, INVALID, minutesPerPercent, parsePercent, REACHED, spoken, TARGETS } from './charge.js';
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

/** Wires the field, filled from `memory` when it kept a percent; returns {render(now)} so the times can follow the clock. */
export function renderCharge(root, charge, memory) {
  const part = (name) => root.querySelector(`[data-charge=${name}]`);
  const [input, results, note, basis, status] = ['input', 'results', 'note', 'basis', 'status'].map(part);
  let percent = memory.load(Date.now());
  let speaking = null;

  function rows(now) {
    if (!Number.isInteger(percent)) return TARGETS.map((t) => row(t, idle('–'), ''));
    return finishTimes(charge, percent, now).map((f) => (f.finishAt == null
      ? row(f.target, idle(REACHED), '')
      : row(f.target, finishCell(f.finishAt, now), detail(f))));
  }

  function noteText(now) {
    if (Number.isNaN(percent)) return INVALID;
    return percent == null ? '' : `${clock(now)} itibarıyla %${percent}`;
  }

  function render(now = Date.now()) {
    const invalid = Number.isNaN(percent);
    put(results, h('dl', { class: 'charge-rows' }, rows(now)));
    note.textContent = noteText(now);
    note.dataset.kind = invalid ? 'error' : 'anchor';
    input.setAttribute('aria-invalid', String(invalid));
  }

  input.addEventListener('input', () => {
    const now = Date.now();
    percent = parsePercent(input.value);
    render(now);
    memory.save(percent, now);
    clearTimeout(speaking);
    speaking = setTimeout(() => { status.textContent = spoken(charge, percent, Date.now()); }, SPEAK_AFTER_MS);
  });
  input.addEventListener('focus', () => input.select());
  basis.textContent = `Tek bir aracın AC şarj ölçümlerine göre (%1 yaklaşık ${decimal(minutesPerPercent(charge))} dk); senin aracında farklı olabilir.`;
  if (percent != null) input.value = String(percent);
  input.disabled = false;
  render();
  return { render };
}
