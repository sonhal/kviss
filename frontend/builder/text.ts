// Words and numbers as the builder shows them, in Norwegian.

export const when = (iso: string): string =>
  new Date(iso).toLocaleString("nb-NO", { dateStyle: "short", timeStyle: "short" });

// The same as the server's "day" filter: 14. nov. 2026
export const day = (iso: string): string =>
  new Date(iso).toLocaleDateString("nb-NO", { day: "numeric", month: "short", year: "numeric" });

export const clock = (iso: string): string =>
  new Date(iso).toLocaleTimeString("nb-NO", { hour: "2-digit", minute: "2-digit" });

export const count = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`;

// ["a", "b", "c"] -> "a, b og c"
export const listing = (items: string[]): string =>
  items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} og ${items.at(-1) ?? ""}`;

export const megabytes = (bytes: number): string =>
  bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} kB`
    : `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;

export const mmss = (t: number): string => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

export interface Folded {
  text: string;
  from: number[]; // the index in chars each character of text came from
  chars: string[];
}

const LETTERS: Record<string, string> = { æ: "ae", ø: "o", Æ: "ae", Ø: "o" };

// Lower case without accents, and æ ø å as ae o a, so "ost" finds "Øst". Also where each character
// of the result came from, to mark the match in the original name.
export function folded(value: string): Folded {
  let text = "";
  const from: number[] = [];
  const chars = [...value];
  chars.forEach((ch, i) => {
    const plain = LETTERS[ch] ?? ch.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
    for (const c of plain) {
      text += c;
      from.push(i);
    }
  });
  return { text, from, chars };
}
