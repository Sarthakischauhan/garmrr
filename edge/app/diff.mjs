// Turns GitHub's patch text into rows and colors one line of code at a time.
export function rows(patch) {
  const found = [];
  let before = 0, after = 0;
  for (const text of patch.split("\n")) {
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/.exec(text);
    if (hunk) {
      [before, after] = [Number(hunk[1]), Number(hunk[2])];
      found.push({kind: "hunk", text: hunk[3].trim(), line: after});
    } else if (text[0] === "+") found.push({kind: "added", side: "RIGHT", after, line: after++, text: text.slice(1)});
    else if (text[0] === "-") found.push({kind: "removed", side: "LEFT", before, line: before++, text: text.slice(1)});
    else if (text[0] === " ") found.push({kind: "same", side: "RIGHT", before: before++, after, line: after++, text: text.slice(1)});
  }
  return found;
}

const WORDS = "abstract and as assert async await break case catch class const continue def default defer del do elif else enum except export extends false False finally fn for from func function global go if impl implements import in interface is lambda let match mod mut new nil None nonlocal not null or package pass private protected pub public raise return select self static struct super switch this throw true True try type typeof undefined use var void while with yield";
const HASH = /\.(py|rb|sh|bash|ya?ml|toml|tf|ex|exs|r|pl)$|(^|\/)(Dockerfile|Makefile|\.env[^/]*|\.gitignore)$/i;
const PROSE = /\.(md|mdx|txt|rst|lock|csv)$/i;
const code = comment => new RegExp(`("(?:\\\\.|[^"\\\\])*"|'(?:\\\\.|[^'\\\\])*'|\`[^\`]*\`)|(${comment}.*$|/\\*.*?\\*/)|\\b(${WORDS.replaceAll(" ", "|")})\\b|\\b(\\d[\\d_.]*)\\b`, "g");
const LIKE_C = code("//"), LIKE_SHELL = code("(?:^|\\s)#");

export function colored(text, path) {
  if (PROSE.test(path) || text.length > 1000) return [[null, text]];
  const parts = [];
  let last = 0;
  for (const m of text.matchAll(HASH.test(path) ? LIKE_SHELL : LIKE_C)) {
    if (m.index > last) parts.push([null, text.slice(last, m.index)]);
    parts.push([m[1] ? "string" : m[2] ? "comment" : m[3] ? "word" : "number", m[0]]);
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push([null, text.slice(last)]);
  return parts;
}
