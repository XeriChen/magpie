// Base64 decode beside a key's box, from the old studio app's decodeApiKey:
// the text pasted (or pasted and encoded by a tool) is decoded in place,
// standard or URL-safe, with or without padding and whitespace ignored. Only
// a button decodes it; a pasted key is left as it is. Loaded on first click.
window.decodeKeyInput = function (input, say) {
  const notice = typeof say === "function" ? say : (msg, bad) => status(msg, bad ? "err" : "");
  const raw = String(input.value || "").replace(/\s+/g, "");
  if (!raw) return notice(t("Enter the text to decode first"), true);
  const normalized = raw.replace(/-/g, "+").replace(/_/g, "/");
  // standard or URL-safe, with or without its trailing padding
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(normalized)) return notice(t("That isn't valid Base64"), true);
  let padded = normalized;
  if (normalized.includes("=")) {
    if (normalized.length % 4 !== 0) return notice(t("That isn't valid Base64"), true);
  } else {
    if (normalized.length % 4 === 1) return notice(t("That isn't valid Base64"), true);
    padded += "=".repeat((4 - normalized.length % 4) % 4);
  }
  let decoded;
  try {
    const bin = atob(padded);
    const bytes = Uint8Array.from(bin, (character) => character.charCodeAt(0));
    decoded = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return notice(t("Base64 decoding failed (the content may not be text)"), true);
  }
  if (!decoded) return notice(t("Enter the text to decode first"), true);
  input.value = decoded;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  notice(t("Decoded and filled in"), false);
};
