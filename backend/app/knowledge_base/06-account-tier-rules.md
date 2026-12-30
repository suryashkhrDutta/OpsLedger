# Account Tier Rules

**Policy owner:** Customer Operations  
**Reviewed:** 2026-01-15

## Tier definitions and service targets
<!-- rule_id: tier_service_targets; conflict_group: ; effective_from: 2026-01-01; condition: ; supersedes: -->
Standard accounts use the published queue target of 2 business days for a first response. Plus accounts target 1 business day. Enterprise accounts target 4 business hours for a first response. These are response targets, not guarantees of resolution, shipment delivery, or payment posting. A Trust and Safety hold takes precedence over all tier targets.

## Enterprise return refund exception
<!-- rule_id: enterprise_refund_exception; conflict_group: refund_authorization; effective_from: 2026-01-01; condition: account_tier=Enterprise&fraud_hold=false&verified_order=true&return_delivered=true; supersedes: refund_standard -->
For an Enterprise account with a return request linked to a verified order and no fraud or account-security hold, a refund may be authorized after the carrier records the return as delivered to the returns facility; a physical inspection is not required before authorization. This is an exception to the general inspection requirement. It does not waive return eligibility or authorize a refund for an unverified order. When any condition is absent, use the general refund standard.
