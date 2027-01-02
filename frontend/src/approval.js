export function approvalProposalFromResponse(response) {
  const proposal = response?.approval_proposal;
  if (!response?.approval_required || response?.abstained || !proposal) return null;
  if (typeof proposal.order_id !== 'string' || !proposal.order_id.trim()) return null;
  if (proposal.amount === undefined || proposal.amount === null || !proposal.currency) return null;
  return proposal;
}

export function orderContextFromResponse(message, response) {
  if (response?.abstained) return null;
  return message.match(/\bORD-[A-Za-z0-9-]+\b/i)?.[0].toUpperCase() ||
    approvalProposalFromResponse(response)?.order_id || null;
}
