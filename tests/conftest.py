import os

import pytest

from trustnet import similarity  # imported first, so tests in this process still know the normal address

# Commands that tests start as separate programs must not find a real Ollama server: results would depend on the machine.
os.environ["TRUSTNET_OLLAMA"] = "http://127.0.0.1:9"


@pytest.fixture(autouse=True)
def no_remembered_vectors():
    """Vectors remembered by one test must not make the model look available in the next."""
    similarity._known.clear()
