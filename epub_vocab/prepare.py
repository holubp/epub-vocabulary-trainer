"""Create the portable, immutable source package for one Codex preparation job."""

from dataclasses import asdict
from importlib import resources
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .candidates import german_candidates
from .codex_task import DRAFT_FILES
from .models import SourceBook, SourceManifest
from .output import output_path
from .prepared_source import json_bytes, prepare_source
from .source import make_manifest

RUNTIME = (
    '__init__.py','annotation_graph.py','annotations.py','archive.py','candidates.py','codex_task.py','diagnostics.py',
    'models.py','output.py','practice_records.py','prepared_source.py','record_store.py','response_store.py',
    'source.py','unicode_text.py','unicode16.json','UNICODE-LICENSE.txt',
    'contracts/__init__.py','contracts/_generated_v1.py','contracts/schema_engine.py','contracts/v1.json',
)
TASK_SCRIPT = '''"""Entry point packaged with a private EPUB preparation task."""
from pathlib import Path
from epub_vocab.codex_task import main

if __name__ == '__main__':
    raise SystemExit(main(package_root=Path(__file__).resolve().parent))
'''


def _write_rows(zip_file, path, rows):
    with zip_file.open(path, 'w') as stream:
        for row in rows:
            stream.write(json_bytes(row))


def _known_profiles(source):
    languages = sorted({source.source_language.split('-')[0],source.base_language.split('-')[0]})
    known = {
        'de': {'language':'de','genders':['masculine','feminine','neuter'],'noun_article':'required',
               'infinitive':True,'verb_forms':['infinitive','present_1sg','past_1sg','past_participle','perfect_auxiliary']},
        'cs': {'language':'cs','genders':['masculine_animate','masculine_inanimate','feminine','neuter'],
               'noun_article':'none','infinitive':True,'verb_forms':['infinitive']},
    }
    return {'languages':[known[language] for language in languages if language in known]}


def build_package(book: SourceBook, manifest: SourceManifest, out: Path, *, force=False) -> None:
    """Write a complete task directory as a ZIP with no source EPUB asset."""
    if make_manifest(book,manifest.source_language,manifest.base_language,manifest.lineage) != manifest:
        raise ValueError('Manifest does not belong to the extracted book.')
    source = prepare_source(manifest)
    base = resources.files(__package__)
    profiles = _known_profiles(source)
    with output_path(out, force=force) as temporary:
        with ZipFile(temporary, 'w', ZIP_DEFLATED, compresslevel=6) as pack:
            pack.writestr('task.py', TASK_SCRIPT)
            for name in RUNTIME:
                pack.writestr('epub_vocab/'+name, base.joinpath(*name.split('/')).read_bytes())
            for name in ('START.md','FORMAT.md','v1.json','examples.json'):
                target = name if name == 'START.md' else 'contracts/'+name
                pack.writestr(target, base.joinpath('contracts',name).read_bytes())
            pack.writestr('source/manifest.json', json_bytes({'version':source.version, **source.binding}))
            _write_rows(pack, 'source/blocks.jsonl', (asdict(block) for block in source.blocks))
            _write_rows(pack, 'source/chapters.jsonl', (asdict(chapter) for chapter in source.chapters))
            _write_rows(pack, 'source/candidates.jsonl', (
                row for block in source.blocks
                if (block.language or source.source_language).split('-')[0] == 'de'
                for row in german_candidates(block)
            ))
            for name in DRAFT_FILES:
                content = json_bytes(profiles) if name == 'profiles.json' else (
                    json_bytes({'model':None,'effort':None,'speed':None}) if name == 'provenance.json' else b''
                )
                pack.writestr('draft-template/'+name, content)
