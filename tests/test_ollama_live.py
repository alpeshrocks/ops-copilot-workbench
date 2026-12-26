from __future__ import annotations

import pytest

from opsworkbench.extractor import extract_with_ollama, ollama_available
from opsworkbench.fixtures import get_case_map


@pytest.mark.ollama
def test_ollama_extracts_valid_json_when_available() -> None:
    if not ollama_available():
        pytest.skip("Local Ollama server not reachable")
    case = get_case_map()["FRT-101"]
    claim, elapsed_ms, _ = extract_with_ollama(case, model="llama3.2:latest")
    assert elapsed_ms > 0
    assert claim.bol_number is not None
