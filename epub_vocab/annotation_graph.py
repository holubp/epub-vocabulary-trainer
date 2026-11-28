"""Validate profile, dictionary, context and shared lexical relationships."""

from hashlib import sha256

from .prepared_source import json_bytes
from .source import language_tag
from .unicode_text import normalize_nfc

DE_GENDERS = {'masculine', 'feminine', 'neuter'}
DE_VERB_FORMS = {'infinitive', 'present_1sg', 'past_1sg', 'past_participle', 'perfect_auxiliary'}
CS_GENDERS = {'masculine_animate', 'masculine_inanimate', 'feminine', 'neuter'}
ARTICLES = {'masculine':'der', 'feminine':'die', 'neuter':'das'}
PLACEHOLDERS = {'?', '??', '???', 'tbd', 'todo', 'unknown', 'untranslated', 'unannotated'}


def _normalized(text):
    return ' '.join(normalize_nfc(text).split())


def _informative(text):
    return text is not None and (normalized := _normalized(text)) and normalized.casefold() not in PLACEHOLDERS


def _verify_tag(tag, problems, loc):
    try:
        normalized = language_tag(tag)
    except ValueError as error:
        problems.add('language_tag', loc, str(error))
        return None
    if normalized != tag:
        problems.add('language_tag', loc, 'Use the canonical spelling of this language tag.')
    return normalized


def profile_for(profiles, language):
    """Pick the most specific applicable language inventory."""
    tag = language
    while tag:
        if tag in profiles:
            return profiles[tag]
        tag = tag.rpartition('-')[0]
    return None


def _profiles(source, data, problems):
    profiles = {}
    for index, inventory in enumerate(data.get('languages', ())):
        location = f'profiles.json/languages/{index}'
        tag = _verify_tag(inventory['language'], problems, location + '/language')
        if tag is None:
            continue
        if tag in profiles:
            problems.add('profile_duplicate', location, 'Language inventory is defined more than once.')
            continue
        profiles[tag] = inventory
        language = tag.split('-', 1)[0]
        if language == 'de' and (
            inventory['noun_article'] != 'required' or set(inventory['genders']) != DE_GENDERS
            or not inventory['infinitive'] or not DE_VERB_FORMS <= set(inventory['verb_forms'])
        ):
            problems.add('profile_german', location, 'German requires the defined article, gender and principal forms.')
        if language == 'cs' and (
            inventory['noun_article'] != 'none' or set(inventory['genders']) != CS_GENDERS
            or not inventory['infinitive'] or 'infinitive' not in inventory['verb_forms']
        ):
            problems.add('profile_czech', location, 'Czech requires gender, infinitive, and a no-article noun convention.')
    for tag in (source.source_language, source.base_language):
        if profile_for(profiles, tag) is None:
            problems.add('profile_required', 'profiles.json', f'Missing language inventory for {tag}.')
    return profiles


def _grammar_rules(grammar, pos, profiles, problems, loc):
    language = grammar['language']
    profile = profile_for(profiles, language)
    if profile is None:
        problems.add('profile_required', loc, f'Missing language inventory for {language}.')
        return
    if grammar['irregular'] == 'unknown':
        problems.add('grammar_unknown', loc, 'Grammar regularity is unresolved.')
    if grammar['irregular'] == 'irregular' and not _informative(grammar['note']):
        problems.add('grammar_irregular_note', loc, 'Give a concise explanation of the irregularity.')
    if set(grammar['forms']) & set(grammar['unavailable']):
        problems.add('grammar_unavailable', loc, 'A form is both supplied and unavailable.')
    for reason in grammar['unavailable'].values():
        if not _informative(reason):
            problems.add('grammar_unavailable', loc, 'An unavailable form needs a meaningful reason.')
            break
    if pos in ('AUX','VERB'):
        missing = set(profile['verb_forms']) - grammar['forms'].keys() - grammar['unavailable'].keys()
        if missing:
            problems.add('grammar_verb_forms', loc, f'Missing compact forms: {", ".join(sorted(missing))}.')
    if pos != 'NOUN':
        return
    article, gender = grammar['article'], grammar['gender']
    if language.split('-',1)[0] == 'de':
        if grammar['number'] == 'plural_only':
            valid = article == 'die' and gender is None
        else:
            valid = gender in ARTICLES and article == ARTICLES.get(gender)
    else:
        valid = (
            (gender in profile['genders'] if profile['genders'] else gender is None)
            and (profile['noun_article'] != 'required' or _informative(article))
            and (profile['noun_article'] != 'none' or article is None)
        )
    if not valid:
        problems.add('grammar_noun', loc, 'Noun article or gender does not match its language and number.')


def _dictionaries(store, profiles, problems):
    for line, grammar in store.rows('grammar'):
        location = f'grammar.jsonl:{line}'
        _verify_tag(grammar['language'], problems, location + '/language')
        key = sha256(json_bytes({name: value for name,value in grammar.items() if name != 'id'})).hexdigest()
        if not store.claim('grammar_content', key, grammar['id']):
            problems.add('grammar_duplicate', location, 'Reference the existing shared grammar instead of copying it.')
    for line, lexeme in store.rows('lexemes'):
        location = f'lexemes.jsonl:{line}'
        _verify_tag(lexeme['language'], problems, location + '/language')
        if not _informative(lexeme['lemma']):
            problems.add('lexeme_lemma', location + '/lemma', 'A lexeme needs a dictionary form.')
        key = '\x1f'.join((lexeme['language'], _normalized(lexeme['lemma']),lexeme['pos'],lexeme['grammar']))
        if not store.claim('lexeme_identity', key, lexeme['id']):
            problems.add('lexeme_duplicate', location, 'Dictionary identity already exists.')
        found = store.get('grammar', lexeme['grammar'])
        if found is None:
            problems.add('lexeme_grammar', location + '/grammar', 'Shared grammar record is missing.')
            continue
        grammar_line, grammar = found
        store.claim('grammar_use', grammar['id'], lexeme['id'])
        if grammar['language'] != lexeme['language']:
            problems.add('lexeme_grammar', location + '/grammar', 'Grammar and lexeme languages disagree.')
            continue
        # A grammar can serve multiple POS entries; apply each unique POS contract once.
        if (lexeme['pos'] in ('VERB','AUX') and 'infinitive' in grammar['forms']
            and lexeme['language'].split('-',1)[0] == 'de'
            and _normalized(grammar['forms']['infinitive']) != _normalized(lexeme['lemma'])):
            problems.add('grammar_lemma', location, 'German infinitive must match its dictionary form.')
        if store.claim('grammar_profile_checked', grammar['id'] + '/' + lexeme['pos'], lexeme['id']):
            _grammar_rules(grammar, lexeme['pos'], profiles, problems, f'grammar.jsonl:{grammar_line}')


def _practice_target_valid(entry, base_profile, loc, problems):
    if entry['eligibility'] != 'practice':
        return
    target = entry['targets']['base']
    if not _informative(entry['translation']) or not _informative(target['form']) or (
        _normalized(target['form']) != _normalized(entry['translation'])
    ):
        problems.add('meaning_translation', loc, 'Canonical base form must match the entry’s translation.')
    if any(not _informative(item) for item in (*entry['targets']['source'], *target['variants'])):
        problems.add('meaning_variant', loc, 'Orthographic variants must be meaningful strings.')
    if base_profile is None:
        return
    article, gender = target['article'], target['gender']
    if target['pos'] == 'NOUN':
        valid = (
            (gender in base_profile['genders'] if base_profile['genders'] else gender is None)
            and (base_profile['noun_article'] != 'required' or _informative(article))
            and (base_profile['noun_article'] != 'none' or article is None)
        )
        if base_profile['language'].split('-',1)[0] == 'de':
            valid = article == 'die' and gender is None if target.get('number') == 'plural_only' else (
                gender in ARTICLES and article == ARTICLES.get(gender)
            )
        if not valid:
            problems.add('meaning_noun_target', loc + '/targets/base', 'Noun answer lacks the correct article or gender.')
    elif article is not None or gender is not None or 'number' in target:
        problems.add('meaning_noun_target', loc + '/targets/base', 'Only noun targets carry article or gender data.')


def _meanings(source, store, profiles, problems):
    base_profile = profile_for(profiles, source.base_language)
    for stream in ('senses','phrases'):
        for line, entry in store.rows(stream):
            loc = f'{stream}.jsonl:{line}'
            if not _informative(entry['gloss']):
                problems.add('meaning_gloss', loc + '/gloss', 'Supply a concise meaning or grammatical explanation.')
            if stream == 'phrases' and not _informative(entry['lemma']):
                problems.add('meaning_lemma', loc + '/lemma', 'Supply the phrase form.')
            if 'meaning' in entry and not _informative(entry['meaning']):
                problems.add('meaning_definition', loc + '/meaning', 'Supply a meaningful distinction or omit the field.')
            reason = entry['reason']
            if entry['eligibility'] == 'unresolved':
                problems.add('unresolved_meaning', loc, 'Resolve this entry before preparing the complete book.')
            elif entry['eligibility'] == 'practice':
                if reason is not None or entry['targets'] is None:
                    problems.add('meaning_eligibility', loc, 'Trainable entry requires canonical targets with no exclusion reason.')
                else:
                    _practice_target_valid(entry, base_profile, loc, problems)
            elif reason in (None, 'uncertain') or entry['targets'] is not None:
                problems.add('meaning_eligibility', loc, 'Lookup-only entry requires a supported reason and no answer target.')
            if stream == 'senses':
                lexeme = store.get('lexemes', entry['lexeme'])
                if lexeme is None:
                    problems.add('sense_lexeme', loc + '/lexeme', 'Sense refers to a missing dictionary entry.')
                else:
                    store.claim('lexeme_use', entry['lexeme'], entry['id'])
                    if reason == 'proper_name' and lexeme[1]['pos'] != 'PROPN':
                        problems.add('meaning_eligibility', loc, 'Proper-name exception requires a proper-name lexeme.')
                related = entry['related_phrase']
                if reason == 'phrase_component' and related is None:
                    problems.add('sense_phrase', loc, 'A phrase component must identify its related phrase.')
                if related is not None and store.get('phrases', related) is None:
                    problems.add('sense_phrase', loc + '/related_phrase', 'Related phrase is missing.')


def _component(store, component, problems, location):
    lexeme = store.get('lexemes', component['lexeme'])
    sense = store.get('senses', component['sense'])
    if lexeme is None:
        problems.add('component_lexeme', location + '/lexeme', 'Missing dictionary entry for this analysis.')
    if sense is None or sense[1]['lexeme'] != component['lexeme']:
        problems.add('component_sense', location + '/sense', 'Sense is missing or belongs to a different dictionary entry.')
    else:
        store.claim('sense_use', component['sense'], component['id'])
        if sense[1]['reason'] == 'source_anomaly' and not _informative(component['note']):
            problems.add('component_note', location, 'Explain the source form without replacing it.')
    if not component['features'] and not _informative(component['note']):
        problems.add('component_note', location, 'Each word analysis needs grammatical information or an explanation.')


def _surface_locations(store, source_order, surfaces, problems, loc, prefix):
    found = {}
    ordered = []
    for ref in surfaces:
        known = store.get('surfaces', ref)
        if known is None or known[1]['kind'] != 'lexical':
            problems.add(prefix + '_not_lexical', loc, 'References must identify existing lexical source spans.')
            continue
        row = known[1]
        found[ref] = row
        ordered.append((source_order.get(row['block'], -1), row['start']))
    if ordered != sorted(ordered):
        problems.add(prefix + '_order', loc, 'List source references in reading order.')
    return found


def _groups(source, store, problems):
    source_order = {block.id: ordinal for ordinal, block in enumerate(source.blocks)}
    block_languages = {block.id: block.language or source.source_language for block in source.blocks}
    for line, component in store.rows('components'):
        _component(store, component, problems, f'components.jsonl:{line}')
    for line, group in store.rows('groups'):
        loc = f'groups.jsonl:{line}'
        surfaces = _surface_locations(store, source_order, group['surfaces'], problems, loc, 'group')
        for key in surfaces:
            if not store.claim('surface_group', key, group['id']):
                problems.add('group_duplicate_owner', loc, 'A lexical source span belongs to two groups.')
        seen = set()
        for key in group['components']:
            result = store.get('components', key)
            if result is None:
                problems.add('group_missing_component', loc, 'Group refers to a missing analysis component.')
                continue
            if not store.claim('component_group', key, group['id']):
                problems.add('group_duplicate_component', loc, 'An analysis component belongs to two groups.')
            component = result[1]
            roles = set(component['surface_roles'])
            if not roles or not roles <= surfaces.keys():
                problems.add('group_component_coverage', loc, 'Analysis roles must reference lexical spans of the same group.')
            seen.update(roles)
            lexeme = store.get('lexemes', component['lexeme'])
            if lexeme:
                tag = lexeme[1]['language']
                for ref in roles & surfaces.keys():
                    surface = surfaces[ref]
                    expected = surface['language'] or block_languages.get(surface['block'])
                    if expected and expected.split('-',1)[0] != tag.split('-',1)[0]:
                        problems.add('group_language', loc, 'Surface and dictionary languages disagree. Identify code switching explicitly.')
        if seen != surfaces.keys():
            problems.add('group_component_coverage', loc, 'Each lexical span in a group needs an analysis role.')
    for line, row in store.unclaimed('surfaces','surface_group'):
        if row['kind'] == 'lexical':
            problems.add('group_missing_owner', f'surfaces.jsonl:{line}', 'Lexical source span has no analysis group.')
    for line, _ in store.unclaimed('components','component_group'):
        problems.add('component_group', f'components.jsonl:{line}', 'Analysis component has no group.')
    return source_order


def _phrases(store, source_order, problems):
    for line,use in store.rows('phrase-uses'):
        loc = f'phrase-uses.jsonl:{line}'
        if store.get('phrases', use['phrase']) is None:
            problems.add('phrase_reference', loc + '/phrase', 'Unknown phrase entry.')
        else:
            store.claim('phrase_use', use['phrase'], use['id'])
        surfaces = _surface_locations(store, source_order, use['surfaces'], problems, loc, 'phrase')
        covered = set()
        for key in use['components']:
            component = store.get('components', key)
            if component is None:
                problems.add('phrase_component', loc + '/components', 'Phrase references an unknown analysis component.')
            else:
                overlap = set(component[1]['surface_roles']) & surfaces.keys()
                if not overlap:
                    problems.add('phrase_surface_membership', loc, 'A phrase component has no source span in this occurrence.')
                covered.update(overlap)
        if covered != surfaces.keys():
            problems.add('phrase_surface_membership', loc, 'Each phrase span must be covered by an explicit component.')


def validate_graph(source, store, data, problems, *, pending):
    """Validate shared grammar and all source-to-meaning references."""
    profiles = _profiles(source, data, problems)
    _dictionaries(store, profiles, problems)
    _meanings(source, store, profiles, problems)
    _phrases(store, _groups(source, store, problems), problems)
    if not pending:
        for stream, role in (('lexemes','lexeme_use'),('senses','sense_use'),('grammar','grammar_use'),
                             ('phrases','phrase_use')):
            for line, _ in store.unclaimed(stream, role):
                problems.add('unused_dictionary_record', f'{stream}.jsonl:{line}', 'Unused record in the complete source.')
    return profiles
