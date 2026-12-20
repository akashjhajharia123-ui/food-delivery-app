'use client';

import { useEffect, useState } from 'react';
import { ArrowLeft, Check, ChevronRight, Phone } from 'lucide-react';
import { account, money, parseTime, showTime, type Order, type OrderStatus, type OrderSummary } from '../lib/api';

const STEPS: { status: OrderStatus; label: string }[] = [
  { status: 'placed', label: 'Order placed' }, { status: 'accepted', label: 'Kitchen accepted' },
  { status: 'preparing', label: 'Being prepared' }, { status: 'ready', label: 'Ready for pickup' },
  { status: 'picked_up', label: 'On the way' }, { status: 'delivered', label: 'Delivered' },
];
export const STATUS_TEXT: Record<OrderStatus, string> = {
  placed: 'Waiting for the kitchen', accepted: 'Accepted', preparing: 'Being prepared', ready: 'Ready for pickup',
  picked_up: 'On the way', delivered: 'Delivered', cancelled: 'Cancelled',
};
const PROBLEMS = { missing_item: 'Something was missing', wrong_item: 'Wrong item', quality: 'Food quality',
  late: 'Very late', partner_conduct: 'Delivery partner behaviour', other: 'Something else' };
const when = showTime;

export function OrdersList({ onOpen, onBack }: { onOpen: (id: string) => void; onBack: () => void }) {
  const [lists, setLists] = useState<{ active: OrderSummary[]; past: OrderSummary[] } | null>(null);
  const [error, setError] = useState('');
  useEffect(() => { account.orders().then(res => res.ok ? setLists(res.data) : setError(res.message)); }, []);
  const card = (o: OrderSummary) => <li key={o._id}><button className="order-card" onClick={() => onOpen(o._id)}>
    <span><strong>{o.order_no}</strong><small>{when(o.created_at)} · {o.items.join(', ')}</small></span>
    <span className="order-end"><em className={'pill ' + o.status}>{STATUS_TEXT[o.status]}</em>{money(o.total_paise)}<ChevronRight size={16}/></span>
  </button></li>;
  return <section className="page" aria-labelledby="orders-title">
    <button className="link back-link" onClick={onBack}><ArrowLeft size={16}/> Back to menu</button>
    <h2 id="orders-title">Your orders</h2>
    {error && <p role="alert">{error}</p>}
    {!lists ? !error && <p role="status">Loading orders…</p> : <>
      {!lists.active.length && !lists.past.length && <p>No orders yet. <button className="link" onClick={onBack}>Find something tasty</button></p>}
      {!!lists.active.length && <><h3>In progress</h3><ul className="order-list">{lists.active.map(card)}</ul></>}
      {!!lists.past.length && <><h3>Past orders</h3><ul className="order-list">{lists.past.map(card)}</ul></>}
    </>}
  </section>;
}

export function OrderDetail({ id, onBack }: { id: string; onBack: () => void }) {
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('missing_item');
  const [details, setDetails] = useState('');
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let active = true;
    account.order(id).then(res => { if (!active) return; res.ok ? setOrder(res.data) : setError(res.message); });
    return () => { active = false; };
  }, [id, tick]);
  // Check for status changes every 15 seconds while the order is in progress.
  useEffect(() => {
    if (!order || ['delivered', 'cancelled'].includes(order.status)) return;
    const timer = setInterval(() => setTick(t => t + 1), 15000);
    return () => clearInterval(timer);
  }, [order]);

  if (error) return <section className="page"><button className="link back-link" onClick={onBack}><ArrowLeft size={16}/> Your orders</button><p role="alert">{error}</p></section>;
  if (!order) return <section className="page"><p role="status">Loading order…</p></section>;

  const reached = (s: OrderStatus) => order.status_history.find(h => h.status === s);
  const canComplain = order.complaint_open_until && parseTime(order.complaint_open_until) > new Date() && !order.complaints.some(c => c.status === 'open');
  async function cancel() {
    if (!confirm('Cancel this order?')) return;
    setBusy(true);
    const res = await account.cancel(id, 'Cancelled from the app');
    setBusy(false);
    if (res.ok) { setNotice(res.data.refund_paise ? `Cancelled. ${money(res.data.refund_paise)} is back in your wallet.` : 'Order cancelled.'); setTick(t => t + 1); }
    else { setNotice(res.message); setTick(t => t + 1); }
  }
  async function report(e: React.FormEvent) {
    e.preventDefault(); setBusy(true);
    const res = await account.complain(id, problem, details.trim());
    setBusy(false);
    if (res.ok) { setNotice(`Thanks. Your report ${res.data.ticket_no} is with our team.`); setDetails(''); setTick(t => t + 1); }
    else setNotice(res.message);
  }

  return <section className="page order-detail" aria-labelledby="order-title">
    <button className="link back-link" onClick={onBack}><ArrowLeft size={16}/> Your orders</button>
    <h2 id="order-title">{order.order_no}</h2>
    <p className="muted">Placed {when(order.created_at)}</p>
    {notice && <p role="status" className="notice">{notice}</p>}

    <div className="panel-card">
      {order.status === 'cancelled' ? <p className="cancelled"><strong>Cancelled.</strong> {order.cancel_reason}
        {!!order.refund_paise && <> {money(order.refund_paise)} was refunded to your demo wallet.</>}</p> :
      <ol className="timeline">{STEPS.map(step => {
        const hit = reached(step.status);
        return <li key={step.status} className={hit ? 'done' : ''} aria-current={order.status === step.status ? 'step' : undefined}>
          <span className="dot">{hit && <Check size={12}/>}</span>
          <span>{step.label}{hit && <small>{when(hit.at)}</small>}
            {step.status === 'accepted' && order.status === 'accepted' && order.prep_time_min && <small>Ready in about {order.prep_time_min} min</small>}</span>
        </li>;
      })}</ol>}
      {order.partner && <p className="partner"><strong>{order.partner.name ?? 'Your delivery partner'}</strong> is bringing your order.
        {order.partner.phone && <a href={'tel:' + order.partner.phone}><Phone size={14}/> Call</a>}</p>}
      {order.delivery_message && <p className="otp-note">{order.delivery_message}</p>}
      {order.can_cancel && <button className="link danger" disabled={busy} onClick={cancel}>Cancel order</button>}
    </div>

    <div className="panel-card bill">
      <h3>Bill</h3>
      {order.items.map((i, k) => <div className="bill-row" key={k}><span>{i.qty} × {i.name}
        {(Object.values(i.choices ?? {}).length || i.add_ons?.length) ? <small>{[...Object.values(i.choices ?? {}), ...(i.add_ons ?? [])].join(', ')}</small> : null}
        {i.note && <small>“{i.note}”</small>}</span><span>{money(i.line_total_paise)}</span></div>)}
      <div className="bill-row"><span>Delivery</span><span>{money(order.bill.delivery_fee_paise)}</span></div>
      <div className="bill-row"><span>Platform fee</span><span>{money(order.bill.platform_fee_paise)}</span></div>
      <div className="bill-row"><span>GST</span><span>{money(order.bill.gst_paise)}</span></div>
      {!!order.tip_paise && <div className="bill-row"><span>Tip</span><span>{money(order.tip_paise)}</span></div>}
      <div className="bill-row total"><span>{order.payment.method === 'wallet' ? 'Paid from wallet' : 'Cash on delivery'}</span>
        <span>{money(order.bill.total_paise + order.tip_paise)}</span></div>
      <p className="muted">Deliver to {order.address.label}: {order.address.line}{order.no_cutlery ? ' · No cutlery' : ''}{order.instructions ? ' · “' + order.instructions + '”' : ''}</p>
    </div>

    {(!!order.complaints.length || canComplain) && <div className="panel-card">
      <h3>Help with this order</h3>
      {order.complaints.map(c => <p key={c._id}><strong>{c.ticket_no}</strong> · {PROBLEMS[c.type as keyof typeof PROBLEMS] ?? c.type} ·{' '}
        {c.status === 'open' ? 'Our team is looking into it' : c.status === 'rejected' ? 'Closed' + (c.decision?.note ? ': ' + c.decision.note : '')
          : c.decision?.refund_paise ? `Solved: ${money(c.decision.refund_paise)} refunded to your wallet` : 'Solved'}</p>)}
      {canComplain && <form onSubmit={report} className="help-form">
        <label>What went wrong?<select value={problem} onChange={e => setProblem(e.target.value)}>
          {Object.entries(PROBLEMS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Tell us more<textarea rows={3} minLength={10} maxLength={1000} required value={details}
          placeholder="At least 10 characters" onChange={e => setDetails(e.target.value)}/></label>
        <button className="primary-btn" disabled={busy || details.trim().length < 10}>Send report</button>
        <p className="muted">You can report a problem until {when(order.complaint_open_until!)}.</p>
      </form>}
    </div>}
  </section>;
}
