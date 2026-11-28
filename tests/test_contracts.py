"""Closed record contracts exercised against tool output and Draft 7."""

import copy
import unittest


class ContractTests(unittest.TestCase):
    def cases(self):
        surface = {'id': 's-a', 'block': 'b-1', 'start': 0, 'end': 3,
                   'kind': 'lexical', 'language': None}
        number_as_integer = {**surface, 'end': 3.0}
        empty_group = {'id': 'g-1', 'surfaces': [], 'components': ['c-1']}
        valid_group = {**empty_group, 'surfaces': ['s-a']}
        profiles = {'languages': [{'language': 'ja', 'genders': [], 'noun_article': 'none',
                                   'infinitive': False, 'verb_forms': ['dictionary']}]}
        return [
            ('surfaces', surface, True),
            ('surfaces', number_as_integer, True),
            ('surfaces', {**surface, 'start': True}, False),
            ('surfaces', {**surface, 'start': -1}, False),
            ('surfaces', {**surface, 'end': 2.5}, False),
            ('surfaces', {**surface, 'id': 's-a\n'}, False),
            ('surfaces', {**surface, 'text': 'pretended'}, False),
            ('surfaces', {k: v for k, v in surface.items() if k != 'block'}, False),
            ('groups', empty_group, False),
            ('groups', valid_group, True),
            ('groups', {**valid_group, 'surfaces': ['s-a', 's-a']}, False),
            ('profiles', profiles, True),
            ('profiles', {**profiles, 'load-code': '/outside'}, False),
            ('reviewed-blocks', {'block': 'b-1', 'complete': True}, False),
            ('reviewed-blocks', {'block': 'b-1'}, True),
        ]

    def test_compiled_contracts_are_strict_and_never_change_records(self):
        from epub_vocab.contracts import check_record
        for stream, record, accepted in self.cases():
            with self.subTest(stream=stream, record=record):
                original = copy.deepcopy(record)
                errors = check_record(stream, record)
                self.assertEqual(not errors, accepted, errors)
                self.assertEqual(record, original)

    def test_compiled_form_matches_trusted_schema(self):
        from epub_vocab.contracts import check_record, schemas
        from epub_vocab.contracts.schema_engine import check
        for stream, record, _ in self.cases():
            with self.subTest(stream=stream, record=record):
                self.assertEqual(check_record(stream, record), check(schemas()[stream], record))

    def test_generated_tables_match_versioned_files(self):
        from epub_vocab.contracts import schemas
        from epub_vocab.contracts._generated_v1 import SCHEMAS
        self.assertEqual(SCHEMAS, schemas())

    def test_matches_independent_draft7_validator_when_available(self):
        try:
            from jsonschema import Draft7Validator
        except ImportError:
            self.skipTest('Optional Draft 7 reference validator unavailable')
        from epub_vocab.contracts import schemas
        contracts = schemas()
        for schema in contracts.values():
            Draft7Validator.check_schema(schema)
        for stream, record, accepted in self.cases():
            with self.subTest(stream=stream, record=record):
                self.assertEqual(Draft7Validator(contracts[stream]).is_valid(record), accepted)

    def test_generator_rejects_a_replaced_meta_schema_or_external_ref(self):
        from epub_vocab.contracts.schema_engine import SchemaError, verify
        for broken in (
            {'$schema': 'https://other.invalid/schema#', 'type': 'string'},
            {'$ref': 'https://other.invalid/canary'},
            {'type': 'object', 'properties': {'id': {'type': 'string', 'default': 'invented'}}},
        ):
            with self.subTest(broken=broken), self.assertRaises(SchemaError):
                verify(broken, root=True)

    def test_packaged_record_examples_match_their_declared_results(self):
        from importlib import resources
        import json
        from epub_vocab.contracts import check_record
        artifact = resources.files('epub_vocab.contracts').joinpath('examples.json')
        rows = json.loads(artifact.read_text(encoding='utf-8'))
        for example in rows:
            with self.subTest(name=example['label']):
                self.assertEqual(not check_record(example['stream'],example['record']),example['valid'])
