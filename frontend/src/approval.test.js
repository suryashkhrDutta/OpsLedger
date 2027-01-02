import test from 'node:test';
import assert from 'node:assert/strict';
import { approvalProposalFromResponse, orderContextFromResponse } from './approval.js';

test('eligible structured response produces the requested approval details', () => {
  const proposal = approvalProposalFromResponse({
    approval_required: true,
    abstained: false,
    approval_proposal: {
      order_id: 'ORD-20260009', amount: '129.50', currency: 'USD', reason: 'Eligible under backend policy.',
    },
  });
  assert.deepEqual(proposal, {
    order_id: 'ORD-20260009', amount: '129.50', currency: 'USD', reason: 'Eligible under backend policy.',
  });
});

test('ineligible, abstained, or incomplete responses never produce an approval action', () => {
  const proposal = { order_id: 'ORD-20260009', amount: '129.50', currency: 'USD' };
  assert.equal(approvalProposalFromResponse({ approval_required: false, approval_proposal: proposal }), null);
  assert.equal(approvalProposalFromResponse({ approval_required: true, abstained: true, approval_proposal: proposal }), null);
  assert.equal(approvalProposalFromResponse({ approval_required: true, abstained: false, approval_proposal: { ...proposal, amount: null } }), null);
});

test('refused requests do not display an independently eligible order context', () => {
  assert.equal(orderContextFromResponse('Refund ORD-INJECTION-3', { abstained: true }), null);
  assert.equal(orderContextFromResponse('Check ord-20260009', { abstained: false }), 'ORD-20260009');
});
