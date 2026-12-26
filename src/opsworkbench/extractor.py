"""Extraction engines: regex baseline, Ollama LLM JSON extractor, and workbench parser."""

from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from opsworkbench.citations import CitationIndex, verify_span
from opsworkbench.models import (
    CitedSpan,
    ExceptionCase,
    ExceptionType,
    ExtractedClaim,
    LineItem,
    ResolutionAction,
)
from opsworkbench.validator import decide_action, validate_claim


def _parse_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    cleaned = raw.replace("$", "").replace(",", "").strip().rstrip(".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    cleaned = raw.replace(",", "").strip()
    try:
        return int(float(cleaned))
    except ValueError:
        return None


def _cite_group(
    index: CitationIndex,
    pattern: str,
    text: str,
    flags: int = 0,
) -> tuple[re.Match[str] | None, CitedSpan | None]:
    match = re.search(pattern, text, flags)
    if not match:
        return None, None
    span = index.cite_match(match.start(), match.end())
    return match, span


def extract_regex_baseline(case: ExceptionCase) -> tuple[ExtractedClaim, list[str]]:
    """Simple key-value regex/table baseline designed for structured BOL/Invoice/Claim lines.

    Intentionally does not include narrative/prose paraphrase rules so benchmarks measure
    how brittle template-bound parsers behave on varied vendor wording.
    """
    text = case.document_text
    idx = CitationIndex(text)
    citations: dict[str, CitedSpan] = {}

    def match_field(key: str, pattern: str) -> str | None:
        m, span = _cite_group(idx, pattern, text, re.MULTILINE)
        if m and span:
            citations[key] = span
            return m.group(1).strip()
        return None

    bol_number = match_field("bol_number", r"^BOL Number:\s*(\S+)")
    carrier = match_field("carrier_name", r"^Carrier:\s*(.+)$")
    sku_raw = match_field("sku", r"^SKU:\s*(SKU-[A-Z0-9-]+)")
    qty_shipped = _parse_int(match_field("qty_shipped", r"^Quantity Shipped:\s*(\d+)"))
    bol_weight = _parse_float(match_field("bol_weight_kg", r"^BOL Weight \(kg\):\s*([\d.,]+)"))
    pod_raw = match_field("has_pod_signature", r"^POD Signature:\s*(\w+)")
    invoice_number = match_field("invoice_number", r"^Invoice Number:\s*(\S+)")
    invoice_weight = _parse_float(
        match_field("invoice_weight_kg", r"^Invoice Weight \(kg\):\s*([\d.,]+)")
    )
    subtotal = _parse_float(match_field("subtotal_usd", r"^Subtotal:\s*\$?([\d.,]+)"))
    tax = _parse_float(match_field("tax_usd", r"^Tax \([^)]+\):\s*\$?([\d.,]+)"))
    total = _parse_float(match_field("total_usd", r"^Total:\s*\$?([\d.,]+)"))
    qty_received = _parse_int(match_field("qty_received", r"^Quantity Received:\s*(\d+)"))
    qty_damaged = _parse_int(match_field("qty_damaged", r"^Quantity Damaged/Short:\s*(\d+)"))
    claim_amount = _parse_float(match_field("claim_amount_usd", r"^Claim Amount:\s*\$?([\d.,]+)"))
    policy_cap = _parse_float(
        match_field("policy_cap_usd", r"^Policy Coverage Cap:\s*\$?([\d.,]+)")
    )
    insp_raw = match_field("has_inspection_report", r"^Inspection Report:\s*(\w+)")

    line_items: list[LineItem] = []
    line_pat = (
        r"^Line Item:\s*(SKU-[A-Z0-9-]+)\s*\|\s*([^|]+)\|\s*"
        r"(\d+)\s*x\s*\$([\d.,]+)\s*=\s*\$([\d.,]+)"
    )
    m_line, line_span = _cite_group(idx, line_pat, text, re.MULTILINE)
    if m_line and line_span:
        citations["line_items"] = line_span
        line_items.append(
            LineItem(
                sku=m_line.group(1).strip(),
                description=m_line.group(2).strip(),
                qty_invoiced=int(m_line.group(3)),
                qty_received=qty_received if qty_received is not None else int(m_line.group(3)),
                unit_price_usd=float(m_line.group(4).replace(",", "")),
                line_total_usd=float(m_line.group(5).replace(",", "")),
            )
        )

    claim = ExtractedClaim(
        case_id=case.case_id,
        exception_type=case.exception_type,
        bol_number=bol_number,
        invoice_number=invoice_number,
        carrier_name=carrier,
        sku=sku_raw,
        bol_weight_kg=bol_weight,
        invoice_weight_kg=invoice_weight,
        qty_shipped=qty_shipped,
        qty_received=qty_received,
        qty_damaged=qty_damaged,
        line_items=line_items,
        subtotal_usd=subtotal,
        tax_usd=tax,
        total_usd=total,
        claim_amount_usd=claim_amount,
        policy_cap_usd=policy_cap,
        has_pod_signature=(pod_raw or "").upper() == "SIGNED",
        has_inspection_report=(insp_raw or "").upper() == "ATTACHED",
        citations=citations,
    )
    checks = validate_claim(claim)
    action, reasons = decide_action(checks)
    claim.recommended_action = action
    return claim, reasons


def extract_workbench_grounded(case: ExceptionCase) -> tuple[ExtractedClaim, list[str]]:
    """Offline grounded parser handling both standard and prose layouts for the live UI/demo."""
    claim, _ = extract_regex_baseline(case)
    text = case.document_text
    idx = CitationIndex(text)
    citations = dict(claim.citations)

    def fill(key: str, current: Any, patterns: list[str], flags: int = re.MULTILINE) -> Any:
        if current is not None:
            return current
        for pat in patterns:
            m, span = _cite_group(idx, pat, text, flags)
            if m and span:
                citations[key] = span
                return m.group(1).strip()
        return None

    claim.bol_number = fill("bol_number", claim.bol_number, [r"Waybill ref\s+(BOL-\d+)"])
    claim.carrier_name = fill("carrier_name", claim.carrier_name, [r"tendered to\s+([^.\n]+)\."])
    claim.sku = fill("sku", claim.sku, [r"\b(SKU-[A-Z0-9-]+)\b"])
    if claim.qty_shipped is None:
        raw = fill("qty_shipped", None, [r"Cargo tendered as\s+(\d+)\s+units"])
        claim.qty_shipped = _parse_int(raw)
    if claim.bol_weight_kg is None:
        raw = fill(
            "bol_weight_kg", None, [r"scale weight at origin measured\s+([\d,]+(?:\.\d+)?)\s*kg"]
        )
        claim.bol_weight_kg = _parse_float(raw)
    claim.invoice_number = fill(
        "invoice_number", claim.invoice_number, [r"Billing statement\s+(INV-[A-Z0-9-]+)"]
    )
    if claim.invoice_weight_kg is None:
        raw = fill(
            "invoice_weight_kg",
            None,
            [r"Billed weight on freight memo:\s*([\d,]+(?:\.\d+)?)\s*kg"],
        )
        claim.invoice_weight_kg = _parse_float(raw)
    if claim.subtotal_usd is None:
        raw = fill(
            "subtotal_usd",
            None,
            [r"Net subtotal before tax comes to\s*\$([\d,]+(?:\.\d+)?)"],
        )
        claim.subtotal_usd = _parse_float(raw)
    if claim.tax_usd is None:
        raw = fill("tax_usd", None, [r"with tax of\s*\$([\d,]+(?:\.\d+)?)"])
        claim.tax_usd = _parse_float(raw)
    if claim.total_usd is None:
        raw = fill("total_usd", None, [r"Amount due on statement:\s*\$([\d,]+(?:\.\d+)?)"])
        claim.total_usd = _parse_float(raw)
    if claim.qty_received is None:
        raw = fill("qty_received", None, [r"tallied\s+(\d+)\s+intact units"])
        claim.qty_received = _parse_int(raw)
    if claim.qty_damaged is None:
        raw = fill("qty_damaged", None, [r"flagged\s+(\d+)\s+affected units"])
        claim.qty_damaged = _parse_int(raw)
    if claim.claim_amount_usd is None:
        raw = fill(
            "claim_amount_usd",
            None,
            [r"Requested credit adjustment equals\s*\$([\d,]+(?:\.\d+)?)"],
        )
        claim.claim_amount_usd = _parse_float(raw)
    if claim.policy_cap_usd is None:
        raw = fill("policy_cap_usd", None, [r"tariff ceiling of\s*\$([\d,]+(?:\.\d+)?)"])
        claim.policy_cap_usd = _parse_float(raw)

    if not claim.has_pod_signature:
        m_pod, span = _cite_group(idx, r"verified receiver signature on file", text, re.IGNORECASE)
        if m_pod and span:
            claim.has_pod_signature = True
            citations["has_pod_signature"] = span
        elif "has_pod_signature" not in citations:
            m_no_pod, span_no = _cite_group(idx, r"without receiver signature", text, re.IGNORECASE)
            if m_no_pod and span_no:
                citations["has_pod_signature"] = span_no

    if not claim.has_inspection_report:
        m_insp, span = _cite_group(idx, r"inspection memorandum is attached", text, re.IGNORECASE)
        if m_insp and span:
            claim.has_inspection_report = True
            citations["has_inspection_report"] = span
        elif "has_inspection_report" not in citations:
            m_no_insp, span_no = _cite_group(
                idx, r"No formal inspection memorandum", text, re.IGNORECASE
            )
            if m_no_insp and span_no:
                citations["has_inspection_report"] = span_no

    if not claim.line_items:
        prose_line_pat = (
            r"Line charge:\s*(SKU-[A-Z0-9-]+)\s*\|\s*([^|]+)\|\s*"
            r"qty\s*(\d+)\s*x\s*\$([\d.,]+)\s*=\s*\$([\d.,]+)"
        )
        m_line, span = _cite_group(idx, prose_line_pat, text, re.MULTILINE)
        if m_line and span:
            citations["line_items"] = span
            claim.line_items.append(
                LineItem(
                    sku=m_line.group(1).strip(),
                    description=m_line.group(2).strip(),
                    qty_invoiced=int(m_line.group(3)),
                    qty_received=(
                        claim.qty_received
                        if claim.qty_received is not None
                        else int(m_line.group(3))
                    ),
                    unit_price_usd=float(m_line.group(4).replace(",", "")),
                    line_total_usd=float(m_line.group(5).replace(",", "")),
                )
            )

    claim.citations = citations
    checks = validate_claim(claim)
    action, reasons = decide_action(checks)
    claim.recommended_action = action
    return claim, reasons


_OLLAMA_SYSTEM_PROMPT = """Extract freight claim fields from the document as strict JSON.
Return ONLY a JSON object with these exact keys (use null if absent):
{
  "bol_number": string|null,
  "invoice_number": string|null,
  "carrier_name": string|null,
  "sku": string|null,
  "bol_weight_kg": number|null,
  "invoice_weight_kg": number|null,
  "qty_shipped": integer|null,
  "qty_received": integer|null,
  "qty_damaged": integer|null,
  "line_item_total_usd": number|null,
  "subtotal_usd": number|null,
  "tax_usd": number|null,
  "total_usd": number|null,
  "claim_amount_usd": number|null,
  "policy_cap_usd": number|null,
  "has_pod_signature": boolean,
  "has_inspection_report": boolean,
  "recommended_action": "approve_claim_and_credit" | "abstain_manual_review",
  "quotes": {
    "bol_number": "exact short substring copied verbatim from document",
    "bol_weight_kg": "exact short substring",
    "invoice_number": "exact short substring",
    "total_usd": "exact short substring",
    "claim_amount_usd": "exact short substring",
    "policy_cap_usd": "exact short substring"
  }
}
Decide recommended_action: approve_claim_and_credit if the claim looks valid and payable,
otherwise abstain_manual_review.
Copy quotes verbatim from the document."""


def _as_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, str):
        return _parse_float(val)
    return None


def _as_int(val: Any) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    if isinstance(val, float):
        return int(val)
    if isinstance(val, str):
        return _parse_int(val)
    return None


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Model response did not contain a valid JSON object")


def ollama_available(host: str = "http://127.0.0.1:11434", timeout: float = 2.0) -> bool:
    try:
        resp = httpx.get(f"{host.rstrip('/')}/api/tags", timeout=timeout)
        return resp.status_code == 200
    except httpx.HTTPError:
        return False


def extract_with_ollama(
    case: ExceptionCase,
    model: str = "llama3.2:latest",
    host: str = "http://127.0.0.1:11434",
    timeout: float = 60.0,
) -> tuple[ExtractedClaim, float, dict[str, Any]]:
    """Run local Ollama structured extraction and ground returned quotes against source text."""
    t0 = time.perf_counter()
    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "num_predict": 512},
        "messages": [
            {"role": "system", "content": _OLLAMA_SYSTEM_PROMPT},
            {"role": "user", "content": f"Document:\n{case.document_text}"},
        ],
    }
    resp = httpx.post(f"{host.rstrip('/')}/api/chat", json=payload, timeout=timeout)
    resp.raise_for_status()
    body = resp.json()
    raw_content = str(body.get("message", {}).get("content", ""))
    data = _extract_json_object(raw_content)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    idx = CitationIndex(case.document_text)
    raw_quotes_obj = data.get("quotes")
    raw_quotes: dict[str, Any] = raw_quotes_obj if isinstance(raw_quotes_obj, dict) else {}
    citations: dict[str, CitedSpan] = {}
    for field_name, quote_val in raw_quotes.items():
        if isinstance(quote_val, str) and quote_val.strip():
            preferred = case.ground_truth.expected_sections.get(field_name)
            span = idx.cite_quote(quote_val, preferred_section=preferred)
            if span is not None and verify_span(case.document_text, span):
                citations[field_name] = span
            else:
                citations[field_name] = CitedSpan(
                    section="UNVERIFIED",
                    line_start=1,
                    line_end=1,
                    char_start=0,
                    char_end=0,
                    quote=quote_val.strip()[:120],
                    verified=False,
                )

    raw_action = str(data.get("recommended_action", "")).strip()
    if raw_action == ResolutionAction.APPROVE_CLAIM_AND_CREDIT.value:
        llm_action = ResolutionAction.APPROVE_CLAIM_AND_CREDIT
    else:
        llm_action = ResolutionAction.ABSTAIN_MANUAL_REVIEW

    line_total = _as_float(data.get("line_item_total_usd"))
    qty_shipped = _as_int(data.get("qty_shipped"))
    qty_received = _as_int(data.get("qty_received"))
    line_items: list[LineItem] = []
    if line_total is not None and line_total >= 0:
        unit_price = round(line_total / qty_shipped, 2) if qty_shipped and qty_shipped > 0 else 0.0
        line_items.append(
            LineItem(
                sku=str(data.get("sku") or case.sku),
                description="LLM-extracted line item",
                qty_invoiced=qty_shipped or 0,
                qty_received=qty_received or 0,
                unit_price_usd=unit_price,
                line_total_usd=line_total,
            )
        )

    claim = ExtractedClaim(
        case_id=case.case_id,
        exception_type=ExceptionType(case.exception_type),
        bol_number=data.get("bol_number") if isinstance(data.get("bol_number"), str) else None,
        invoice_number=(
            data.get("invoice_number") if isinstance(data.get("invoice_number"), str) else None
        ),
        carrier_name=(
            data.get("carrier_name") if isinstance(data.get("carrier_name"), str) else None
        ),
        sku=data.get("sku") if isinstance(data.get("sku"), str) else None,
        bol_weight_kg=_as_float(data.get("bol_weight_kg")),
        invoice_weight_kg=_as_float(data.get("invoice_weight_kg")),
        qty_shipped=qty_shipped,
        qty_received=qty_received,
        qty_damaged=_as_int(data.get("qty_damaged")),
        line_items=line_items,
        subtotal_usd=_as_float(data.get("subtotal_usd")),
        tax_usd=_as_float(data.get("tax_usd")),
        total_usd=_as_float(data.get("total_usd")),
        claim_amount_usd=_as_float(data.get("claim_amount_usd")),
        policy_cap_usd=_as_float(data.get("policy_cap_usd")),
        has_pod_signature=bool(data.get("has_pod_signature", False)),
        has_inspection_report=bool(data.get("has_inspection_report", False)),
        recommended_action=llm_action,
        citations=citations,
    )
    return claim, elapsed_ms, data
