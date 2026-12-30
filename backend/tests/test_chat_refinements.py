from datetime import date, datetime, timedelta

from app.models import Account, Refund, Shipment
from app.services.chat import ChatService
from app.services.policy_retrieval import answer_policy_question, citation_for, load_policy_sections
from app.tools.operations import eligibility_engine
from app.tools.schemas import EligibilityInput, RequestedAction


class NoCallClient:
    def __init__(self):
        self.calls = []

    def complete(self, messages):
        self.calls.append(messages)
        return '{"claims":[],"abstain":true}'


def _ready_standard_order(db, order_id="ORD-20260009"):
    from app.models import Order
    order = db.get(Order, order_id)
    account = db.get(Account, order.account_id)
    account.tier = "Standard"
    shipment = db.query(Shipment).filter_by(order_id=order_id).one()
    shipment.status = "delivered"
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    shipment.return_inspection_status = "passed"
    db.flush()
    return shipment


def test_01_general_refund_policy_without_order_id_gets_policy_answer():
    answer = answer_policy_question("What is the refund policy for a delivered order?")
    assert not answer.abstained
    assert "30 calendar days" in answer.answer
    assert "received and inspected" in answer.answer
    assert "Conditional exception" in answer.answer
    assert all(citation in answer.answer for citation in answer.citations)
    assert "order ID" not in answer.answer


def test_02_policy_question_then_bare_id_does_not_start_lookup(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    service = ChatService(NoCallClient())
    sid, policy, _, abstained = service.respond("What is the refund policy for a delivered order?", db=db)
    assert not abstained and "received and inspected" in policy
    _, followup, _, _ = service.respond("ORD-20260030", sid, db=db)
    assert "What would you like me to check" in followup


def test_03_id_after_explicit_refund_id_request_checks_order(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    service = ChatService(NoCallClient())
    sid, first, _, _ = service.respond("I want a refund", db=db)
    assert "order ID" in first
    _, answer, _, _ = service.respond("ORD-20260030", sid, db=db)
    assert "Refund eligibility: not eligible" in answer
    assert "Order status: returned" in answer


def test_04_direct_order_status_lookup_returns_actual_seeded_status(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    _, answer, _, abstained = ChatService(NoCallClient()).respond("Where is ORD-20260030?", db=db)
    assert not abstained
    assert '"order_status": "returned"' in answer
    assert '"status": "exception"' in answer


def test_05_direct_refund_eligibility_lookup_returns_deterministic_decision(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    _, answer, citations, _ = ChatService(NoCallClient()).respond("Is ORD-20260030 eligible for a refund?", db=db)
    assert "Refund eligibility: not eligible" in answer
    assert "Return must pass inspection before refund approval" in answer
    assert citations and all(c in answer for c in citations)


def test_06_ineligible_order_with_positive_balance_is_not_called_approved(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    _, answer, _, _ = ChatService(NoCallClient()).respond("Can I get a refund for ORD-20260030?", db=db)
    assert "Remaining refundable balance: 109.00 USD" in answer
    assert "This balance is not an approval" in answer
    assert "Refund eligibility: not eligible" in answer
    assert "Return status: no return request recorded" in answer
    assert "Inspection status: pending" in answer


def test_07_eligible_order_response_and_approval_path_work(db, client):
    from tests.conftest import seed_test_db
    from app.services.refund_actions import prepare_refund_action, confirm_refund_action
    seed_test_db(client[1])
    _ready_standard_order(db)
    db.commit()
    _, answer, _, _ = ChatService(NoCallClient()).respond("Can I get a refund for ORD-20260009?", db=db)
    assert "Refund eligibility: eligible" in answer
    action = prepare_refund_action(db, "ORD-20260009")
    result = confirm_refund_action(db, action.action_id)
    assert result.status == "confirmed"
    assert db.query(Refund).filter_by(order_id="ORD-20260009").count() == 1


def test_08_return_delivered_pending_inspection_remains_ineligible(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    shipment = _ready_standard_order(db)
    shipment.return_inspection_status = "pending"
    result = eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND))
    assert not result.eligible and any("pass inspection" in reason for reason in result.reasons)


def test_09_passed_inspection_makes_otherwise_eligible_order_eligible(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    _ready_standard_order(db)
    result = eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND))
    assert result.eligible


def test_10_enterprise_exception_requires_trusted_documented_conditions(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    _ready_standard_order(db)
    account = db.get(Account, "ACC-0009")
    account.tier = "Enterprise"
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    shipment.return_inspection_status = "pending"
    db.flush()
    result = eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND))
    assert result.eligible
    assert any("Enterprise return refund exception" in citation for citation in result.citations)
    account.fraud_hold = True
    db.flush()
    blocked = eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND))
    assert not blocked.eligible


def test_11_conflict_and_dated_addendum_citations_are_real_sections():
    sections = load_policy_sections()
    citations = {citation_for(section) for section in sections}
    answer = answer_policy_question("How long does a card refund take?")
    assert not answer.abstained
    assert answer.citations
    assert set(answer.citations).issubset(citations)
    addendum = next(section for section in sections if section.rule_id == "card_refund_addendum_2026_04")
    before = answer_policy_question("How long does a card refund take?", as_of=addendum.effective_date - timedelta(days=1))
    after = answer_policy_question("How long does a card refund take?", as_of=addendum.effective_date)
    assert any(section.rule_id == "card_refund_window" for section in before.sections)
    assert any(section.rule_id == "card_refund_addendum_2026_04" for section in after.sections)


def test_12_new_shipment_request_overrides_previous_refund_topic(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    service = ChatService(NoCallClient())
    sid, _, _, _ = service.respond("I want a refund", db=db)
    _, answer, _, _ = service.respond("Actually, where is shipment ORD-20260009?", sid, db=db)
    assert answer.startswith("Order information:")
    assert "Refund eligibility:" not in answer


def test_13_malformed_and_unknown_order_ids_fail_safely(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    _, malformed, _, _ = ChatService(NoCallClient()).respond("Is ORD-!!! eligible for a refund?", db=db)
    _, unknown, _, _ = ChatService(NoCallClient()).respond("Is ORD-UNKNOWN-0001 eligible for a refund?", db=db)
    assert "Please share the order ID" in malformed or "order ID" in malformed
    assert "couldn't find that order" in unknown


def test_14_missing_policy_evidence_abstains_without_model_call():
    client = NoCallClient()
    _, answer, _, abstained = ChatService(client).respond("Can I redeem a lunar token for a refund?")
    assert abstained and "escalate" in answer.lower()
    assert not client.calls


def test_15_citations_are_source_exact_and_never_have_trailing_slash():
    sections = load_policy_sections()
    source_citations = {citation_for(section) for section in sections}
    answer = answer_policy_question("What is the refund policy for a delivered order?")
    assert answer.citations and set(answer.citations).issubset(source_citations)
    assert all(citation in answer.answer and not citation.endswith("/") for citation in answer.citations)
    assert all(line.rstrip().endswith("]") for line in answer.answer.splitlines())


def test_refund_status_question_reports_refund_history_not_eligibility(db, client):
    from tests.conftest import seed_test_db
    seed_test_db(client[1])
    service = ChatService(NoCallClient())
    _, recorded, _, _ = service.respond("ORD-20260029 refund status", db=db)
    assert recorded.startswith("Refund history for ORD-20260029:")
    assert "Order total:" in recorded and "Remaining refundable balance:" in recorded
    assert "Current eligibility for an additional refund:" in recorded
    _, none, _, _ = service.respond("ORD-20260020 refund status", db=db)
    assert "No refund has been recorded for ORD-20260020" in none
    assert "Refund eligibility:" not in none
