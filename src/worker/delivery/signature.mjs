// Every message between GitHub, this Worker and garmrr carries an HMAC of its exact bytes, in hex.
const encoder = new TextEncoder();
const HMAC = {name: "HMAC", hash: "SHA-256"};
const key = (secret, use) => crypto.subtle.importKey("raw", encoder.encode(secret), HMAC, false, [use]);
const bytes = data => typeof data === "string" ? encoder.encode(data) : data;

export async function sign(secret, data) {
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", await key(secret, "sign"), bytes(data)));
  return Array.from(mac, b => b.toString(16).padStart(2, "0")).join("");
}

export async function verify(secret, hex, data) {
  if (!/^[0-9a-f]{64}$/.test(hex)) return false;
  const mac = Uint8Array.from(hex.match(/../g), pair => parseInt(pair, 16));
  return crypto.subtle.verify("HMAC", await key(secret, "verify"), mac, bytes(data));
}
