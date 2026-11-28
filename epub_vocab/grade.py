"""Strict grading for typed practice answers."""

from dataclasses import dataclass

from .unicode_text import normalize_nfc


@dataclass(frozen=True, slots=True)
class Grade:
    """A grading result with the answer revealed for post-submission feedback."""

    correct: bool
    expected: str
    expected_gender: str | None


def _normalize(value: str) -> str:
    """Apply the pinned NFC and whitespace normalization used by practice records."""
    return ' '.join(normalize_nfc(value).split())


def grade(bundle: dict, text: str, gender: str | None) -> Grade:
    """Grade against only canonical and explicitly permitted forms.

    Matching preserves case, accents and orthographic distinctions. Gender is
    required when the answer says so; any supplied gender must match a configured
    answer gender.
    """
    answer = bundle['answer']
    expected = answer['canonical']
    expected_gender = answer['gender']
    accepted = {expected, *answer['variants']}
    normalized = _normalize(text)
    gender_ok = (
        (not answer['gender_required'] or gender is not None)
        and (gender is None or expected_gender is None or gender == expected_gender)
    )
    return Grade(normalized in {_normalize(item) for item in accepted} and gender_ok,
                 expected, expected_gender)
