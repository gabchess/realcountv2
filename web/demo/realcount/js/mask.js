// Handle masking, same rule as realcount/export.py mask_handle.
const MASK = "\u2022".repeat(5);
const HANDLE = /@[A-Za-z0-9_]{2,}/g;

export function maskHandle(handle) {
  const text = String(handle ?? "").replace(/^@/, "");
  return "@" + (text.length >= 2 ? text[0] + MASK + text.at(-1) : MASK);
}

/** Every unmasked @handle in text other than the owner's. */
export function unmaskedHandles(text, owner) {
  return (text.match(HANDLE) || []).filter((h) => h !== "@" + owner);
}
