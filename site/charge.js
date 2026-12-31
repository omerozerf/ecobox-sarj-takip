// When the visitor's own charge gets there. No DOM here: reading the typed percent and turning
// it into finish times with the builder's `charge` table (the bot's `tahmin`, tabulated).

import { clock, dayWord, minutes } from './format.js';

export const REACHED = 'zaten ulaştı';
export const INVALID = '0 ile 100 arasında tam sayı yaz.';
export const TARGETS = [80, 100];

/** "40", " %40 " -> 40; '' -> null; anything else that is not a whole 0..100 -> NaN. */
export function parsePercent(text) {
  const typed = text.replace(/[%\s]/g, '');
  if (!typed) return null;
  const value = /^\d{1,3}$/.test(typed) ? Number(typed) : NaN;
  return value <= 100 ? value : NaN;
}

/**
 * One entry per target for a car at `percent` at the moment `at`: {target, minutes, finishAt},
 * both null when the car is already there.
 */
export function finishTimes(charge, percent, at, targets = TARGETS) {
  const from = charge.minutes_from_empty;
  return targets.map((target) => {
    if (percent >= target) return { target, minutes: null, finishAt: null };
    const minutes = from[target] - from[percent];
    return { target, minutes, finishAt: at + minutes * 60_000 };
  });
}

/** What stands next to a finish time: how long it takes, until that time has passed. */
export const detail = (finish, now) => (finish.finishAt <= now ? 'dolmuş olmalı' : `${minutes(finish.minutes)} sürer`);

/** "16:26", "yarın 02:09": a moment as seen from `now`. */
export const moment = (ms, now) => [dayWord(ms, now), clock(ms)].filter(Boolean).join(' ');

/** The answer as one line for a screen reader; '' for an empty field. */
export function spoken(charge, { percent, at }, now) {
  if (percent == null) return '';
  if (Number.isNaN(percent)) return INVALID;
  return finishTimes(charge, percent, at)
    .map((f) => `%${f.target}: ${f.finishAt == null ? REACHED : moment(f.finishAt, now)}.`).join(' ');
}

/** Minutes one percent takes below the slower top of the charge, for the basis line. */
export const minutesPerPercent = (charge) => charge.minutes_from_empty[TARGETS[0]] / TARGETS[0];
