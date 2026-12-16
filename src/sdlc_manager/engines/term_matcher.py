"""Coincidencia simple y reproducible por terminos (SPEC-014, Requirement 4.1).

Compara palabras sueltas, sin modelos de lenguaje: minusculas, sin acentos, de al
menos tres caracteres y sin palabras vacias frecuentes en espanol e ingles.
"""

from __future__ import annotations

import re
import unicodedata

MIN_TERM_LENGTH = 3
_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "and",
        "are",
        "but",
        "con",
        "del",
        "desde",
        "este",
        "esta",
        "for",
        "from",
        "las",
        "los",
        "not",
        "para",
        "por",
        "que",
        "sin",
        "sobre",
        "the",
        "this",
        "una",
        "uno",
        "with",
    }
)


def terms_of(*texts: str | None) -> frozenset[str]:
    """Terminos normalizados de uno o varios textos."""
    words: set[str] = set()
    for text in texts:
        if text:
            words.update(
                word
                for word in _WORD.findall(_fold(text))
                if len(word) >= MIN_TERM_LENGTH and word not in _STOPWORDS
            )
    return frozenset(words)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()
