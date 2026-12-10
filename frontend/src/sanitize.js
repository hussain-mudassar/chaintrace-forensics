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

/** "USDT:0xdac17f…1ec7" -> "USDT·0xdac1…1ec7"; native "ETH" unchanged. */
export function assetLabel(asset) {
  const [symbol, contract] = String(asset ?? "").split(":");
  if (!contract) return symbol;
  return `${symbol}·${contract.slice(0, 6)}…${contract.slice(-4)}`;
}
