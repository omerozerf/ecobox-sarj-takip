// The typed percent, kept on this device only, so a reload (or a phone dropping the tab) does
// not lose it. The moment it was typed is kept beside it only to know when to forget it.
// No DOM here; the storage is passed in.

const KEY = 'sarjim';

/** Longer than any charge takes; an older entry says nothing about the car any more. */
export const KEEP_MS = 24 * 60 * 60_000;

export class ChargeMemory {
  constructor(storage) {
    this.storage = storage;
  }

  /** Keeps a valid percent typed at `at`; an empty or mistyped field forgets the last one. */
  save(percent, at) {
    if (Number.isInteger(percent)) this.storage.setItem(KEY, JSON.stringify({ percent, at }));
    else this.storage.removeItem(KEY);
  }

  /** The kept percent, or null when there is none or it is too old. */
  load(now) {
    const kept = JSON.parse(this.storage.getItem(KEY));
    return kept && now - kept.at < KEEP_MS ? kept.percent : null;
  }
}

/** The browser's own storage, or one that forgets on reload where the browser blocks it. */
export function deviceStorage() {
  try {
    localStorage.setItem(`${KEY}-deneme`, '');
    localStorage.removeItem(`${KEY}-deneme`);
    return localStorage;
  } catch {
    const values = new Map();
    return {
      getItem: (key) => values.get(key) ?? null,
      setItem: (key, value) => values.set(key, value),
      removeItem: (key) => values.delete(key),
    };
  }
}
