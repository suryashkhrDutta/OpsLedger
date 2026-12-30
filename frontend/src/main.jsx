import React from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

const API = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

function Table({ title, columns, rows, empty }) {
  return <section className="panel"><div className="panel-heading"><h2>{title}</h2><span>{rows.length} records</span></div>
    {rows.length ? <div className="table-wrap"><table><thead><tr>{columns.map(([label]) => <th key={label}>{label}</th>)}</tr></thead>
      <tbody>{rows.map((row) => <tr key={row[columns[0][1]]}>{columns.map(([label, key]) => <td key={key}>{row[key] ?? '—'}</td>)}</tr>)}</tbody></table></div>
      : <p className="empty">{empty}</p>}</section>;
}

function App() {
  const [health, setHealth] = React.useState('checking');
  const [orders, setOrders] = React.useState([]);
  const [refunds, setRefunds] = React.useState([]);
  const [error, setError] = React.useState('');
  React.useEffect(() => {
    Promise.all([fetch(`${API}/health`), fetch(`${API}/api/orders`), fetch(`${API}/api/refunds`)])
      .then(async ([h, o, r]) => {
        if (!h.ok || !o.ok || !r.ok) throw new Error('Backend request failed');
        const [healthData, orderData, refundData] = await Promise.all([h.json(), o.json(), r.json()]);
        setHealth(healthData.status === 'ok' ? 'online' : 'unavailable'); setOrders(orderData); setRefunds(refundData);
      }).catch(() => { setHealth('offline'); setError('Could not load data. Start the backend and refresh this page.'); });
  }, []);
  return <main><header><div className="brand-mark">O</div><div><h1>OpsLedger</h1><p>Commerce operations overview</p></div><div className={`health ${health}`}><i /> Backend {health}</div></header>
    {error && <div className="alert">{error}</div>}
    <div className="summary"><div><span>Orders</span><strong>{orders.length}</strong></div><div><span>Refunds</span><strong>{refunds.length}</strong></div><div><span>Service</span><strong className="service-value">{health === 'online' ? 'Healthy' : health === 'checking' ? 'Checking' : 'Offline'}</strong></div></div>
    <Table title="Recent orders" columns={[["Order", "order_id"], ["Date", "order_date"], ["Product", "product_name"], ["Status", "order_status"], ["Amount", "total_amount"], ["Currency", "currency"]]} rows={orders} empty="No orders available." />
    <Table title="Refunds" columns={[["Refund", "refund_id"], ["Order", "order_id"], ["Amount", "amount"], ["Status", "status"], ["Created", "created_at"]]} rows={refunds} empty="No refunds available." />
  </main>;
}

createRoot(document.getElementById('root')).render(<App />);
