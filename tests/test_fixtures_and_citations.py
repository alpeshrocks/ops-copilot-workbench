from __future__ import annotations

from opsworkbench.citations import CitationIndex, verify_span
from opsworkbench.extractor import extract_workbench_grounded
from opsworkbench.fixtures import load_cases


def test_frozen_corpus_counts() -> None:
    cases = load_cases()
    assert len(cases) == 30
    resolvable = [c for c in cases if c.ground_truth.resolvable]
    unresolvable = [c for c in cases if not c.ground_truth.resolvable]
    assert len(resolvable) == 22
    assert len(unresolvable) == 8
    assert len({c.case_id for c in cases}) == 30
    assert len([c for c in cases if c.in_workbench_queue]) == 10


def test_all_extracted_citations_match_exact_offsets() -> None:
    for case in load_cases():
        extracted, _ = extract_workbench_grounded(case)
        assert extracted.citations, f"No citations for {case.case_id}"
        for field_name, span in extracted.citations.items():
            assert verify_span(case.document_text, span), (
                f"{case.case_id}.{field_name} span mismatch: {span}"
            )
            assert span.line_start >= 1
            assert span.line_end >= span.line_start


def test_citation_index_quote_lookup_prefers_expected_section() -> None:
    case = load_cases()[0]
    idx = CitationIndex(case.document_text)
    span = idx.cite_quote(case.ground_truth.bol_number or "", preferred_section="BOL")
    assert span is not None
    assert span.section == "BOL"
    assert verify_span(case.document_text, span)
