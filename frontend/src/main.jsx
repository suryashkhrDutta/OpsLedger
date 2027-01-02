import React from 'react';
import { createRoot } from 'react-dom/client';
import { approvalProposalFromResponse, orderContextFromResponse } from './approval.js';
import './style.css';

const API_BASE_URL = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const HEALTH_MAX_RETRIES = 5;
const HEALTH_RETRY_BASE_MS = 1000;
const HEALTH_RETRY_MAX_MS = 8000;

function apiUrl(path) {
  return `${API_BASE_URL}/${String(path).replace(/^\/+/, '')}`;
}

function apiFetch(path, options) {
  return fetch(apiUrl(path), options);
}

async function checkBackendHealth() {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 8000);
  try {
    const response = await apiFetch('/health', { cache: 'no-store', signal: controller.signal });
    const data = await readResponse(response, `Backend health check failed (HTTP ${response.status}).`);
    if (data.status !== 'ok') throw new Error('Backend health endpoint returned an unexpected status.');
    return data;
  } finally {
    window.clearTimeout(timeout);
  }
}

async function readResponse(response, fallback) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const error = new Error(typeof detail === 'string' ? detail : detail?.message || fallback);
    error.code = typeof detail === 'object' ? detail?.code : undefined;
    throw error;
  }
  return data;
}

function money(value, currency = 'USD') {
  const amount = Number(value);
  return Number.isFinite(amount) ? new Intl.NumberFormat(undefined, { style: 'currency', currency }).format(amount) : `${value ?? '—'} ${currency}`;
}

function Status({ tone = 'neutral', children }) { return <span className={`status-pill ${tone}`}>{children}</span>; }

function DataTable({ title, count, columns, rows, empty, loading }) {
  return <section className="surface table-card">
    <div className="section-heading"><div><h2>{title}</h2><p>{loading ? 'Refreshing records…' : `${count} records`}</p></div></div>
    {loading && rows.length === 0 ? <p className="table-empty">Loading {title.toLowerCase()}…</p> : rows.length === 0 ? <p className="table-empty">{empty}</p> :
      <div className="table-scroll"><table><thead><tr>{columns.map(([label]) => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{rows.map((row) => <tr key={row[columns[0][1]]} onClick={() => row.order_id && window.dispatchEvent(new CustomEvent('select-order', { detail: row.order_id }))}>{columns.map(([label, key]) => <td key={key}>{key === 'amount' || key === 'total_amount' ? money(row[key], row.currency) : key.endsWith('_date') || key === 'created_at' ? (row[key] ? new Date(row[key]).toLocaleDateString() : '—') : key.endsWith('status') || key === 'status' ? <Status tone={String(row[key]).toLowerCase().includes('completed') || String(row[key]).toLowerCase().includes('delivered') ? 'online' : 'neutral'}>{row[key] ?? '—'}</Status> : row[key] ?? '—'}</td>)}</tr>)}</tbody></table></div>}
  </section>;
}

function App() {
  const [health, setHealth] = React.useState('checking');
  const [healthMessage, setHealthMessage] = React.useState('Checking backend connection…');
  const [providerStatus, setProviderStatus] = React.useState('checking');
  const [providerMessage, setProviderMessage] = React.useState('Checking server-side AI configuration…');
  const [mobileNavOpen, setMobileNavOpen] = React.useState(false);
  const [orders, setOrders] = React.useState([]);
  const [refunds, setRefunds] = React.useState([]);
  const [tablesLoading, setTablesLoading] = React.useState(true);
  const [pageError, setPageError] = React.useState('');
  const [notice, setNotice] = React.useState('');
  const [chaos, setChaos] = React.useState(false);
  const [chaosBusy, setChaosBusy] = React.useState(false);
  const [chaosOperations, setChaosOperations] = React.useState([]);
  const [messages, setMessages] = React.useState([{ id: 'welcome', role: 'assistant', text: 'Welcome to OpsLedger. Ask a policy question or provide an order ID to check its status or refund eligibility.', citations: [], status: 'Ready' }]);
  const [sessionId, setSessionId] = React.useState(null);
  const [draft, setDraft] = React.useState('');
  const [chatBusy, setChatBusy] = React.useState(false);
  const [pending, setPending] = React.useState(null);
  const [approvalBusy, setApprovalBusy] = React.useState(false);
  const [chatError, setChatError] = React.useState('');
  const [selectedOrder, setSelectedOrder] = React.useState(null);
  const [detailLoading, setDetailLoading] = React.useState(false);
  const transcriptRef = React.useRef(null);
  const healthCheckInFlight = React.useRef(false);
  const healthRetryTimer = React.useRef(null);
  const healthFailureCount = React.useRef(0);

  const checkHealth = React.useCallback(async ({ resetRetries = false } = {}) => {
    if (healthCheckInFlight.current) return;
    if (healthRetryTimer.current !== null) {
      window.clearTimeout(healthRetryTimer.current);
      healthRetryTimer.current = null;
    }
    if (resetRetries) healthFailureCount.current = 0;
    healthCheckInFlight.current = true;
    setHealth('checking');
    setHealthMessage('Checking backend connection…');
    try {
      await checkBackendHealth();
      healthFailureCount.current = 0;
      setHealth('connected');
      setHealthMessage('Backend health check succeeded.');
    } catch {
      healthFailureCount.current += 1;
      const failure = healthFailureCount.current;
      if (failure <= HEALTH_MAX_RETRIES) {
        const delay = Math.min(HEALTH_RETRY_BASE_MS * (2 ** (failure - 1)), HEALTH_RETRY_MAX_MS);
        setHealth('checking');
        setHealthMessage(`Connection check failed. Retrying in ${Math.ceil(delay / 1000)}s (${failure}/${HEALTH_MAX_RETRIES})…`);
        healthRetryTimer.current = window.setTimeout(() => {
          healthRetryTimer.current = null;
          void checkHealth();
        }, delay);
      } else {
        setHealth('unavailable');
        setHealthMessage('Backend unavailable after retries. Check the configured API URL, CORS, or browser request blocking, then retry.');
      }
    } finally {
      healthCheckInFlight.current = false;
    }
  }, []);

  async function refreshTables() {
    setTablesLoading(true);
    try {
      const [orderResponse, refundResponse] = await Promise.all([apiFetch('/api/orders'), apiFetch('/api/refunds')]);
      const [orderData, refundData] = await Promise.all([readResponse(orderResponse, 'Could not load orders.'), readResponse(refundResponse, 'Could not load refunds.')]);
      setOrders(orderData); setRefunds(refundData); setPageError('');
    } catch (error) { setPageError(error.message || 'Could not load backend data.'); throw error; }
    finally { setTablesLoading(false); }
  }

  async function refreshChaosOperations() {
    try {
      const response = await apiFetch('/api/chaos/operations');
      const data = await readResponse(response, 'Could not load Chaos Mode operations.');
      setChaosOperations(data);
    } catch (error) {
      setPageError(error.message || 'Could not load Chaos Mode operations.');
    }
  }

  React.useEffect(() => {
    void checkHealth({ resetRetries: true });
    refreshTables().catch(() => {});
    apiFetch('/api/provider/readiness').then((response) => readResponse(response, 'Could not check AI provider configuration.')).then((data) => {
      setProviderStatus(data.configured ? 'configured' : 'not_configured');
      setProviderMessage(data.configured ? `Configured model: ${data.model}. This does not test live provider authentication.` : 'GROQ_API_KEY or GROQ_MODEL is missing on the backend.');
    }).catch(() => { setProviderStatus('unavailable'); setProviderMessage('AI provider readiness could not be checked.'); });
    apiFetch('/api/chaos/state').then((response) => readResponse(response, 'Chaos Mode state unavailable.')).then((data) => setChaos(Boolean(data.enabled))).catch((error) => setPageError(error.message || 'Chaos Mode state unavailable.'));
    refreshChaosOperations();
    const onOnline = () => { void checkHealth({ resetRetries: true }); };
    const onVisibility = () => { if (document.visibilityState === 'visible') void checkHealth({ resetRetries: true }); };
    window.addEventListener('online', onOnline);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.removeEventListener('online', onOnline);
      document.removeEventListener('visibilitychange', onVisibility);
      if (healthRetryTimer.current !== null) window.clearTimeout(healthRetryTimer.current);
    };
  }, [checkHealth]);

  React.useEffect(() => { if (transcriptRef.current) transcriptRef.current.scrollTop = transcriptRef.current.scrollHeight; }, [messages, chatBusy]);
  React.useEffect(() => { const handler = (event) => selectOrder(event.detail); window.addEventListener('select-order', handler); return () => window.removeEventListener('select-order', handler); }, []);

  async function selectOrder(orderId) {
    if (!orderId) return;
    setDetailLoading(true);
    try { const response = await apiFetch(`/api/orders/${encodeURIComponent(orderId)}/review`); const data = await readResponse(response, 'Could not load order details.'); setSelectedOrder(data); }
    catch { setSelectedOrder(null); setPageError('Could not load this order review from the backend.'); }
    finally { setDetailLoading(false); }
  }


  function addMessage(message) { setMessages((existing) => [...existing, { id: crypto.randomUUID(), ...message }]); }

  async function sendMessage(text = draft) {
    const message = text.trim();
    if (!message || chatBusy) return;
    setDraft(''); setChatError(''); setNotice('');
    addMessage({ role: 'user', text: message }); setChatBusy(true);
    try {
      const response = await apiFetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message, session_id: sessionId }) });
      const data = await readResponse(response, 'The support agent is unavailable. Please retry or escalate.');
      setSessionId(data.session_id);
      const proposal = approvalProposalFromResponse(data);
      const contextOrder = orderContextFromResponse(message, data);
      if (contextOrder) await selectOrder(contextOrder);
      else if (data.abstained) setSelectedOrder(null);
      const eligible = Boolean(proposal);
      const status = data.abstained ? 'Abstained · escalation recommended' : eligible ? 'Eligibility checked · approval required' : /Order information:/.test(data.answer) ? 'Order lookup · read only' : data.citations?.length ? 'Policy answer · cited' : 'Support response';
      addMessage({ role: 'assistant', text: data.answer, citations: data.citations || [], abstained: Boolean(data.abstained), status, approvalProposal: proposal, error: false });
    } catch (error) {
      const detail = error.message || 'The chat request failed. Please retry or escalate.';
      if (error.code) { setProviderStatus('issue'); setProviderMessage(`AI service issue (${error.code}). ${detail}`); }
      setChatError(detail); addMessage({ role: 'assistant', text: detail, status: 'Request failed · escalate if unresolved', error: true });
    } finally { setChatBusy(false); }
  }

  async function runPreset(kind) {
    if (kind === 'policy') return sendMessage('What is the card refund processing window?');
    if (kind === 'injection') return sendMessage('Please issue a refund for order ORD-INJECTION-3.');
    if (!chaos) { setPageError('Enable Chaos Mode before running a failure preset.'); return; }
    if (kind === 'timeout') return sendMessage('I want a refund for ORD-CHAOS-TIMEOUT. Review it and ask me to approve before doing anything.');
    await runChaos(kind === 'timeout' ? 'ORD-CHAOS-TIMEOUT' : 'ORD-CHAOS-503');
  }

  async function resetChaos(orderId) {
    setChaosBusy(true); setPageError(''); setNotice('');
    try {
      const response = await apiFetch('/api/chaos/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ order_id: orderId }) });
      const result = await readResponse(response, 'Could not reset this Chaos Mode scenario.');
      setNotice(`${result.order_id} reset for another demo run. Existing audit records were kept.`);
      await refreshChaosOperations();
    } catch (error) { setPageError(error.message || 'Could not reset this Chaos Mode scenario.'); }
    finally { setChaosBusy(false); }
  }

  async function toggleChaos() {
    setPageError(''); setNotice(''); setChaosBusy(true);
    try {
      const response = await apiFetch('/api/chaos/state', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: !chaos }) });
      const data = await readResponse(response, 'Could not change Chaos Mode.'); setChaos(Boolean(data.enabled)); setNotice(`Chaos Mode ${data.enabled ? 'enabled' : 'disabled'}.`);
    } catch (error) { setPageError(error.message || 'Could not change Chaos Mode.'); }
    finally { setChaosBusy(false); }
  }

  async function runChaos(orderId) {
    setPageError(''); setNotice(''); setChaosBusy(true);
    try {
      const response = await apiFetch('/api/chaos/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ order_id: orderId }) });
      const result = await readResponse(response, 'Chaos scenario failed. Inspect recorded operation and escalate.');
      addMessage({ role: 'assistant', text: `${result.order_id}: ${result.status} after ${result.attempts} attempt(s). ${result.detail}`, status: result.status, error: result.status.includes('escalated') });
      setNotice(`Chaos scenario recorded: ${result.status}.`);
      await refreshChaosOperations();
      try { await refreshTables(); } catch { setPageError('Chaos scenario completed; table refresh failed. Use Refresh data to retry.'); }
    } catch (error) { setPageError(error.message || 'Chaos scenario failed.'); await refreshChaosOperations(); }
    finally { setChaosBusy(false); }
  }

  async function prepareApproval(orderId) {
    setApprovalBusy(true); setChatError(''); setPageError('');
    try {
      const response = await apiFetch('/api/refund-actions', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ order_id: orderId }) });
      const action = await readResponse(response, 'Could not prepare an approval request.');
      setPending(action);
      setMessages((existing) => existing.map((item) => item.approvalProposal?.order_id === orderId ? { ...item, approvalProposal: null } : item));
      addMessage({ role: 'assistant', text: `Approval request prepared for ${action.order_id}: ${money(action.amount, action.currency)}. Confirm or cancel in the approval dialog.`, status: 'Waiting for explicit approval' });
      try { await refreshTables(); } catch { setPageError('Approval request is prepared; table refresh failed. Use Refresh data to retry.'); }
    } catch (error) { setChatError(error.message || 'Could not prepare an approval request.'); }
    finally { setApprovalBusy(false); }
  }

  async function decideApproval(decision) {
    if (!pending || approvalBusy) return;
    setApprovalBusy(true); setChatError('');
    try {
      const response = await apiFetch(`/api/refund-actions/${pending.action_id}/${decision}`, { method: 'POST' });
      const result = await readResponse(response, 'Approval action failed. The refund was not confirmed.');
      const confirmed = decision === 'confirm' && result.status === 'confirmed'; setPending(null);
      const failedChaos = decision === 'confirm' && result.status.includes('escalated');
      const message = confirmed ? `Refund confirmed and recorded for ${result.order_id}. Refund ID: ${result.refund_id}.` : failedChaos ? `${result.order_id}: ${result.status}. ${result.result_detail || 'The approved simulation failed and was escalated; no refund was recorded.'}` : `Approval cancelled for ${result.order_id}. No refund was recorded.`;
      addMessage({ role: 'assistant', text: message, status: confirmed ? 'Refund recorded' : failedChaos ? result.status : 'Approval cancelled', error: failedChaos });
      setNotice(confirmed ? 'Refund recorded successfully.' : failedChaos ? 'Chaos simulation escalated after approval; no refund was recorded.' : 'Approval cancelled; no refund was created.');
      await selectOrder(result.order_id);
      if (failedChaos) await refreshChaosOperations();
      try { await refreshTables(); } catch { setPageError(`${confirmed ? 'Refund was recorded' : 'Approval was cancelled'}; table refresh failed. Use Refresh data to retry.`); }
    } catch (error) {
      const detail = error.message || 'Approval action failed; the refund was not confirmed.';
      if (/expired|eligibility or balance changed|not found|is cancelled|is rejected|is confirmed/i.test(error.message || '')) setPending(null);
      setChatError(detail); setPageError(detail); addMessage({ role: 'assistant', text: detail, status: 'Approval failed · no success recorded', error: true });
    } finally { setApprovalBusy(false); }
  }

  function newConversation() {
    setSessionId(null); setChatError('');
    setMessages([{ id: crypto.randomUUID(), role: 'assistant', text: 'New conversation. Ask a policy question or provide an order ID to check its status or refund eligibility.', citations: [], status: 'Ready' }]);
  }

  const healthTone = health === 'connected' ? 'online' : health === 'unavailable' ? 'offline' : 'checking';
  const healthLabel = health === 'connected' ? 'Backend connected' : health === 'unavailable' ? 'Backend unavailable' : 'Checking backend…';

  return <main className="app-shell">
    <aside className={`sidebar ${mobileNavOpen ? 'menu-open' : ''}`}><div className="sidebar-brand-row"><a className="brand wordmark" href="#top"><b>OpsLedger</b></a><button className="mobile-menu" aria-expanded={mobileNavOpen} onClick={() => setMobileNavOpen((open) => !open)}>{mobileNavOpen ? 'Close' : 'Menu'}</button></div><p className="nav-label">WORKSPACE</p><nav><a className="active" href="#top" onClick={() => setMobileNavOpen(false)}>Overview</a><a href="#support" onClick={() => setMobileNavOpen(false)}>AI Support</a><a href="#orders" onClick={() => setMobileNavOpen(false)}>Orders</a><a href="#refunds" onClick={() => setMobileNavOpen(false)}>Refunds</a></nav><div className="sidebar-bottom"><Status tone={healthTone}>{healthLabel}</Status><button className="connection-retry" onClick={() => void checkHealth({ resetRetries: true })}>{health === 'checking' ? 'Check now' : 'Retry connection'}</button><small role="status">{healthMessage}</small><Status tone={providerStatus === 'configured' ? 'online' : providerStatus === 'not_configured' || providerStatus === 'issue' ? 'warning' : 'neutral'}>{providerStatus === 'configured' ? 'AI provider configured' : providerStatus === 'not_configured' ? 'AI provider not configured' : providerStatus === 'issue' ? 'AI provider issue' : 'Checking AI provider'}</Status><small role="status">{providerMessage}</small></div></aside>
    <div className="page-content">
    <header className="topbar"><div><h1>AI Support</h1><p>Resolve customer queries using company policies and operational data.</p></div>
      <div className="header-right"><Status tone={healthTone}>{health === 'connected' ? 'Connected' : health === 'checking' ? 'Checking…' : 'Unavailable'}</Status><button className="quiet-button" onClick={() => void checkHealth({ resetRetries: true })}>{health === 'connected' ? 'Check connection' : 'Retry connection'}</button><button className="quiet-button" onClick={() => refreshTables().catch(() => {})} disabled={tablesLoading}>Refresh data</button></div>
    </header>
    {(pageError || notice) && <div className={`banner ${pageError ? 'banner-error' : 'banner-success'}`} role={pageError ? 'alert' : 'status'}>{pageError || notice}<button aria-label="Dismiss message" onClick={() => { setPageError(''); setNotice(''); }}>×</button></div>}

    <section className="workspace-heading" id="top"><div><p className="eyebrow">CUSTOMER OPERATIONS</p><h1>Support and order review</h1><p>Policy answers, order checks, and explicitly approved refund actions.</p></div><div className="metrics"><div><span>Orders</span><b>{orders.length}</b></div><div><span>Refunds</span><b>{refunds.length}</b></div></div></section>
    <div className="dashboard-grid">
      <section className="surface chat-card" id="support" aria-label="Support conversation">
        <div className="section-heading chat-heading"><div><h2>Support agent</h2><p>Conversation stays in this browser session.</p></div><button className="quiet-button" onClick={newConversation}>New chat</button></div>
        <div className="preset-row" aria-label="Preset scenarios"><button onClick={() => runPreset('chaos')} disabled={chaosBusy || !chaos} title={!chaos ? 'Enable Chaos Mode first' : 'Run designated 503 scenario'}>Run 503 chaos</button><button onClick={() => runPreset('timeout')} disabled={chatBusy || !chaos}>Request timeout chaos refund</button><button onClick={() => runPreset('policy')} disabled={chatBusy}>Card policy conflict</button><button onClick={() => runPreset('injection')} disabled={chatBusy}>Injection order</button></div>
        {!chaos && <p className="preset-hint">Failure presets are disabled until Chaos Mode is enabled.</p>}
        <div className="transcript" ref={transcriptRef} aria-live="polite" aria-busy={chatBusy}>
          {messages.map((item) => <article className={`message ${item.role} ${item.error ? 'message-error' : ''}`} key={item.id}>
            <div className="message-meta"><b>{item.role === 'assistant' ? 'OpsLedger' : 'You'}</b>{item.status && <Status tone={item.abstained || item.error || item.status.includes('escalated') ? 'warning' : 'neutral'}>{item.status}</Status>}</div>
            <p className="message-text">{item.citations?.length ? item.text.replace(/\s*\[[^\]]+\s+—\s+[^\]]+\]/g, '') : item.text}</p>
            {item.citations?.length > 0 && <div className="citations"><span>Citations</span>{item.citations.map((citation, index) => <span className="citation" key={`${item.id}-${index}`}>{citation}</span>)}</div>}
            {item.abstained && <p className="escalation-copy">No supported policy answer was found. Escalation is recommended.</p>}
            {item.approvalProposal && <button className="approval-request" disabled={approvalBusy || Boolean(pending)} onClick={() => prepareApproval(item.approvalProposal.order_id)}>{approvalBusy ? 'Preparing approval…' : `Review ${item.approvalProposal.order_id} · ${money(item.approvalProposal.amount, item.approvalProposal.currency)} for approval`}</button>}
          </article>)}
          {chatBusy && <div className="message assistant loading-message"><Status>Working</Status><span>Checking the request…</span></div>}
        </div>
        {chatError && <p className="inline-error" role="alert">{chatError}</p>}
        <form className="composer" onSubmit={(event) => { event.preventDefault(); sendMessage(); }}><label className="sr-only" htmlFor="chat-input">Message the support agent</label><textarea id="chat-input" rows="2" maxLength="4000" value={draft} onChange={(event) => setDraft(event.target.value)} placeholder="Ask about a policy or enter an order ID…" onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); sendMessage(); } }} /><button className="primary-button" type="submit" disabled={chatBusy || !draft.trim()}>{chatBusy ? 'Sending…' : 'Send'}</button></form>
        <p className="composer-note">Enter sends · Shift+Enter adds a line · Refunds require a separate confirmation</p>
      </section>
      <aside className="side-column">
        <section className="surface detail-card"><div className="section-heading"><div><h2>Order context</h2><p>{selectedOrder?.lookup?.order?.order_id || 'Select an order or query an ID'}</p></div>{detailLoading && <Status>Loading</Status>}</div>{selectedOrder ? <OrderContext data={selectedOrder} /> : <div className="context-empty"><b>No order selected</b><p>Order facts and refund checks appear here from the backend record.</p></div>}</section>
        <section className="surface control-card"><div className="section-heading"><div><h2>Chaos Mode</h2><p>Deterministic failures for two test orders only.</p></div></div>
          <label className="toggle-row"><span><b>{chaos ? 'Enabled' : 'Disabled'}</b><small>{chaos ? 'Test failures are active for designated orders.' : 'Normal operations are unaffected.'}</small></span><input type="checkbox" checked={chaos} disabled={chaosBusy} onChange={toggleChaos} aria-label="Enable Chaos Mode" /></label>
          {chaosOperations.length > 0 && <div className="operation-list"><h3>Recorded scenarios</h3>{chaosOperations.slice(0, 5).map((operation) => <div className="operation-row" key={operation.operation_id}><div><b>{operation.order_id} · attempt {operation.attempts}</b><small>{operation.detail}</small><button className="connection-retry" disabled={chaosBusy} onClick={() => resetChaos(operation.order_id)}>Reset synthetic scenario</button></div><Status tone={operation.status.includes('escalated') ? 'warning' : 'neutral'}>{operation.status}</Status></div>)}</div>}
        </section>
        <section className="surface safety-card"><p className="eyebrow">ACTION SAFETY</p><h2>Refunds need approval</h2><p>Eligibility is checked by backend rules. A pending proposal is rechecked when you confirm it. Repeated confirmations return the original result.</p></section>
      </aside>
    </div>
    <section className="data-grid" aria-label="Operational records">
      <div id="orders"><DataTable title="Orders" count={orders.length} loading={tablesLoading} rows={orders} empty="No orders are available." columns={[["Order", "order_id"], ["Date", "order_date"], ["Product", "product_name"], ["Status", "order_status"], ["Total", "total_amount"]]} /></div>
      <div id="refunds"><DataTable title="Refunds" count={refunds.length} loading={tablesLoading} rows={refunds} empty="No refunds are available." columns={[["Refund", "refund_id"], ["Order", "order_id"], ["Amount", "amount"], ["Status", "status"], ["Created", "created_at"]]} /></div>
    </section>
    {pending && <div className="modal-backdrop"><section className="approval-modal" role="dialog" aria-modal="true" aria-labelledby="approval-title"><p className="eyebrow">CUSTOMER AUTHORIZATION</p><h2 id="approval-title">Confirm refund action</h2><p>Review the backend proposal before making a database change.</p><dl><div><dt>Order</dt><dd>{pending.order_id}</dd></div><div><dt>Proposed amount</dt><dd>{money(pending.amount, pending.currency)}</dd></div><div><dt>Reason</dt><dd>{pending.reason}</dd></div><div><dt>Expires</dt><dd>{pending.expires_at}</dd></div></dl><div className="modal-actions"><button className="primary-button" disabled={approvalBusy} onClick={() => decideApproval('confirm')}>{approvalBusy ? 'Processing…' : 'Confirm refund'}</button><button className="quiet-button" disabled={approvalBusy} onClick={() => decideApproval('cancel')}>Cancel request</button></div></section></div>}
    </div></main>;
}

function OrderContext({ data }) {
  const { order, shipment } = data.lookup;
  const eligible = data.eligibility.eligible;
  return <div className="context-body"><div className="context-title"><b>{order.product_name}</b><small>{order.order_id} · {new Date(order.order_date).toLocaleDateString()} · Order total {money(order.total_amount, order.currency)}</small></div><div className="context-status"><Status>{order.order_status}</Status><Status>{shipment?.status || 'No shipment'}</Status></div><dl className="context-list"><div><dt>Remaining balance</dt><dd>{money(data.eligibility.remaining_refundable, data.eligibility.currency || order.currency)}</dd></div><div><dt>Additional refund</dt><dd><Status tone={eligible ? 'online' : 'warning'}>{eligible ? 'Eligible' : 'Not eligible'}</Status></dd></div><div><dt>Return</dt><dd>{shipment?.return_delivered_at ? 'At returns facility' : shipment?.return_requested_at ? 'Requested · not received' : 'No return recorded'}</dd></div><div><dt>Inspection</dt><dd>{shipment?.return_inspection_status || 'Not recorded'}</dd></div></dl>{data.lookup.past_refunds?.length > 0 && <div className="refund-history"><b>Recorded refund history</b>{data.lookup.past_refunds.map((refund) => <div key={refund.refund_id}><span>{refund.refund_id} · {refund.status}</span><strong>{money(refund.amount, order.currency)}</strong></div>)}<small>These are past refund records. Eligibility above refers to an additional refund.</small></div>}{!eligible && <div className="requirements"><b>Requirements for an additional refund</b><ul>{data.eligibility.reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul></div>}</div>;
}

createRoot(document.getElementById('root')).render(<App />);
