"""Optional German surface suggestions. The source text remains authoritative."""

from .unicode_text import is_letter_or_number, is_whitespace


def german_candidates(block):
    boundaries = block.grapheme_boundaries
    spans = []
    for start, end in zip(boundaries,boundaries[1:]):
        piece = block.text[start:end]
        kind = 'space' if all(is_whitespace(c) for c in piece) else (
            'lexical' if any(is_letter_or_number(c) for c in piece) else 'punctuation'
        )
        spans.append([start,end,kind,piece])
    for index in range(1, len(spans)-1):
        previous, current, following = spans[index-1:index+2]
        if current[3] in ("'", '’', '-', '‐', '‑') and previous[2] == following[2] == 'lexical':
            current[2] = 'lexical'
    merged = []
    for start,end,kind,_ in spans:
        if merged and merged[-1][2] == kind:
            merged[-1][1] = end
        else:
            merged.append([start,end,kind])
    return [
        {'id':f'w-{block.id}-{index}', 'block':block.id,'start':start,'end':end,'kind':kind,'language':None}
        for index,(start,end,kind) in enumerate(merged,1)
    ]
