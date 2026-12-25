"""Small replacements for three libraries, so that the page downloads about 9 MB instead of 30 MB.

Only the browser uses this file. `requests` and `cryptography` are never called on the page (no network, no signing).
The scikit-learn part is ten lines of numpy, and tests/test_demo.py checks that it gives the same numbers as the original.
"""

import re
import sys
from collections import Counter
from types import ModuleType

import numpy as np


class TfidfVectorizer:
    """scikit-learn's default word weighting: count * (ln((1 + texts) / (1 + texts with the word)) + 1), length 1."""

    def __init__(self, token_pattern):
        self.words = re.compile(token_pattern).findall

    def fit_transform(self, texts):
        counted = [Counter(self.words(text.lower())) for text in texts]
        column = {word: i for i, word in enumerate(sorted(set().union(*counted)))}
        if not column:
            raise ValueError("empty vocabulary")
        counts = np.zeros((len(texts), len(column)))
        for row, words in zip(counts, counted):
            for word, count in words.items():
                row[column[word]] = count
        return _unit(counts * (np.log((1 + len(texts)) / (1 + (counts > 0).sum(axis=0))) + 1))


def _unit(rows):
    length = np.linalg.norm(rows, axis=1, keepdims=True)
    return rows / np.where(length == 0, 1, length)


def cosine_similarity(rows):
    rows = _unit(rows)
    return rows @ rows.T


def install():
    """Let `import sklearn...`, `import requests` and `import cryptography...` find these replacements."""
    contents = {
        "requests": {}, "sklearn": {}, "sklearn.feature_extraction": {}, "sklearn.metrics": {},
        "sklearn.feature_extraction.text": {"TfidfVectorizer": TfidfVectorizer},
        "sklearn.metrics.pairwise": {"cosine_similarity": cosine_similarity},
        "cryptography": {}, "cryptography.exceptions": {"InvalidSignature": Exception},
        "cryptography.hazmat": {}, "cryptography.hazmat.primitives": {}, "cryptography.hazmat.primitives.asymmetric": {},
        "cryptography.hazmat.primitives.asymmetric.ed25519": {"Ed25519PrivateKey": None, "Ed25519PublicKey": None},
    }
    for name, attributes in contents.items():
        module = ModuleType(name)
        module.__dict__.update(attributes)
        module.__path__ = []  # so that Python accepts it as a package
        sys.modules[name] = module
