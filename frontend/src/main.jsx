import React from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

const API = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

function Table({ title, columns, rows, empty, onPrepare }) {
  return <section className="panel"><div className="panel-heading"><h2>{title}</h2><span>{rows.length} records</span></div>
    {rows.length ? <div className="table-wrap"><table><thead><tr>{columns.map(([label]) => <th key={label}>{label}</th>)}</tr></thead>
      <tbody>{rows.map((row) => <tr key={row[columns[0][1]]}>{columns.map(([label, key]) => <td key={key}>{row[key] ?? '—'}</td>)}{onPrepare && <td><button onClick={() => onPrepare(row.order_id)}>Request refund</button></td>}</tr>)}</tbody></table></div>
      : <p className="empty">{empty}</p>}</section>;
}

function App() {
  const [health, setHealth] = React.useState('checking');
  const [orders, setOrders] = React.useState([]);
  const [refunds, setRefunds] = React.useState([]);
  const [error, setError] = React.useState('');
  const [pending, setPending] = React.useState(null);
  const [busy, setBusy] = React.useState(false);
  const [notice, setNotice] = React.useState('');
  const [chaos, setChaos] = React.useState(false);
  const [chaosResult, setChaosResult] = React.useState('');
  const [chaosOperations, setChaosOperations] = React.useState([]);
  React.useEffect(() => {
    Promise.all([fetch(`${API}/health`), fetch(`${API}/api/orders`), fetch(`${API}/api/refunds`)])
      .then(async ([h, o, r]) => {
        if (!h.ok || !o.ok || !r.ok) throw new Error('Backend request failed');
        const [healthData, orderData, refundData] = await Promise.all([h.json(), o.json(), r.json()]);
        setHealth(healthData.status === 'ok' ? 'online' : 'unavailable'); setOrders(orderData); setRefunds(refundData);
      }).catch(() => { setHealth('offline'); setError('Could not load data. Start the backend and refresh this page.'); });
  }, []);
  React.useEffect(() => {
    fetch(`${API}/api/chaos/state`).then(r => r.json()).then(v => setChaos(Boolean(v.enabled))).catch(() => {});
    refreshChaosOperations();
  }, []);
  async function refreshChaosOperations() {
    try { const response = await fetch(`${API}/api/chaos/operations`); if (response.ok) setChaosOperations(await response.json()); } catch { /* keep last recorded view */ }
  }
  async function toggleChaos() {
    const response = await fetch(`${API}/api/chaos/state`, {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify({enabled:!chaos})});
    if (response.ok) setChaos((await response.json()).enabled);
  }
  async function runChaos(orderId) {
    setBusy(true); setError('');
    try { const response = await fetch(`${API}/api/chaos/run`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({order_id:orderId})}); const result = await response.json(); if (!response.ok) throw new Error(result.detail); setChaosResult(`${result.order_id}: ${result.status} (${result.attempts} attempt(s)). ${result.detail}`); await refreshChaosOperations(); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function prepare(orderId) {
    setBusy(true); setError('');
    try { const response = await fetch(`${API}/api/refund-actions`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({order_id:orderId})}); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Could not prepare refund'); setPending(data); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function decide(action) {
    if (!pending) return;
    setBusy(true); setError('');
    try { const response = await fetch(`${API}/api/refund-actions/${pending.action_id}/${action}`, {method:'POST'}); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Action failed'); setNotice(action === 'confirm' ? 'Refund recorded.' : 'Refund request cancelled.'); setPending(null); if (action === 'confirm') { const [rr, ro] = await Promise.all([fetch(`${API}/api/refunds`), fetch(`${API}/api/orders`)]); if (rr.ok) setRefunds(await rr.json()); if (ro.ok) setOrders(await ro.json()); } }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <main><header><div className="brand-mark">O</div><div><h1>OpsLedger</h1><p>Commerce operations overview</p></div><div className={`health ${health}`}><i /> Backend {health}</div></header>
    {error && <div className="alert">{error}</div>}
    {notice && <div className="alert">{notice}</div>}
    <section className="panel chaos-panel"><h2>Chaos Mode</h2><p>Runs deterministic failure scenarios against the two designated test orders only.</p><label><input type="checkbox" checked={chaos} onChange={toggleChaos}/> Enable Chaos Mode</label>{chaos && <div><button disabled={busy} onClick={() => runChaos('ORD-CHAOS-503')}>Run temporary 503 test</button><button disabled={busy} onClick={() => runChaos('ORD-CHAOS-TIMEOUT')}>Run cancellation/refund timeout test</button></div>}{chaosResult && <p role="status">{chaosResult}</p>}{chaosOperations.length > 0 && <div className="chaos-history"><h3>Recorded operations</h3>{chaosOperations.map(op => <p key={op.operation_id}><b>{op.order_id}</b> · {op.status} · {op.detail}</p>)}</div>}</section>
    <div className="summary"><div><span>Orders</span><strong>{orders.length}</strong></div><div><span>Refunds</span><strong>{refunds.length}</strong></div><div><span>Service</span><strong className="service-value">{health === 'online' ? 'Healthy' : health === 'checking' ? 'Checking' : 'Offline'}</strong></div></div>
    <Table title="Recent orders" columns={[["Order", "order_id"], ["Date", "order_date"], ["Product", "product_name"], ["Status", "order_status"], ["Amount", "total_amount"], ["Currency", "currency"]]} rows={orders} empty="No orders available." onPrepare={prepare} />
    <Table title="Refunds" columns={[["Refund", "refund_id"], ["Order", "order_id"], ["Amount", "amount"], ["Status", "status"], ["Created", "created_at"]]} rows={refunds} empty="No refunds available." />
    {pending && <div className="modal-backdrop"><section className="approval-modal" role="dialog" aria-modal="true" aria-labelledby="approval-title"><h2 id="approval-title">Confirm refund</h2><p><b>Order:</b> {pending.order_id}</p><p><b>Amount:</b> {pending.amount} {pending.currency}</p><p><b>Reason:</b> {pending.reason}</p><p><b>Expires:</b> {pending.expires_at}</p><div><button disabled={busy} onClick={() => decide('confirm')}>Confirm</button><button disabled={busy} className="secondary" onClick={() => decide('cancel')}>Cancel</button></div></section></div>}
  </main>;
}

createRoot(document.getElementById('root')).render(<App />);
