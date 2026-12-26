// Helpers for values that come from untrusted sources: wallet addresses, token
// symbols and entity labels originate on-chain or in third-party datasets.

const MD_SPECIAL = /[\\`*_{}[\]()<>#+\-.!|~&"']/g;

/** Escape text for Markdown table cells and prose: no HTML, links or table breaks. */
export function mdText(value) {
  return String(value ?? "")
    .replace(/[\u0000-\u001f\u007f]/g, " ")
    .replace(MD_SPECIAL, (c) => `&#${c.charCodeAt(0)};`)
    .trim();
}

/** Inline code span for hashes/addresses; anything outside [0-9A-Za-z:] is dropped. */
export function mdCode(value) {
  const cleaned = String(value ?? "").replace(/[^0-9A-Za-z:]/g, "");
  return cleaned ? `\`${cleaned}\`` : "";
}

/** Filename-safe stem: [A-Za-z0-9_-] only, bounded length. */
export function safeFilename(value, fallback = "report") {
  const cleaned = String(value ?? "").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 64);
  return cleaned || fallback;
}

/** Return the URL only if it is an absolute http(s) URL, otherwise null. */
export function safeHttpUrl(value) {
  try {
    const url = new URL(String(value));
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

// Characters that draw as nothing or as a blank, and the two that assetLabel itself uses as punctuation.
const UNSEEN = /[\s\p{Cc}\p{Cf}\u034F\u115F\u1160\u17B4\u17B5\u180B-\u180F\u2800\u3164\uFE00-\uFE0F\uFFA0\u00B7\u2026\u{1D159}\u{E0100}-\u{E01EF}]/gu;
const MAX_SYMBOL = 12;
/** Width in characters: Chinese, Japanese, Korean and emoji glyphs take two. */
export function textUnits(text) {
  return [...String(text)].reduce((n, c) => n + (c.codePointAt(0) >= 0x1100 ? 2 : 1), 0);
}
function safeSymbol(raw) {
  let out = "";
  for (const c of raw.replace(UNSEEN, "?")) {
    if (textUnits(out + c) > MAX_SYMBOL) return `${out}…`;
    out += c;
  }
  return out;
}

const RTL = /[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFC]/;

/**
 * "USDT:0xdac17f…1ec7" -> "USDT·0xdac1…1ec7"; native "ETH" unchanged. The key is SYMBOL:contract and a token
 * may be named "ETH:" or "USDT:0xdac1…", so only the part after the LAST colon is the contract. The name is
 * shortened and its blanks are shown as "?", so it can't push the contract out of sight or imitate one.
 */
export function assetLabel(asset) {
  const key = String(asset ?? "");
  const cut = key.lastIndexOf(":");
  if (cut < 0 || cut === key.length - 1) return safeSymbol(key);
  const contract = key.slice(cut + 1);
  const name = safeSymbol(key.slice(0, cut));
  const symbol = RTL.test(name) ? `\u2068${name}\u2069` : name; // keeps right-to-left names from reordering the rest
  return `${symbol}·${contract.slice(0, 6)}…${contract.slice(-4)}`;
}

const TX_RE = /^0x[0-9a-fA-F]{64}$/;
const ADDR_RE = /^0x[0-9a-fA-F]{40}$/;

// Etherscan link for a tx hash or address; null unless the value is exactly a hash/address,
// so nothing user-controlled can reach the URL beyond 0x + hex.
export function etherscanUrl(value) {
  const v = String(value || "");
  if (TX_RE.test(v)) return `https://etherscan.io/tx/${v.toLowerCase()}`;
  if (ADDR_RE.test(v)) return `https://etherscan.io/address/${v.toLowerCase()}`;
  return null;
}
