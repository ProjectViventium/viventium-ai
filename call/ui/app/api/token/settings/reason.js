import { homedir } from 'node:os';

// Why something waits or could not run, for a paired phone: this Mac's own words. A page of this Mac opens only there, so
// 'on your Mac' stands where its address stood; of another address only whose it is goes along (a key can stand in the rest).
// Its home folder is '~', and of a Worker's sign-in it says that it was another account, as everywhere on the phone.
const PAGE = /https?:\/\/(?:localhost|127\.0\.0\.1|\[::1\])(?:[:/?#][^\s'"`),;]*[^\s'"`),;.])?/
  .source;
const HERE = new RegExp(`\\s*\\(${PAGE}\\)|[\\s:]*${PAGE}`, 'g');
const AWAY = /(https?:\/\/)(?:[^\s/@'"`]*@)?([^\s/?#'"`),;]+)[^\s'"`),;]*/g;
export const reason = (why) =>
  why
    .replace(HERE, ' on your Mac')
    .replace(AWAY, '$1$2')
    .replaceAll(homedir(), '~')
    .replace(/\b(claude-code|codex-cli|grok-build)@[\w+-]+(?:\.[\w+-]+)*/g, '$1 (another account)')
    .trim();
