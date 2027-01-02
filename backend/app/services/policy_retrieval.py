"""Keyword retrieval and deterministic resolution for Markdown policy sections."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Mapping

KNOWLEDGE_BASE_DIR = Path(__file__).resolve().parents[1] / "knowledge_base"
_TOKEN = re.compile(r"[a-z0-9]+", re.IGNORECASE)
_META = re.compile(r"^<!--\s*(.*?)\s*-->$")
_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "can", "do", "does", "for", "from",
    "get", "how", "i", "if", "in", "include", "is", "it", "me", "my", "of", "on", "or", "our",
    "the", "this", "to", "we", "what", "when", "where", "which", "who", "will", "with",
}
_TERM_ALIASES = {
    "refunds": "refund", "refunded": "refund", "refunding": "refund",
    "reimburse": "refund", "reimbursement": "refund", "reimbursements": "refund",
    "returns": "return", "returned": "return", "returning": "return",
    "send": "return", "sent": "return", "sending": "return", "back": "return",
    "long": "window", "time": "window", "timeframe": "window", "deadline": "window",
    "inspect": "inspection", "inspected": "inspection", "inspecting": "inspection",
    "arrive": "delivery", "arrived": "delivery", "arrival": "delivery", "ship": "shipment",
    "shipped": "shipment", "shipping": "shipment", "deliver": "delivery", "delivered": "delivery",
}


def _terms(value: str) -> set[str]:
    """Normalize common support wording without external NLP dependencies."""
    normalized = re.sub(r"\bmoney\s+back\b", "refund", value, flags=re.IGNORECASE)
    result = set()
    for word in _TOKEN.findall(normalized):
        word = word.lower()
        if word in _STOP_WORDS or word in {"have", "item", "should", "after", "put", "get"}:
            continue
        result.add(_TERM_ALIASES.get(word, word))
    return result


@dataclass(frozen=True)
class PolicySection:
    document_name: str
    heading: str
    text: str
    effective_date: date | None = None
    rule_id: str | None = None
    conflict_group: str | None = None
    condition: str | None = None
    supersedes: str | None = None


@dataclass(frozen=True)
class PolicyAnswer:
    answer: str
    abstained: bool
    citations: tuple[str, ...]
    sections: tuple[PolicySection, ...]
    missing_context: tuple[str, ...] = ()


def _parse_metadata(line: str) -> dict[str, str]:
    match = _META.match(line.strip())
    if not match:
        return {}
    values: dict[str, str] = {}
    for pair in match.group(1).split(";"):
        if ":" in pair:
            key, value = pair.split(":", 1)
            values[key.strip()] = value.strip()
    return values


def load_policy_sections(directory: Path = KNOWLEDGE_BASE_DIR) -> list[PolicySection]:
    """Read Markdown heading sections and their small, explicit rule metadata."""
    sections: list[PolicySection] = []
    for path in sorted(directory.glob("*.md")):
        lines = path.read_text(encoding="utf-8").splitlines()
        document_name = next((line[2:].strip() for line in lines if line.startswith("# ")), path.stem)
        heading: str | None = None
        body: list[str] = []
        metadata: dict[str, str] = {}

        def append_section() -> None:
            if heading is None:
                return
            text = "\n".join(line for line in body if not _META.match(line.strip())).strip()
            if not text:
                return
            date_text = metadata.get("effective_from", "")
            sections.append(PolicySection(
                document_name=document_name,
                heading=heading,
                text=text,
                effective_date=date.fromisoformat(date_text) if date_text else None,
                rule_id=metadata.get("rule_id") or None,
                conflict_group=metadata.get("conflict_group") or None,
                condition=metadata.get("condition") or None,
                supersedes=metadata.get("supersedes") or None,
            ))

        for line in lines:
            if line.startswith("## "):
                append_section()
                heading = line[3:].strip()
                body = []
                metadata = {}
            elif heading is not None:
                if _META.match(line.strip()):
                    metadata = _parse_metadata(line)
                else:
                    body.append(line)
        append_section()
    return sections


def retrieve_sections(query: str, *, limit: int = 8, directory: Path = KNOWLEDGE_BASE_DIR) -> list[PolicySection]:
    """Return the best matching policy sections, ranked by keyword overlap."""
    terms = _terms(query)
    if not terms:
        return []
    minimum_score = 1 if len(terms) == 1 else 2
    scored: list[tuple[int, int, PolicySection]] = []
    for index, section in enumerate(load_policy_sections(directory)):
        heading_terms = _terms(section.heading)
        text_terms = _terms(section.text)
        score = 3 * len(terms & heading_terms) + len(terms & text_terms)
        if score >= minimum_score:
            scored.append((score, -index, section))
    if not scored:
        return []
    relevance_floor = max(minimum_score, max(score for score, _, _ in scored) * 0.5)
    scored = [item for item in scored if item[0] >= relevance_floor]
    scored.sort(reverse=True, key=lambda item: (item[0], item[1]))
    return [section for _, _, section in scored[:max(0, limit)]]


def citation_for(section: PolicySection) -> str:
    return f"[{section.document_name} — {section.heading}]"


def _sentences(section: PolicySection) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", section.text) if part.strip()]


def _relevant_statements(question: str, sections: list[PolicySection]) -> list[tuple[str, PolicySection]]:
    terms = _terms(question)
    if not terms:
        return []
    ranked: list[tuple[int, str, PolicySection]] = []
    for section in sections:
        heading_terms = _terms(section.heading)
        for sentence in _sentences(section):
            sentence_terms = _terms(sentence) | heading_terms
            overlap = terms & sentence_terms
            # A statement must match a substantive query term, and multi-term
            # questions need at least two matching terms to avoid topic drift.
            if overlap and (len(terms) == 1 or len(overlap) >= 2):
                ranked.append((len(overlap), sentence, section))
    if not ranked:
        return []
    question_words = {word.lower() for word in _TOKEN.findall(question)}
    if question_words & {"percentage", "percent", "amount", "many"} and not any(
        re.search(r"\b(percent|percentage|amount)\b|\$\d|\d+%", sentence, re.IGNORECASE)
        for _, sentence, _ in ranked
    ):
        return []
    best = max(score for score, _, _ in ranked)
    selected = [(sentence, section) for score, sentence, section in ranked if score == best]
    covered = set().union(*(
        _terms(f"{section.heading} {sentence}")
        for sentence, section in selected
    ))
    if len(terms & covered) / len(terms) < 0.6:
        return []
    return selected


def _evidence_covers_question(question: str, sections: list[PolicySection]) -> bool:
    terms = _terms(question)
    if not terms:
        return False
    evidence_terms: set[str] = set()
    for section in sections:
        evidence_terms.update(_terms(f"{section.document_name} {section.heading} {section.text}"))
    return len(terms & evidence_terms) / len(terms) >= 0.6


def _condition_matches(condition: str | None, context: Mapping[str, str]) -> bool:
    if not condition:
        return True
    requirements = [part.strip() for part in condition.split("&") if part.strip()]
    return bool(requirements) and all(
        "=" in part and context.get(part.split("=", 1)[0].strip()) == part.split("=", 1)[1].strip()
        for part in requirements
    )


def resolve_conflicts(
    sections: list[PolicySection] | tuple[PolicySection, ...],
    *,
    as_of: date | None = None,
    context: Mapping[str, str] | None = None,
) -> list[PolicySection]:
    """Apply dates and explicit, satisfied exceptions to retrieved sections.

    A section that supersedes another can remove it only when the replacement's
    effective date has arrived and all of its conditions are present and true.
    Exception rules are likewise ignored unless their full condition is met.
    """
    today = as_of or date.today()
    facts = context or {}
    active = [section for section in sections if section.effective_date is None or section.effective_date <= today]
    by_rule = {section.rule_id: section for section in active if section.rule_id}
    removed: set[str] = set()
    for section in active:
        if not section.supersedes or not section.rule_id or not _condition_matches(section.condition, facts):
            continue
        target = by_rule.get(section.supersedes)
        if target and target.conflict_group == section.conflict_group:
            removed.add(target.rule_id or "")
    return [
        section for section in active
        if section.rule_id not in removed and _condition_matches(section.condition, facts)
    ]


def _infer_context(question: str) -> dict[str, str]:
    words = _terms(question)
    facts: dict[str, str] = {}
    if words & {"card", "credit", "debit"}:
        facts["payment_method"] = "card"
    elif words & {"paypal", "wallet", "bank", "transfer", "noncard"}:
        facts["payment_method"] = "noncard"
    if "enterprise" in words:
        facts["account_tier"] = "Enterprise"
    elif "plus" in words:
        facts["account_tier"] = "Plus"
    elif "standard" in words:
        facts["account_tier"] = "Standard"
    if "remote" in words:
        facts["destination_zone"] = "remote"
    return facts


def answer_policy_question(
    question: str,
    *,
    as_of: date | None = None,
    context: Mapping[str, str] | None = None,
    verified_context: Mapping[str, str] | None = None,
    limit: int = 8,
    directory: Path = KNOWLEDGE_BASE_DIR,
) -> PolicyAnswer:
    if _is_general_refund_policy_question(question):
        return _answer_general_refund_policy(as_of=as_of, directory=directory)
    retrieved = retrieve_sections(question, limit=limit, directory=directory)
    # Request context is intentionally untrusted. Only facts supplied by an
    # internal caller can activate policy exceptions.
    inferred = _infer_context(question)
    trusted_facts = dict(verified_context or {})
    trusted_facts.update({key: value for key, value in inferred.items() if key in {"payment_method", "destination_zone"}})
    resolved = resolve_conflicts(retrieved, as_of=as_of, context=trusted_facts)
    enterprise_question = "enterprise" in {word.lower() for word in _TOKEN.findall(question)} and "refund" in {word.lower() for word in _TOKEN.findall(question)}
    required_enterprise_context = {"account_tier", "fraud_hold", "verified_order", "return_delivered"}
    missing = tuple(sorted(required_enterprise_context - trusted_facts.keys())) if enterprise_question else ()
    statements = _relevant_statements(question, resolved)
    if missing:
        missing_names = ", ".join(missing)
        return PolicyAnswer(
            answer=f"I can't determine whether the Enterprise exception applies because verified context is missing: {missing_names}. Please escalate to Customer Operations for verification.",
            abstained=True,
            citations=(),
            sections=(),
            missing_context=missing,
        )
    if not resolved or not statements:
        return PolicyAnswer(
            answer="I don't know based on the available policy documents. Please escalate this question to Customer Operations for review.",
            abstained=True,
            citations=(),
            sections=(),
        )
    citations = tuple(dict.fromkeys(citation_for(section) for _, section in statements))
    answer = "\n".join(f"{sentence} {citation_for(section)}" for sentence, section in statements)
    used_sections = tuple(dict.fromkeys(section for _, section in statements))
    return PolicyAnswer(answer=answer, abstained=False, citations=citations, sections=used_sections)


def _is_general_refund_policy_question(question: str) -> bool:
    words = {word.lower() for word in _TOKEN.findall(question)}
    if not words.intersection({"refund", "refunds"}):
        return False
    if re.search(r"\bORD-[A-Za-z0-9-]+\b|\b(my|this|that)\s+order\b", question, re.I):
        return False
    if re.search(r"\b(percentage|percent|amount|guaranteed|exactly|how much)\b", question, re.I):
        return False
    return bool(words.intersection({"policy", "policies", "rules", "requirements", "eligibility", "criteria"}))


def _answer_general_refund_policy(*, as_of: date | None, directory: Path) -> PolicyAnswer:
    """Render the general rule and explicitly conditional exception from source sections."""
    today = as_of or date.today()
    by_rule = {section.rule_id: section for section in load_policy_sections(directory) if section.rule_id}
    general = by_rule.get("refund_standard")
    return_window = by_rule.get("standard_return_window")
    enterprise = by_rule.get("enterprise_refund_exception")
    required = [general, return_window, enterprise]
    if any(section is None or (section.effective_date and section.effective_date > today) for section in required):
        return PolicyAnswer(
            answer="I don't know based on the available policy documents. Please escalate this question to Customer Operations for review.",
            abstained=True, citations=(), sections=(),
        )

    sources = [general, return_window, enterprise]
    statements: list[tuple[str, PolicySection]] = []
    # Cite source sentences verbatim so this overview cannot add policy numbers or requirements.
    for section in (general, return_window):
        statements.extend((sentence, section) for sentence in _sentences(section))
    statements.extend((sentence, enterprise) for sentence in _sentences(enterprise))
    citations = tuple(dict.fromkeys(citation_for(section) for _, section in statements))
    rendered = []
    for sentence, section in statements:
        prefix = "Conditional exception: " if section is enterprise else ""
        rendered.append(f"{prefix}{sentence} {citation_for(section)}")
    return PolicyAnswer(
        answer="\n".join(rendered), abstained=False, citations=citations,
        sections=tuple(sources),
    )
