"""Construct learner-visible cards from validated v1 practice records."""

from .annotation_graph import profile_for


def _range(value, limit, label):
    start, end = value.get('start'), value.get('end')
    if (type(start) is not int or type(end) is not int or start < 0
            or end <= start or end > limit):
        raise ValueError(f'Invalid {label} range.')
    return start, end


def _profile_genders(profiles, language):
    inventories = {item['language']: item for item in profiles['languages']}
    profile = profile_for(inventories, language)
    if profile is None:
        raise ValueError('Required gender inventory is missing.')
    return list(profile['genders'])


def visible_card(bundle: dict, source_blocks: dict, surfaces: dict,
                 profiles: dict) -> dict:
    """Return only data needed to display and answer one practice card.

    ``source_blocks`` maps block IDs to objects with canonical ``text``;
    ``surfaces`` maps surface IDs to records containing block/start/end.
    The validated bundle supplies exact context ranges and mask surface IDs.
    Answer metadata is consulted only for its language and gender-required flag.
    """
    direction = bundle['direction']
    if direction not in ('source_to_base', 'base_to_source'):
        raise ValueError('Unknown practice direction.')
    answer = bundle['answer']
    context_refs = bundle['context']
    masked_ids = set(bundle['mask']) if direction == 'base_to_source' else set()
    context_ranges = {}
    rendered = []
    prior_block, prior_end = None, None
    for ref in context_refs:
        block_id = ref['block']
        block = source_blocks.get(block_id)
        if block is None:
            raise ValueError('Practice context refers to a missing source block.')
        text = block['text']
        start, end = _range(ref, len(text), 'context')
        if prior_block == block_id and start < prior_end:
            raise ValueError('Practice context ranges overlap or are out of order.')
        prior_block, prior_end = block_id, end
        context_ranges.setdefault(block_id, []).append((start, end))
        rendered.append((block_id, start, end, text[start:end]))

    masks_by_block = {}
    for surface_id in masked_ids:
        surface = surfaces.get(surface_id)
        if surface is None:
            raise ValueError('Practice mask refers to a missing surface.')
        block_id = surface['block']
        block = source_blocks.get(block_id)
        if block is None:
            raise ValueError('Practice mask refers to a missing source block.')
        start, end = _range(surface, len(block['text']), 'mask')
        if not any(left <= start and end <= right
                   for left, right in context_ranges.get(block_id, ())):
            raise ValueError('Practice mask is not fully covered by its context.')
        masks_by_block.setdefault(block_id, []).append((start, end))

    safe_context = []
    for block_id, start, end, visible_text in rendered:
        ranges = sorted((left, right) for left, right in masks_by_block.get(block_id, ())
                        if start <= left and right <= end)
        # Merge overlapping exact ranges, such as multiple analyses of one fused surface.
        merged = []
        for left, right in ranges:
            if merged and left < merged[-1][1]:
                merged[-1] = (merged[-1][0], max(right, merged[-1][1]))
            else:
                merged.append((left, right))
        for left, right in reversed(merged):
            visible_text = (visible_text[:left-start] + '[…]' + visible_text[right-start:])
        safe_context.append(visible_text)

    card = {
        'prompt': {'text': bundle['prompt']['text'], 'cue': bundle['prompt']['cue']},
        'input_language': answer['language'],
        'context': safe_context,
    }
    if answer['gender_required']:
        card['gender_options'] = _profile_genders(profiles, answer['language'])
    return card
