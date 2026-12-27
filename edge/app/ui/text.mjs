// Small words: class names, counts and ages.
export const cx = (...names) => names.filter(Boolean).join(" ");
export const count = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;

export function ago(at) {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(at)) / 60000));
  if (minutes < 1) return "now";
  if (minutes < 60) return minutes + "m";
  if (minutes < 1440) return Math.floor(minutes / 60) + "h";
  return Math.floor(minutes / 1440) + "d";
}
