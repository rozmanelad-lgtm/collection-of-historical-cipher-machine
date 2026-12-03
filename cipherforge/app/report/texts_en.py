"""Description texts in English (SPEC.md, section 20). Historical notes are
short and limited to well-established facts."""

EN_TEXTS = {
    "title": "Paper version of the cipher \"{name}\"",
    "sections": {
        "intro": "Introduction", "how": "How it was obtained", "design": "Design", "key": "What the key consists of",
        "prep": "Preparing the tables", "special": "Special cases", "enc": "Encrypting by hand",
        "dec": "Decrypting by hand", "example": "Example {n}", "strength": "Strength testing",
        "work": "Workload",
    },
    "enum": "abcdefghij",
    "kind": {"L": "letters", "D": "digits", "C": "coordinates"},
    "intro_a": ("The cipher \"{name}\" was assembled by the program from classical hand methods (mode "
                "\"Classic\"). Stages: {count}. Below are the methods and what their combination gives."),
    "intro_b": ("The cipher \"{name}\" was invented by the program from elementary operations (mode "
                "\"Invention\"): {date}, run {run}. Stages: {count}."),
    "history_title": "Methods used:",
    "combo": {
        "mix": ("Substitution hides the letters themselves and transposition scatters them across the text: "
                "attacking the layers one by one is hard because no layer is visible directly."),
        "gamma": "A gamma stream from chain addition makes every symbol depend on its position in the text.",
        "indicator": "The indicator makes the gamma different for every message even with the same main key.",
        "fraction": "Fractionation mixes the coordinates of neighbouring letters, so letter frequencies blur.",
        "split": "Letters become digits, and a transposition then scatters the digits of one letter across the text.",
        "single": "A single-method cipher: its strength is entirely that of the method.",
    },
    "stage": "Stage {n} — {name}.",
    "key_intro": "The key consists of these parts (about {chars} characters in total, about {bits} bits):",
    "key_item": "({letter}) stage {n}: {text}",
    "prep_intro": "Before encrypting, prepare once from the key:",
    "enc_intro": "Do the stages in order; the output of each stage is the input of the next.",
    "dec_intro": "Do the stages in reverse order, each with its inverse step.",
    "special": {
        "spaces": "Spaces and punctuation are removed before encryption.",
        "space_symbol": "A space is a separate symbol \"+\"; punctuation is removed.",
        "digits_remove": "Digits are removed; write numbers out in words if you need them.",
        "digits_keep": "Digits are ordinary symbols of the alphabet.",
        "yo": "In Russian the letter Ё is written as Е.",
        "yo_keep": "In Russian the letter Ё is a separate letter.",
        "hard": "In Russian the hard sign Ъ is written as Ь.",
        "finals": ("In Hebrew the final letter forms (ך ם ן ף ץ) are written as the ordinary ones "
                   "(כ מ נ פ צ); vowel points are removed."),
        "case": "Case does not matter: all letters are written as capitals.",
        "filler": "No filler is needed at the end: incomplete table rows simply stay incomplete.",
        "extra": ("The fractionation table has more cells than letters; the extra cells are marked with "
                  "digits or Greek letters and may appear in the ciphertext — write them as they are."),
        "digits_groups": "A digit ciphertext is written in groups of 5 digits for convenience.",
    },
    "labels": {
        "key": "Key", "tables": "Prepared tables", "plain": "Plaintext",
        "clean": "After cleaning", "after": "After stage {n}", "cipher": "Ciphertext",
        "check": "Check: decryption gives back the original text.", "language": "Language",
        "plain_row": "Plain", "cipher_row": "Mixed", "letters": "Letters", "shifts": "Shifts",
        "numbers": "Numbers", "seed": "Seed", "stream": "Gamma", "codes": "Codes",
        "route": "Route", "rails": "Rails", "main": "Main key", "group": "Indicator",
        "mixed_seed": "Seed (key + indicator)", "position": "Indicator position",
        "layer": "Layer", "blank": "blank", "triangle": "Triangular areas (#) for this example",
        "first": "first {n} symbols",
    },
    "lang_names": {"ru": "Russian", "en": "English", "he": "Hebrew"},
    "lang_short": {"ru": "Rus.", "en": "Eng.", "he": "Heb."},
    "routes": ("spiral", "column snake", "diagonals", "row snake"),
    "route_detail": (
        "clockwise from the top left corner towards the centre",
        "first column top to bottom, second bottom to top, and so on",
        "along the diagonals starting at the top left corner; each diagonal from top to bottom-left",
        "first row left to right, second right to left, and so on",
    ),
    "variants": ("Vigenère", "Beaufort", "variant Beaufort"),
    "strength": {
        "intro": ("The cipher was tested by automatic attacks. The attacker knows the design — all stages "
                  "and their parameters — but not the key. The attacker gets a head start: the key sizes are "
                  "known, several messages share one key, and a 20-letter piece of the plaintext is known."),
        "table": "Mean attack accuracy (share of correctly recovered letters; random guessing is about {base}):",
        "break": "Shortest text on which the attacks break the cipher:",
        "break_value": "{lang}: from {length} letters",
        "unbroken": "{lang}: not broken up to {length} letters",
        "untested": "{lang}: not tested",
        "key": "Key size: about {bits} bits; {chars} characters to remember.",
        "bench": "Comparison with benchmarks (well-known classical ciphers), strength from 0 to 1:",
        "bench_line": "{name}: {strength}",
        "this": "This cipher: {strength}",
        "phrase": "This is the result of the program's automatic attacks, not a proof of strength.",
    },
    "work": {
        "intro": ("Approximate time by hand at {sec} s per elementary action (find a letter in a table, add "
                  "two symbols, write a symbol), including fixing mistakes:"),
        "line": "{length} letters — about {minutes} min",
        "error": "One mistake during encryption spoils about {percent}% of the text.",
    },
    "attacks": {"T1": "simple substitution", "T2": "universal annealing", "T3": "layer by layer",
                "T4": "known plaintext", "T5": "several messages", "T6": "periodic", "T7": "exhaustive search"},
    "footer": "Description created by {program} {version}, run {run}, {date}.",
    "ops": {
        "A1": {
            "history": ("Simple substitution is one of the oldest ways to encrypt. Its weakness has long been "
                        "known: on a long text the letter frequencies give it away."),
            "purpose": ("each symbol is replaced by a symbol of a mixed alphabet: the mixed alphabet is written "
                        "under the ordinary one, and a symbol of the top row is replaced by the one below it."),
            "key": "a keyword of {kw} letters.",
            "prep": ("Stage {n}: write the letters of the keyword without repeats, then the remaining symbols "
                     "in order — this is the mixed alphabet; write it under the ordinary alphabet."),
            "enc": "Stage {n}: find each symbol in the top row and write the symbol below it.",
            "dec": "Stage {n}: find each symbol in the bottom row and write the symbol above it.",
        },
        "A2": {
            "history": ("The cipher was described by Giovan Battista Bellaso in 1553 and later became associated "
                        "with Blaise de Vigenère. Friedrich Kasiski published a way to break it in 1863. The "
                        "Beaufort variant is named after Francis Beaufort."),
            "purpose": ("polyalphabetic substitution ({variant}): each symbol is shifted along the alphabet by "
                        "the number given by a letter of the keyword; the keyword repeats cyclically."),
            "key": "a keyword of {period} letters (a letter's number, starting from 0, is the shift).",
            "prep": ("Stage {n}: under the keyword write the numbers of its letters (the first letter of the "
                     "alphabet is 0). These are the shifts; they repeat every {period} symbols."),
            "enc_0": "Stage {n}: add the shift to the number of each symbol, modulo {m}.",
            "enc_1": "Stage {n}: subtract the number of the symbol from the shift, modulo {m}.",
            "enc_2": "Stage {n}: subtract the shift from the number of the symbol, modulo {m}.",
            "dec_0": "Stage {n}: subtract the shift from the number of each symbol, modulo {m}.",
            "dec_1": "Stage {n}: subtract the number of the symbol from the shift, modulo {m} (Beaufort is its own inverse).",
            "dec_2": "Stage {n}: add the shift to the number of the symbol, modulo {m}.",
        },
        "A3": {
            "history": ("Blaise de Vigenère described the autokey in 1586: after a short primer the plaintext "
                        "itself serves as the key."),
            "purpose": ("each symbol's shift comes from the key: first a primer of {kw} letters, then the "
                        "plaintext itself, lagging {kw} symbols behind."),
            "key": "the primer — a word of {kw} letters.",
            "prep": "Stage {n}: write down the numbers of the primer letters (the first letter is 0).",
            "enc": ("Stage {n}: add a shift to each symbol's number, modulo {m}: for the first {kw} symbols use "
                    "the primer letters, then the plaintext symbol {kw} positions earlier."),
            "dec": ("Stage {n}: subtract the shift, modulo {m}: the first {kw} symbols with the primer, then "
                    "with the already decrypted symbols {kw} positions earlier."),
        },
        "A4": {
            "history": ("Homophonic substitutions, giving a frequent letter several codes, were used in European "
                        "diplomatic correspondence from the 15th century to even out frequencies."),
            "purpose": ("each symbol is replaced by a two-digit code 00–99; frequent symbols have several codes, "
                        "so the code frequencies even out."),
            "key": "a keyword of {kw} letters (it sets the order of symbols in the code table).",
            "prep": ("Stage {n}: write the mixed alphabet (keyword letters without repeats, then the rest). "
                     "Hand out the codes 00, 01, 02, … in its order: each symbol gets as many consecutive codes "
                     "as the table shows (100 in total)."),
            "enc": ("Stage {n}: replace each symbol by one of its codes, taking them in turn: the first "
                    "occurrence gets the first code, the second the second, and so on cyclically."),
            "dec": "Stage {n}: split the digits into pairs and replace each code by its symbol.",
        },
        "A5": {
            "history": ("The square was described by the ancient Greek historian Polybius (2nd century BC) "
                        "for signalling letters."),
            "purpose": ("each symbol is replaced by two digits — its row and column in a {rows}×{cols} table "
                        "filled with a mixed alphabet."),
            "key": "a keyword of {kw} letters.",
            "prep": ("Stage {n}: write the mixed alphabet (keyword letters without repeats, then the remaining "
                     "symbols) row by row into a {rows}×{cols} table. Rows and columns are numbered from 1."),
            "enc": "Stage {n}: replace each symbol by the digit pair \"row, column\".",
            "dec": "Stage {n}: split the digits into pairs and find the symbol at that row and column.",
        },
        "A6": {
            "history": ("The straddling checkerboard was used by Soviet intelligence in the mid-20th century, "
                        "for example in the VIC cipher: frequent letters get one digit, the others two."),
            "purpose": ("frequent symbols become one digit and the others two; without the table the digits "
                        "are hard to split into groups."),
            "key": "a keyword of {kw} letters and {blanks} different digits for the blank cells.",
            "prep": ("Stage {n}: draw a table with 10 columns (0–9). In the top row, skipping the blank columns, "
                     "write the {top} most frequent symbols in mixed-alphabet order. Write the remaining symbols "
                     "in the same order into rows labelled with the blank digits, 10 per row."),
            "enc": ("Stage {n}: a top-row symbol becomes its column digit; a symbol of another row becomes its "
                    "row digit followed by its column digit."),
            "dec": ("Stage {n}: read the digits in turn: a blank-cell digit together with the next digit gives "
                    "a lower-row symbol; any other digit is a top-row symbol."),
        },
        "A7": {
            "history": "Bifid and trifid were invented by the Frenchman Félix Delastelle around 1900.",
            "purpose": ("fractionation: each symbol becomes {nd} coordinates in a table, the coordinates of "
                        "neighbouring symbols are mixed in blocks of {period}, and symbols are formed again."),
            "key": "a keyword of {kw} letters; period {period}.",
            "prep": ("Stage {n}: write the mixed alphabet row by row into a {grid}; extra cells are additional "
                     "symbols. Coordinates are numbered from 0."),
            "enc": ("Stage {n}: split the text into blocks of {period} symbols (the last may be shorter). Under "
                    "the block's symbols write their coordinates in columns: first coordinates in the first row, "
                    "second ones in the second{third}. Read these rows one after another from left to right, "
                    "cut into {groups} and replace each by a symbol from the table."),
            "dec": ("Stage {n}: for each block write the coordinates of its symbols in one line, cut it into "
                    "{nd} equal parts — these are the coordinate rows; the columns give the plaintext symbols."),
            "pairs": "pairs", "triples": "triples", "third": ", third ones in the third",
            "square": "{side}×{side} square", "cube": "{side}×{side}×{side} cube (layers of {side} rows)",
        },
        "A8": {
            "history": ("The Nihilist cipher (Russia, 1880s) added the digits of the text and the key. Chain "
                        "addition, stretching a short seed into a long gamma, was used in the VIC cipher."),
            "purpose": ("a gamma digit is added to each digit without carrying (modulo 10); the gamma comes "
                        "from a short seed by chain addition."),
            "key": "a seed of {seed} digits.",
            "prep": ("Stage {n}: write the seed. Each next digit is the sum of the digits {lag_a} and {lag_b} "
                     "positions earlier, modulo 10. The gamma is the digits after the seed."),
            "enc": "Stage {n}: write the gamma under the digits and add each pair without carrying (7 + 5 = 2).",
            "dec": "Stage {n}: subtract the gamma digit from each digit without borrowing (2 − 5 = 7).",
        },
        "A9": {
            "history": ("Columnar transposition is a classic hand method; double transposition was used by "
                        "armies in both World Wars."),
            "purpose": ("the text is written into a table row by row and read column by column in the order "
                        "set by the keyword."),
            "key": "a keyword of {width} letters.",
            "prep": "Stage {n}: number the keyword letters alphabetically (equal letters from left to right).",
            "enc": ("Stage {n}: write the text row by row into a table of {width} columns (the last row may be "
                    "incomplete). Write out the columns from top to bottom in the order of their numbers."),
            "dec": ("Stage {n}: for a text of length L the table has L div {width} full rows, and the first "
                    "L mod {width} columns are one symbol longer. Fill the columns in number order and read "
                    "the rows."),
        },
        "A10": {
            "history": "Disrupted transposition with triangular areas was used in the VIC cipher (1950s).",
            "purpose": ("like columnar transposition, but the triangular areas of the table are filled last, "
                        "which mixes the text more."),
            "key": "a keyword of {width} letters.",
            "prep": ("Stage {n}: number the keyword letters as for columnar transposition. The first area starts "
                     "in the top row at the column numbered 1 and runs to the right edge; in each next row it "
                     "starts one column further right until it ends. The next area starts on the following row "
                     "at the column numbered 2, and so on."),
            "enc": ("Stage {n}: write the text row by row first into the cells outside the areas, then row by "
                    "row into the area cells. Write out the columns top to bottom in number order."),
            "dec": ("Stage {n}: mark the areas and the column lengths, fill the columns in number order, read "
                    "first the cells outside the areas row by row, then the area cells."),
        },
        "A11": {
            "history": "Route transpositions were used by the Union Army in the American Civil War.",
            "purpose": "the text is written row by row into a table of {width} columns and read along a route.",
            "key": "the route — one of four (see the table preparation).",
            "prep": "Stage {n}: a table of {width} columns; the routes: {routes}.",
            "enc": "Stage {n}: write the text row by row and read it along the route given by the key.",
            "dec": "Stage {n}: write the ciphertext into a table of the same shape along the route and read the rows.",
        },
        "A12": {
            "history": "The rail fence is an old and simple transposition.",
            "purpose": "symbols are written in a zigzag over {rails} rails and read rail by rail.",
            "key": "the zigzag offset — a number from 0 to {last} (the phase where the zigzag starts).",
            "prep": ("Stage {n}: draw {rails} rails. Phases 0…{last}: from the top rail downwards, then up; "
                     "the first symbol goes to the rail of the phase equal to the offset."),
            "enc": "Stage {n}: write the symbols in a zigzag and write out the rails from top to bottom.",
            "dec": ("Stage {n}: mark a zigzag of the same length, count the symbols on each rail, fill the rails "
                    "with the ciphertext from top to bottom and read along the zigzag."),
        },
        "A13": {
            "history": "The transposition was described by Émile Victor Théodore Myszkowski in 1902.",
            "purpose": ("columnar transposition where equal keyword letters share a number; such columns are "
                        "read together, row by row from left to right."),
            "key": "a keyword of {width} letters (repeated letters are allowed and useful).",
            "prep": "Stage {n}: number the keyword letters alphabetically; equal letters share a number.",
            "enc": ("Stage {n}: write the text row by row. In number order: write out a column with a unique "
                    "number top to bottom; read columns sharing a number together, row by row."),
            "dec": ("Stage {n}: count the column lengths, fill them with the ciphertext in the same order "
                    "(shared numbers row by row) and read the table row by row."),
        },
        "A14": {
            "history": ("An indicator is a random group, new for every message; in the VIC cipher a five-digit "
                        "group was mixed with the key."),
            "purpose": ("every message gets its own random indicator group of {group} symbols; it is mixed with "
                        "the main key, chain addition turns the mixture into a gamma, and the group itself is "
                        "inserted into the ciphertext."),
            "key": ("a main key of {main} symbols ({kind}); the indicator — {group} new random symbols for every "
                    "message, not memorised."),
            "prep": ("Stage {n}: for every message choose a random group. Add the main key and the group symbol by "
                     "symbol modulo {m} (repeat the shorter one) — this is the seed. Stretch it by chain addition: "
                     "a new symbol is the sum of the symbols {lag_a} and {lag_b} positions earlier. The group's "
                     "position is the sum of the main key symbols modulo (text length + 1)."),
            "enc": "Stage {n}: add the gamma to the text modulo {m} and insert the group at its position.",
            "dec": ("Stage {n}: find the group at its position (from the main key sum and the length without the "
                    "group), take it out, build the gamma in the same way and subtract it."),
        },
    },
}

# ------------------------------------------------------------------ mode B atoms
EN_TEXTS["sources"] = ("the repeated keyword", "a primer, then the plaintext itself (autokey)",
                       "a primer, then the ciphertext itself (ciphertext autokey)", "chain addition from a seed",
                       "the counter a·i + b")
EN_TEXTS["writes"] = ("row by row", "in a row snake",
                      "row by row, but the triangular areas last, as in disrupted transposition")
EN_TEXTS["reads"] = ("column by column in keyword number order", "in a column snake",
                     "along the diagonals from the top left corner", "in a spiral from the top left corner to the centre")
EN_TEXTS["merge_pairs"] = "consecutive coordinate pairs"
EN_TEXTS["merge_period"] = ("in blocks of {period}: the first half of the block's coordinates are rows and the second "
                            "half columns, as in bifid")
EN_TEXTS["ops"].update({
    "B1": {"purpose": "each symbol is replaced by a symbol of a mixed table of the same alphabet ({kind}).",
           "key": "a keyword of {kw} symbols ({kind}).",
           "prep": ("Stage {n}: write the keyword symbols without repeats, then the remaining symbols in order — this is "
                    "the mixed table; write it under the ordinary one."),
           "enc": "Stage {n}: find each symbol in the top row and write the symbol below it.",
           "dec": "Stage {n}: find each symbol in the bottom row and write the symbol above it."},
    "B2": {"purpose": "a key-stream symbol is combined with each symbol modulo {m}; the stream is {source}.",
           "key_s0": "a keyword of {length} symbols ({kind}).",
           "key_s1": "a primer of {length} symbols ({kind}).",
           "key_s2": "a primer of {length} symbols ({kind}).",
           "key_s3": "a seed of {length} symbols ({kind}).",
           "key_s4": "two numbers a and b: the stream is k = a·i + b modulo {m}, i is the symbol number from 0.",
           "prep_s0": "Stage {n}: write down the numbers of the keyword symbols; they repeat cyclically.",
           "prep_s1": ("Stage {n}: write down the primer numbers; after it the stream is the plaintext lagging by the "
                       "primer length (when decrypting — the symbols already decrypted)."),
           "prep_s2": "Stage {n}: write down the primer numbers; after it the stream is the ciphertext lagging by the primer length.",
           "prep_s3": ("Stage {n}: stretch the seed by chain addition: a new symbol is the sum of the symbols {lag_a} and "
                       "{lag_b} places before it, modulo {m}; the stream is the symbols after the seed."),
           "prep_s4": "Stage {n}: for the symbol number i (from 0) the stream symbol is a·i + b modulo {m}.",
           "enc_0": "Stage {n}: add the stream symbol to each symbol's number, modulo {m}.",
           "enc_1": "Stage {n}: subtract the symbol's number from the stream symbol, modulo {m}.",
           "enc_2": "Stage {n}: subtract the stream symbol from the symbol's number, modulo {m}.",
           "dec_0": "Stage {n}: subtract the stream symbol from each symbol's number, modulo {m}.",
           "dec_1": "Stage {n}: subtract the symbol's number from the stream symbol, modulo {m} (its own inverse).",
           "dec_2": "Stage {n}: add the stream symbol to the symbol's number, modulo {m}."},
    "B3": {"purpose": ("each symbol is replaced by two coordinates (row, column, from 0) in a {side}×{side} square filled "
                       "with a mixed alphabet."),
           "key": "a keyword of {kw} letters.",
           "prep": "Stage {n}: write the mixed alphabet row by row into a {side}×{side} square; extra cells stay empty.",
           "enc": "Stage {n}: replace each symbol by the coordinate pair \"row, column\".",
           "dec": "Stage {n}: split the coordinates into pairs and find the symbol in that cell."},
    "B4": {"purpose": "the coordinates are combined into symbols with a second {side}×{side} square: {merge}.",
           "key": "a keyword of {kw} letters{period_key}.",
           "prep": ("Stage {n}: write a mixed alphabet of {cells} symbols row by row into a {side}×{side} square "
                    "(extra symbols are marked with digits and Greek letters)."),
           "enc_p0": "Stage {n}: each coordinate pair (row, column) is one symbol of the second square.",
           "enc_p1": ("Stage {n}: split the coordinates into blocks of {double} (the last is shorter); in a block of 2q "
                      "coordinates symbol j is the cell (coordinate j, coordinate q + j)."),
           "dec_p0": "Stage {n}: replace each symbol by its coordinates in the second square.",
           "dec_p1": ("Stage {n}: for a block of q symbols write the rows of their cells, then the columns — this gives "
                      "2q consecutive coordinates.")},
    "B5": dict(EN_TEXTS["ops"]["A6"]),
    "B6": {"purpose": "the text is written into a table of {width} columns {write} and read {read}.",
           "key_k": "a keyword of {width} letters (column numbers).",
           "key_u": "no key: the stage mixes the text by a fixed rule.",
           "prep_k": "Stage {n}: number the keyword letters alphabetically (equal letters from left to right).",
           "prep_u": "Stage {n}: nothing to prepare; the last table row may be incomplete.",
           "enc": "Stage {n}: write the text {write} and read it out {read}.",
           "dec": "Stage {n}: mark a table of the same shape, write the ciphertext in reading order and read in writing order."},
    "B7": {"purpose": "the text is split into blocks of {block} symbols; inside each block the symbols are permuted by the key.",
           "key": "a keyword of {block} letters.",
           "prep": "Stage {n}: number the keyword letters alphabetically (equal letters from left to right).",
           "enc": ("Stage {n}: in each block write first the symbol under number 1, then under number 2, and so on; in "
                   "the last incomplete block skip the missing places."),
           "dec": "Stage {n}: in each block put the k-th symbol back under number k."},
    "B8": {"purpose": "the text is split into segments of {length} symbols, and each segment is written backwards.",
           "key": "no key: the segment length {length} is part of the cipher design.",
           "prep": "Stage {n}: nothing to prepare.",
           "enc": "Stage {n}: reverse each segment of {length} symbols (the last one — whatever is left).",
           "dec": "Stage {n}: the same — reversal is its own inverse."},
    "B9": {"purpose": ("the text is split into {width} streams (every {width}-th symbol), and the streams are written one "
                       "after another in keyword number order."),
           "key": "a keyword of {width} letters.",
           "prep": "Stage {n}: number the keyword letters alphabetically (equal letters from left to right).",
           "enc": ("Stage {n}: write the text row by row into a table of {width} columns (a column is a stream) and write "
                   "out the columns in number order."),
           "dec": ("Stage {n}: for a length L the first L mod {width} streams are one symbol longer; fill them in number "
                   "order and read the table row by row.")},
    "B10": {"purpose": ("neighbouring symbol pairs (1st and 2nd, 3rd and 4th, …) are swapped where the key bit is 1; the "
                        "bits repeat cyclically."),
            "key": "{bits} digits (an odd digit is bit 1, an even digit bit 0).",
            "prep": "Stage {n}: under the key digits write the bits: odd digit — 1, even digit — 0.",
            "enc": "Stage {n}: for pair number j (from 0) take bit j cyclically; if it is 1, swap the pair.",
            "dec": "Stage {n}: the same — swapping is its own inverse."},
    "B11": {"purpose": "after every m symbols a null — an extra symbol — is inserted; m is part of the key.",
            "key": "a number m from 3 to 9.",
            "prep": ("Stage {n}: nothing to prepare. In the example the program takes the null as \"previous symbol plus "
                     "the null's number\", but any symbol will do by hand."),
            "enc": "Stage {n}: after every m symbols write one extra symbol.",
            "dec": "Stage {n}: strike out every (m + 1)-th symbol."},
    "B12": {"purpose": "a chain-addition stream stretched from a short seed is added to each symbol modulo {m}.",
            "key": "a seed of {seed} symbols ({kind}).",
            "prep": ("Stage {n}: write the seed; each next symbol is the sum of the symbols {lag_a} and {lag_b} places "
                     "before it, modulo {m}; the stream is the symbols after the seed."),
            "enc": "Stage {n}: add the stream symbol to each symbol's number, modulo {m}.",
            "dec": "Stage {n}: subtract the stream symbol from each symbol's number, modulo {m}."},
})
EN_TEXTS["ops"]["B5"].pop("history", None)
