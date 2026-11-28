"""Compile the project's closed Draft 7 vocabulary without imports or network resolution."""

from __future__ import annotations

from functools import lru_cache
import re

DRAFT7 = 'http://json-schema.org/draft-07/schema#'
_TYPES = {
    'object': lambda value: type(value) is dict,
    'array': lambda value: type(value) is list,
    'string': lambda value: type(value) is str,
    'null': lambda value: value is None,
    'boolean': lambda value: type(value) is bool,
    'integer': lambda value: type(value) is int or (type(value) is float and value.is_integer()),
}
_KEYS = frozenset((
    'type', 'properties', 'required', 'additionalProperties', 'propertyNames', 'items',
    'enum', 'pattern', 'minimum', 'maximum', 'minLength', 'maxLength',
    'minItems', 'maxItems', 'uniqueItems', 'maxProperties',
))


class SchemaError(ValueError):
    """An unexpected rule in the trusted project schema."""


def verify(rule, *, root=False):
    """Fail closed during generation on keywords this engine does not implement."""
    if type(rule) is not dict or set(rule) - (_KEYS | ({'$schema', 'title'} if root else set())):
        raise SchemaError('Unsupported schema construct')
    if root and rule.get('$schema') != DRAFT7:
        raise SchemaError('Expected a trusted Draft 7 root')
    declared = rule.get('type')
    types = declared if isinstance(declared, list) else [declared]
    if not types or any(not isinstance(name, str) or name not in _TYPES for name in types):
        raise SchemaError('Missing or unsupported schema type')
    if 'enum' in rule and (not rule['enum'] or any(value is not None and type(value) is not str for value in rule['enum'])):
        raise SchemaError('This contract supports nonempty string enums')
    if rule.get('uniqueItems') and rule.get('items', {}).get('type') != 'string':
        raise SchemaError('This contract supports uniqueness for string lists')
    if 'pattern' in rule:
        re.compile(rule['pattern'])
    for subrule in rule.get('properties', {}).values():
        verify(subrule)
    for key in ('items', 'propertyNames', 'additionalProperties'):
        if key in rule and not (key == 'additionalProperties' and rule[key] is False):
            verify(rule[key])


def _pointer(path, token):
    return path + '/' + str(token).replace('~', '~0').replace('/', '~1')


@lru_cache(maxsize=128)
def _regex(pattern):
    return re.compile(pattern)


def check(schema, record):
    """Return deterministic (JSON pointer, error) pairs for a record."""
    problems = []

    def add(path, message):
        problems.append((path or '/', message))

    def visit(rule, item, path):
        declared = rule['type']
        types = declared if isinstance(declared, list) else [declared]
        if not any(_TYPES[name](item) for name in types):
            add(path, 'expected ' + ' or '.join(types))
            return
        if 'enum' in rule and item not in rule['enum']:
            add(path, 'value is outside the allowed set')
        if type(item) is str:
            if len(item) < rule.get('minLength', 0) or len(item) > rule.get('maxLength', float('inf')):
                add(path, 'string length outside contract')
            if 'pattern' in rule and not _regex(rule['pattern']).search(item):
                add(path, 'string does not match required pattern')
        elif type(item) in (int, float):
            if item < rule.get('minimum', -float('inf')) or item > rule.get('maximum', float('inf')):
                add(path, 'number outside contract')
        elif type(item) is list:
            if len(item) < rule.get('minItems', 0) or len(item) > rule.get('maxItems', float('inf')):
                add(path, 'list length outside contract')
            if rule.get('uniqueItems'):
                # Invalid, non-string members get their own type errors below.
                strings = [x for x in item if type(x) is str]
                if len(strings) != len(set(strings)):
                    add(path, 'list entries must be unique')
            if 'items' in rule:
                for n, child in enumerate(item):
                    visit(rule['items'], child, _pointer(path, n))
        elif type(item) is dict:
            if len(item) > rule.get('maxProperties', float('inf')):
                add(path, 'too many object properties')
            properties = rule.get('properties', {})
            extra = rule.get('additionalProperties', True)
            for key in rule.get('required', []):
                if key not in item:
                    add(_pointer(path, key), 'required field missing')
            for key in sorted(item):
                child_path = _pointer(path, key)
                if 'propertyNames' in rule:
                    visit(rule['propertyNames'], key, child_path)
                if key in properties:
                    visit(properties[key], item[key], child_path)
                elif extra is False:
                    add(child_path, 'unexpected field')
                elif isinstance(extra, dict):
                    visit(extra, item[key], child_path)

    visit(schema, record, '')
    return tuple(problems)
