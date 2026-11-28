"""Pinned Unicode 16 NFC and extended grapheme clusters for source positions."""

from bisect import bisect_right
from functools import lru_cache
from importlib.resources import files
import json


class _Ranges:
    def __init__(self, rows, default=None):
        self.starts = [row[0] for row in rows]
        self.rows = rows
        self.default = default

    def get(self, cp):
        index = bisect_right(self.starts, cp) - 1
        if index < 0 or cp > self.rows[index][1]:
            return self.default
        return self.rows[index][2] if len(self.rows[index]) == 3 else True


@lru_cache(maxsize=1)
def _tables():
    data = json.loads(files('epub_vocab').joinpath('unicode16.json').read_text(encoding='ascii'))
    return (
        _Ranges(data['gcb'], 'Other'), _Ranges(data['incb']),
        _Ranges(data['emoji'], False), _Ranges(data['white'], False),
        _Ranges(data['lexical'], False),
        dict(data['ccc']), dict(data['decompose']),
        {(first, second): cp for first, second, cp in data['compose']},
    )


def is_whitespace(char: str) -> bool:
    return _tables()[3].get(ord(char))


def is_letter_or_number(char: str) -> bool:
    return _tables()[4].get(ord(char))


def grapheme_boundaries(text: str) -> tuple[int, ...]:
    """Return Unicode 16 extended grapheme endpoints in Python code points."""
    gcb, incb, pictographic, *_ = _tables()
    breaks = [0]
    previous = None
    regional_count = indic_state = 0
    pictographic_prefix = joiner_after_pictographic = False
    controls = ('CR', 'LF', 'Control')
    for position, char in enumerate(text):
        cp = ord(char)
        current, indic, emoji = gcb.get(cp), incb.get(cp), pictographic.get(cp)
        if position and not _extends(
            previous, current, controls, indic == 'Consonant' and indic_state == 2,
            emoji and joiner_after_pictographic, regional_count,
        ):
            breaks.append(position)
        joiner_after_pictographic = current == 'ZWJ' and pictographic_prefix
        if current != 'Extend' or emoji:
            pictographic_prefix = emoji
        if indic == 'Consonant':
            indic_state = 1
        elif indic == 'Linker' and indic_state:
            indic_state = 2
        elif indic != 'Extend':
            indic_state = 0
        regional_count = regional_count + 1 if current == 'Regional_Indicator' else 0
        previous = current
    if text:
        breaks.append(len(text))
    return tuple(breaks)


def _extends(previous, current, controls, indic_conjunct, emoji_zwj, regional_count):
    # Rules GB3–GB13 in UAX #29, in precedence order.
    if previous == 'CR' and current == 'LF':
        return True
    if previous in controls or current in controls:
        return False
    if previous == 'L' and current in ('L', 'V', 'LV', 'LVT'):
        return True
    if previous in ('LV', 'V') and current in ('V', 'T'):
        return True
    if previous in ('LVT', 'T') and current == 'T':
        return True
    if current in ('Extend', 'ZWJ', 'SpacingMark') or previous == 'Prepend':
        return True
    if indic_conjunct or (previous == 'ZWJ' and emoji_zwj):
        return True
    return current == 'Regional_Indicator' and regional_count % 2 == 1


_SBASE, _LBASE, _VBASE, _TBASE = 0xAC00, 0x1100, 0x1161, 0x11A7
_LCOUNT, _VCOUNT, _TCOUNT = 19, 21, 28
_NCOUNT = _VCOUNT * _TCOUNT
_SCOUNT = _LCOUNT * _NCOUNT


def _decompose(cp, mapping):
    syllable = cp - _SBASE
    if 0 <= syllable < _SCOUNT:
        yield _LBASE + syllable // _NCOUNT
        yield _VBASE + syllable % _NCOUNT // _TCOUNT
        tail = syllable % _TCOUNT
        if tail:
            yield _TBASE + tail
    elif cp in mapping:
        for part in mapping[cp]:
            yield from _decompose(part, mapping)
    else:
        yield cp


def _compose(left, right, mapping):
    l, v = left - _LBASE, right - _VBASE
    if 0 <= l < _LCOUNT and 0 <= v < _VCOUNT:
        return _SBASE + (l * _VCOUNT + v) * _TCOUNT
    s, t = left - _SBASE, right - _TBASE
    if 0 <= s < _SCOUNT and s % _TCOUNT == 0 and 0 < t < _TCOUNT:
        return left + t
    return mapping.get((left, right))


def normalize_nfc(text: str) -> str:
    """Compose using the pinned data so Python's Unicode version cannot change anchors."""
    if text.isascii():
        return text
    *_, classes, decomposition, composition = _tables()
    decomposed, pending = [], []
    for char in text:
        for cp in _decompose(ord(char), decomposition):
            if classes.get(cp, 0):
                pending.append(cp)
            else:
                decomposed.extend(sorted(pending, key=classes.__getitem__))
                pending.clear()
                decomposed.append(cp)
    decomposed.extend(sorted(pending, key=classes.__getitem__))

    result: list[int] = []
    starter, previous_class = None, 0
    for cp in decomposed:
        combining_class = classes.get(cp, 0)
        if starter is not None and (previous_class == 0 or previous_class < combining_class):
            composite = _compose(result[starter], cp, composition)
            if composite is not None:
                result[starter] = composite
                continue
        if combining_class == 0:
            starter = len(result)
        result.append(cp)
        previous_class = combining_class
    return ''.join(map(chr, result))
