"""Fixed-interval review policy; no external inference service."""
import difflib
import html
import re
import unicodedata

INTERVALS = (3*3600, 10*3600, 86400, 3*86400, 5*86400, 10*86400)
LABELS = ('3 hours', '10 hours', '1 day', '3 days', '5 days', '10 days')

def normalize(text):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFC', text).casefold()))

def matches(answer, expected):
    # Explicit alternatives can be saved with a slash; do not fuzzy-match away
    # negation, wrong articles, inflections or word order.
    value = normalize(answer)
    return bool(value) and any(value == normalize(s) for s in expected.split(' / '))

def _tokens(text):
    out = []
    for raw in text.split():
        m = re.search(r'\w+(?:[\'’-]\w+)*', raw)
        if m:
            out.append((raw[:m.start()], m.group(), raw[m.end():]))
    return out

def mark_answer(answer, expected):
    """Return HTML showing `answer` with corrections against the closest alternative in `expected`.

    Wrong words are struck through and followed by the correct word in bold parentheses;
    a word that only lacks an ending gets the missing part in bold underline; missing
    words appear as bold parentheses; extra words are struck through.
    """
    given = _tokens(answer)
    best = None
    for alt in expected.split(' / '):
        want = _tokens(alt)
        ratio = difflib.SequenceMatcher(None, [normalize(t[1]) for t in given],
                                        [normalize(t[1]) for t in want]).ratio()
        if best is None or ratio > best[0]:
            best = (ratio, want)
    want = best[1]
    esc = html.escape
    def keep(t): return esc(t[0] + t[1] + t[2])
    def strike(t): return esc(t[0]) + '<s>' + esc(t[1]) + '</s>' + esc(t[2])
    out = []
    ops = difflib.SequenceMatcher(None, [normalize(t[1]) for t in given],
                                  [normalize(t[1]) for t in want], autojunk=False).get_opcodes()
    for tag, i1, i2, j1, j2 in ops:
        if tag == 'equal':
            out += [keep(t) for t in given[i1:i2]]
        elif tag == 'delete':
            out += [strike(t) for t in given[i1:i2]]
        elif tag == 'insert':
            out.append('<b>(' + esc(' '.join(t[1] for t in want[j1:j2])) + ')</b>')
        elif i2 - i1 == j2 - j1:
            for g, w in zip(given[i1:i2], want[j1:j2]):
                if w[1].casefold().startswith(g[1].casefold()) and len(w[1]) > len(g[1]):
                    out.append(esc(g[0] + g[1]) + '<b><u>(' + esc(w[1][len(g[1]):]) + ')</u></b>' + esc(g[2]))
                elif g[1].casefold() == w[1].casefold():
                    out.append(keep(g))
                else:
                    out.append(strike(g) + ' <b>(' + esc(w[1]) + ')</b>')
        else:
            out += [strike(t) for t in given[i1:i2]]
            out.append('<b>(' + esc(' '.join(t[1] for t in want[j1:j2])) + ')</b>')
    return ' '.join(out)

def next_stage(previous, correct):
    return min(previous + 1, len(INTERVALS)-1) if correct else max(0, previous-2)
