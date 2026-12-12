/** UJP writes everything in capitals. These helpers make it readable without touching the data:
 *  the UI keeps the original spelling in a tooltip. Rules are heuristics, so anything that looks
 *  like an abbreviation stays in capitals. */

/** Legal forms: "D.O.O." -> "d.o.o." */
const LEGAL_FORM =
  /(?<![\p{L}.])(D\.\s?O\.\s?O\.?|D\.\s?N\.\s?O\.?|D\.\s?D\.?|S\.\s?P\.?)(?!\p{L})/giu;

/** Lower case unless they start the name. */
const COMMON = new Set(
  (
    "a ali do in iz k med na nad o ob od po pod pri s so v z za " +
    "agencija banka brigade center cesta delo dejavnosti dom društev društvo družba družina " +
    "gasilska gasilsko glasbena gradbena gradnje hranilnica inštitut invalidov javni javno " +
    "klub knjižnica komunalnih krajevna kulturno lovska mesto mestne mladine naselje občina občine " +
    "osnovna planinsko podjetje podružnica pot prijateljev prispevkov prostovoljno sklad skupnost " +
    "socialno stečaju šola športno trg turistično ulica umetniško upokojencev varstveni vas vrtci " +
    "vrtec zavod enota divizije krških poklicna oseba finančna " +
    "pospeševanje likvidnost službe premoženje brigada kulturne objekti " +
    "mladino zaščitno požarno proračun vodovod kanalizacija " +
    "združenje zveza žrtev župnija"
  ).split(" "),
);

/** Short words that are names, not abbreviations. */
const SHORT_NAMES = new Set(
  "ana art eva rod gaj jan jug kos maj rok vid vrh dol čeh čuk".split(" "),
);
/** Longer abbreviations with a vowel, which would otherwise look like words. */
const ABBREVIATIONS = new Set(["cudv", "zudv"]);

const capital = (w: string) => w[0].toUpperCase() + w.slice(1);

/** "OSNOVNA ŠOLA LESKOVEC PRI KRŠKEM" -> "Osnovna šola Leskovec pri Krškem" */
export function readableName(original: string): string {
  let first = true;
  return original
    .split(LEGAL_FORM)
    .map((part, i) => {
      if (i % 2) return part.toLowerCase();
      return part.replace(/\p{L}+/gu, (word, at: number) => {
        const w = word.toLowerCase();
        const starts = first;
        first = false;
        // "002A", "J. NOVAK", "SLOV. GRADEC": initials and house letters stay capital.
        if (word.length === 1 && (part[at + 1] === "." || /\d/.test(part[at - 1] ?? "")))
          return word;
        if (COMMON.has(w)) return starts ? capital(w) : w;
        if (SHORT_NAMES.has(w)) return capital(w);
        if (word.length <= 3 || ABBREVIATIONS.has(w) || !/[aeiou]/.test(w)) return word;
        return capital(w);
      });
    })
    .join("");
}

/** Addresses also pad house numbers: "LESKOVŠKA CESTA 002A" -> "Leskovška cesta 2A" */
export const readableAddress = (original: string) =>
  readableName(original).replace(/(?<![\d.])0+(?=\d)/g, "");

/** Payment purposes are plain phrases: "PLAČILO DOBAVITELJEM" -> "Plačilo dobaviteljem" */
export const readablePurpose = (original: string) =>
  original ? capital(original.toLowerCase()) : original;
