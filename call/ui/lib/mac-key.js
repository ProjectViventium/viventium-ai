// A phone can reach different Macs at the same HTTPS address. Older apps have no pin.
/** @param {string} key */
export function macKey(key) {
  const page = globalThis.window;
  if (page?.vivMac) return key + ':' + page.vivMac;
  if (
    page?.location?.protocol === 'https:' ||
    page?.vivMac === '' ||
    page?.webkit?.messageHandlers?.vivCall
  )
    return null;
  return key;
}

/** The Mac put this phone out: its list goes with its history, also where the list was never opened here. */
export function forgetWords() {
  for (const name of ['viv.words.1', 'viv.words.used']) {
    const key = macKey(name);
    try {
      if (key) localStorage.removeItem(key);
    } catch {
      // (nothing kept here)
    }
  }
  window.dispatchEvent(new Event('viv:unpaired'));
}
