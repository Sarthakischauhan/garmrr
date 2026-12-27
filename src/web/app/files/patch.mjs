// Turns GitHub's patch text into rows.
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
