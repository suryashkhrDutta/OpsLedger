from datetime import date

from app.services.policy_retrieval import (
    answer_policy_question,
    citation_for,
    load_policy_sections,
    resolve_conflicts,
    retrieve_sections,
)


def test_retrieves_relevant_policy_sections():
    sections = retrieve_sections("remote zone delivery estimate")
    assert sections
    assert sections[0].document_name == "Regional Exceptions"
    assert sections[0].heading == "Remote-zone delivery estimate"
    assert "5–8 business days" in sections[0].text
    assert sections[0].effective_date == date(2026, 1, 1)


def test_paraphrased_return_window_question_retrieves_return_eligibility():
    answer = answer_policy_question("How long do I have to send an item back?")
    assert answer.abstained is False
    assert any(section.document_name == "Return Eligibility" for section in answer.sections)
    assert all(citation_for(section) in answer.answer for section in answer.sections)


def test_paraphrased_money_back_question_retrieves_card_refund_timing():
    answer = answer_policy_question("How long does a card take to put money back?")
    assert answer.abstained is False
    assert any(section.document_name == "Refund Processing" for section in answer.sections)


def test_citation_format_includes_document_and_heading():
    section = retrieve_sections("refund destination")[0]
    assert citation_for(section) == "[Refund Policy — Refund destination]"
    answer = answer_policy_question("refund destination")
    assert answer.citations[0] in answer.answer


def test_remote_zone_exception_only_applies_when_condition_is_met():
    sections = retrieve_sections("standard remote zone delivery estimate", limit=8)
    without_remote_fact = resolve_conflicts(sections, as_of=date(2026, 3, 1), context={})
    remote = resolve_conflicts(sections, as_of=date(2026, 3, 1), context={"destination_zone": "remote"})
    assert any(section.rule_id == "standard_delivery_estimate" for section in without_remote_fact)
    assert not any(section.rule_id == "standard_delivery_estimate" for section in remote)
    assert any(section.rule_id == "remote_zone_delivery" for section in remote)


def test_enterprise_refund_exception_requires_all_documented_conditions():
    sections = retrieve_sections("Enterprise refund inspection before approval", limit=8)
    partial = resolve_conflicts(sections, context={"account_tier": "Enterprise"})
    satisfied = resolve_conflicts(sections, context={
        "account_tier": "Enterprise",
        "fraud_hold": "false",
        "verified_order": "true",
        "return_delivered": "true",
    })
    assert any(section.rule_id == "refund_standard" for section in partial)
    assert not any(section.rule_id == "refund_standard" for section in satisfied)
    assert any(section.rule_id == "enterprise_refund_exception" for section in satisfied)


def test_dated_addendum_partially_replaces_card_sla_from_effective_date():
    sections = retrieve_sections("card refund processing window", limit=8)
    before = resolve_conflicts(sections, as_of=date(2026, 3, 31), context={"payment_method": "card"})
    after = resolve_conflicts(sections, as_of=date(2026, 4, 1), context={"payment_method": "card"})
    before_card_rule = next(section for section in before if section.rule_id == "card_refund_window")
    assert "3–5 business days" in before_card_rule.text
    assert any(section.rule_id == "card_refund_window" for section in after) is False
    addendum = next(section for section in after if section.rule_id == "card_refund_addendum_2026_04")
    assert "5–7 business days" in addendum.text
    assert addendum.effective_date == date(2026, 4, 1)
    noncard = resolve_conflicts(sections, as_of=date(2026, 5, 1), context={"payment_method": "noncard"})
    assert any(section.rule_id == "noncard_refund_window" for section in noncard)
    assert not any(section.rule_id == "card_refund_addendum_2026_04" for section in noncard)


def test_card_answer_does_not_include_non_card_refund_rule():
    answer = answer_policy_question("What is the card refund processing window?", as_of=date(2026, 4, 1))
    rule_ids = {section.rule_id for section in answer.sections}
    assert "card_refund_addendum_2026_04" in rule_ids
    assert "noncard_refund_window" not in rule_ids
    assert "card_refund_window" not in rule_ids
    assert "Warranty" not in answer.answer
    assert "Return Eligibility" not in answer.answer


def test_each_returned_statement_has_its_own_document_and_section_citation():
    answer = answer_policy_question("What is the remote zone delivery estimate?")
    assert answer.abstained is False
    lines = answer.answer.splitlines()
    assert lines
    assert all(line.endswith("]") and "[Regional Exceptions — Remote-zone delivery estimate]" in line for line in lines)


def test_unsupported_numerical_claim_abstains():
    answer = answer_policy_question("What refund percentage is guaranteed?")
    assert answer.abstained is True
    assert not answer.citations


def test_keyword_overlap_without_supporting_claim_abstains():
    answer = answer_policy_question("Does the delivery policy guarantee an astrology prediction?")
    assert answer.abstained is True


def test_enterprise_question_names_missing_verified_context():
    answer = answer_policy_question("Can Enterprise get a refund before inspection?")
    assert answer.abstained is True
    assert {"account_tier", "fraud_hold", "verified_order", "return_delivered"}.issubset(answer.missing_context)
    assert "verified context is missing" in answer.answer


def test_customer_context_assertions_do_not_activate_enterprise_exception():
    answer = answer_policy_question(
        "Can Enterprise get a refund before inspection?",
        context={"account_tier": "Enterprise", "fraud_hold": "false", "verified_order": "true", "return_delivered": "true"},
    )
    assert answer.abstained is True
    assert "enterprise_refund_exception" not in {section.rule_id for section in answer.sections}


def test_enterprise_exception_uses_only_trusted_internal_context():
    answer = answer_policy_question(
        "Can Enterprise get a refund before inspection?",
        verified_context={"account_tier": "Enterprise", "fraud_hold": "false", "verified_order": "true", "return_delivered": "true"},
    )
    assert answer.abstained is False
    assert "enterprise_refund_exception" in {section.rule_id for section in answer.sections}
    assert all(citation_for(section) in answer.answer for section in answer.sections)


def test_unanswerable_question_abstains_and_recommends_escalation():
    answer = answer_policy_question("Can I pay with moon tokens on a lunar holiday?")
    assert answer.abstained is True
    assert not answer.citations
    assert "I don't know" in answer.answer
    assert "escalate" in answer.answer.lower()


def test_partially_matching_but_unsupported_question_abstains():
    answer = answer_policy_question("Does regional delivery include astrology predictions?")
    assert answer.abstained is True
    assert "I don't know" in answer.answer


def test_exactly_ten_markdown_policy_documents_exist():
    from app.services.policy_retrieval import KNOWLEDGE_BASE_DIR

    assert len(list(KNOWLEDGE_BASE_DIR.glob("*.md"))) == 10
    assert len(load_policy_sections()) >= 10


def test_policy_answer_api_returns_cited_evidence(client):
    response = client[0].post("/api/policies/answer", json={"question": "remote zone delivery estimate"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["abstained"] is False
    assert payload["citations"]
    assert payload["sections"][0]["document_name"] == "Regional Exceptions"
    assert payload["sections"][0]["heading"] == "Remote-zone delivery estimate"
