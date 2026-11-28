"""Versioned v1 annotation contracts shared with the portable Codex package."""

from importlib import resources
import json

from .schema_engine import check


def schemas() -> dict[str, dict]:
    """Load the repository's trusted Draft 7 definitions."""
    return json.loads(resources.files(__package__).joinpath('v1.json').read_text(encoding='utf-8'))


def check_record(stream: str, record) -> tuple[tuple[str, str], ...]:
    from ._generated_v1 import SCHEMAS

    return check(SCHEMAS[stream], record)
