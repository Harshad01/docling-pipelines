const SAFE_PROTOCOLS = new Set(['http:', 'https:']);

/**
 * Returns the normalized URL string only for `http:` and `https:` URLs.
 * Any unsafe scheme (`javascript:`, `data:`, `vbscript:`, `file:`, etc.) or
 * malformed string returns `null` so callers render it as inert text.
 */
export function safeHttpUrl(raw: string | null | undefined): string | null {
  if (!raw) {
    return null;
  }
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  try {
    const parsed = new URL(trimmed);
    return SAFE_PROTOCOLS.has(parsed.protocol) ? parsed.href : null;
  } catch {
    return null;
  }
}
