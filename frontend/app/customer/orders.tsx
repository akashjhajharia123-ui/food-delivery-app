'use client';

import { useEffect, useState } from 'react';
import { ArrowLeft, Camera, Check, ChevronRight, FileText, Gift, Phone, RotateCcw, Star } from 'lucide-react';
import { account, money, parseTime, showTime, uploadComplaintPhoto, type CartLine, type Invoice, type Order, type OrderStatus,
  type OrderSummary } from '../lib/api';

const STEPS: { status: OrderStatus; label: string }[] = [
  { status: 'placed', label: 'Order placed' }, { status: 'accepted', label: 'Kitchen accepted' },
  { status: 'preparing', label: 'Being prepared' }, { status: 'ready', label: 'Ready for pickup' },
  { status: 'picked_up', label: 'On the way' }, { status: 'delivered', label: 'Delivered' },
];
export const STATUS_TEXT: Record<OrderStatus, string> = {
  placed: 'Waiting for the kitchen', accepted: 'Accepted', preparing: 'Being prepared', ready: 'Ready for pickup',
  picked_up: 'On the way', delivered: 'Delivered', cancelled: 'Cancelled',
};
const FOOD_PROBLEMS = { missing_item: 'Something was missing', wrong_item: 'Wrong item', quality: 'Food quality',
  late: 'Very late', partner_conduct: 'Delivery partner behaviour', other: 'Something else' };
const PROBLEMS: Record<string, string> = { ...FOOD_PROBLEMS, payment: 'Payment or refund problem' };
const when = showTime;

export function OrdersList({ onOpen, onBack }: { onOpen: (id: string) => void; onBack: () => void }) {
  const [lists, setLists] = useState<{ active: OrderSummary[]; past: OrderSummary[]; restaurants: string[] } | null>(null);
  const [labels, setLabels] = useState<string[]>([]);
  const [filters, setFilters] = useState({ restaurant: '', from: '', to: '' });
  const [error, setError] = useState('');
  useEffect(() => {
    account.orders(filters).then(res => {
      if (!res.ok) return setError(res.message);
      setLists(res.data);
      if (res.data.restaurants.length > labels.length) setLabels(res.data.restaurants);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters]);
  const filtered = !!(filters.restaurant || filters.from || filters.to);
  const card = (o: OrderSummary) => <li key={o._id}><button className="order-card" onClick={() => onOpen(o._id)}>
    <span><strong>{o.order_no}</strong><small>{when(o.created_at)} · {o.items.join(', ')}</small></span>
    <span className="order-end"><em className={'pill ' + o.status}>{STATUS_TEXT[o.status]}</em>{money(o.total_paise)}<ChevronRight size={16}/></span>
  </button></li>;
  return <section className="page" aria-labelledby="orders-title">
    <button className="link back-link" onClick={onBack}><ArrowLeft size={16}/> Back to menu</button>
    <h2 id="orders-title">Your orders</h2>
    {(!!labels.length || filtered) && <div className="filters" role="group" aria-label="Filter orders">
      <label>Restaurant<select value={filters.restaurant} onChange={e => setFilters({ ...filters, restaurant: e.target.value })}>
        <option value="">All</option>{labels.map(l => <option key={l}>{l}</option>)}</select></label>
      <label>From<input type="date" value={filters.from} onChange={e => setFilters({ ...filters, from: e.target.value })}/></label>
      <label>To<input type="date" value={filters.to} onChange={e => setFilters({ ...filters, to: e.target.value })}/></label>
      {filtered && <button className="link" onClick={() => setFilters({ restaurant: '', from: '', to: '' })}>Clear</button>}
    </div>}
    {error && <p role="alert">{error}</p>}
    {!lists ? !error && <p role="status">Loading orders…</p> : <>
      {!lists.active.length && !lists.past.length && (filtered ? <p>No orders match these filters.</p>
        : <p>No orders yet. <button className="link" onClick={onBack}>Find something tasty</button></p>)}
      {!!lists.active.length && <><h3>In progress</h3><ul className="order-list">{lists.active.map(card)}</ul></>}
      {!!lists.past.length && <><h3>Past orders</h3><ul className="order-list">{lists.past.map(card)}</ul></>}
    </>}
  </section>;
}

function Stars({ label, onRate }: { label: string; onRate: (stars: number, text: string) => Promise<void> }) {
  const [stars, setStars] = useState(0);
  const [text, setText] = useState('');
  return <form className="rate" onSubmit={async e => { e.preventDefault(); await onRate(stars, text.trim()); }}>
    <span>{label}</span>
    <div className="stars" role="radiogroup" aria-label={label}>
      {[1, 2, 3, 4, 5].map(n => <button type="button" key={n} role="radio" aria-checked={stars === n} aria-label={n + ' star' + (n > 1 ? 's' : '')}
        className={n <= stars ? 'on' : ''} onClick={() => setStars(n)}><Star size={22}/></button>)}
    </div>
    {!!stars && <><textarea rows={2} maxLength={500} placeholder="Anything to add? (optional)" value={text} onChange={e => setText(e.target.value)}/>
      <button className="primary-btn">Submit rating</button></>}
  </form>;
}

export function InvoiceView({ invoice, onClose }: { invoice: Invoice; onClose: () => void }) {
  return <div className="invoice" role="dialog" aria-label={'Tax invoice ' + invoice.invoice_no}>
    <div className="no-print row-end"><button className="secondary-btn" onClick={() => window.print()}><FileText size={15}/> Print or save as PDF</button>
      <button className="link" onClick={onClose}>Close</button></div>
    <h3>Tax invoice</h3>
    <div className="inv-head"><div><strong>{invoice.seller.name}</strong><small>{invoice.seller.address}</small>
      <small>GSTIN {invoice.seller.gstin}</small><small>FSSAI {invoice.seller.fssai}</small></div>
      <div><small>Invoice {invoice.invoice_no}</small><small>Order {invoice.order_no}</small><small>{when(invoice.date)}</small></div></div>
    <p><small>Billed to</small> {invoice.customer.name} · {invoice.customer.phone ?? invoice.customer.email}<br/>
      <small>Delivered to</small> {invoice.deliver_to.line}</p>
    <table><thead><tr><th>Item</th><th>Qty</th><th>Rate</th><th>Amount</th></tr></thead><tbody>
      {invoice.items.map((i, k) => <tr key={k}><td>{i.name}{!!i.extras.length && <small>{i.extras.join(', ')}</small>}</td>
        <td>{i.qty}</td><td>{money(i.unit_price_paise)}</td><td>{money(i.amount_paise)}</td></tr>)}</tbody></table>
    <div className="bill-row"><span>Meals</span><span>{money(invoice.bill.items_paise)}</span></div>
    <div className="bill-row"><span>CGST 2.5%</span><span>{money(invoice.cgst_paise)}</span></div>
    <div className="bill-row"><span>SGST 2.5%</span><span>{money(invoice.sgst_paise)}</span></div>
    <div className="bill-row"><span>Delivery fee</span><span>{money(invoice.bill.delivery_fee_paise)}</span></div>
    <div className="bill-row"><span>Platform fee</span><span>{money(invoice.bill.platform_fee_paise)}</span></div>
    <div className="bill-row total"><span>Invoice total</span><span>{money(invoice.bill.total_paise)}</span></div>
    {!!invoice.tip_paise && <p className="muted">Tip of {money(invoice.tip_paise)} paid to the delivery partner is not part of this invoice.</p>}
    <p className="muted">{invoice.note}</p>
  </div>;
}

export function OrderDetail({ id, onBack, onReorder }: { id: string; onBack: () => void; onReorder: (items: CartLine[]) => void }) {
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const [details, setDetails] = useState('');
  const [invoice, setInvoice] = useState<Invoice | null>(null);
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
  if (invoice) return <section className="page"><InvoiceView invoice={invoice} onClose={() => setInvoice(null)}/></section>;

  const reached = (s: OrderStatus) => order.status_history.find(h => h.status === s);
  const open = order.complaints.find(c => c.status === 'open');
  const foodWindow = !!order.complaint_open_until && parseTime(order.complaint_open_until) > new Date();
  const payWindow = !!order.dispute_open_until && parseTime(order.dispute_open_until) > new Date();
  const active = !['delivered', 'cancelled'].includes(order.status);
  const choices = Object.entries(PROBLEMS).filter(([k]) =>
    active ? ['late', 'other'].includes(k) : k === 'payment' ? payWindow : foodWindow);
  const clock = (iso: string) => parseTime(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' });
  const chosen = choices.some(([k]) => k === problem) ? problem : choices[0]?.[0] ?? '';

  async function cancel() {
    if (!confirm('Cancel this order?')) return;
    setBusy(true);
    const res = await account.cancel(id, 'Cancelled from the app');
    setBusy(false);
    setNotice(res.ok ? (res.data.refund_paise ? `Cancelled. ${money(res.data.refund_paise)} is back in your wallet.` : 'Order cancelled.') : res.message);
    setTick(t => t + 1);
  }
  async function report(e: React.FormEvent) {
    e.preventDefault(); setBusy(true);
    const res = await account.complain(id, chosen, details.trim());
    setBusy(false);
    if (res.ok) { setNotice(`Thanks. Your report ${res.data.ticket_no} is with our team. You can add photos below.`); setDetails(''); setTick(t => t + 1); }
    else setNotice(res.message);
  }
  async function addPhoto(complaintId: string, file?: File) {
    if (!file) return;
    setBusy(true);
    const res = await uploadComplaintPhoto(complaintId, file);
    setBusy(false);
    setNotice(res.ok ? `Photo added (${res.data.photos} of 3).` : res.message);
    if (res.ok) setTick(t => t + 1);
  }
  async function rate(kind: 'food' | 'partner', stars: number, text: string) {
    const res = await account.review(id, kind, stars, text);
    setNotice(res.ok ? 'Thanks for rating!' : res.message);
    setTick(t => t + 1);
  }
  async function again() {
    setBusy(true);
    const res = await account.reorder(id);
    setBusy(false);
    if (!res.ok) return setNotice(res.message);
    if (!res.data.added.length) return setNotice('None of these meals are available right now.');
    if (res.data.skipped.length) alert('Not available right now: ' + res.data.skipped.join(', '));
    onReorder(res.data.items);
  }
  async function showInvoice() {
    const res = await account.invoice(id);
    if (res.ok) setInvoice(res.data); else setNotice(res.message);
  }

  return <section className="page order-detail" aria-labelledby="order-title">
    <button className="link back-link" onClick={onBack}><ArrowLeft size={16}/> Your orders</button>
    <h2 id="order-title">{order.order_no}</h2>
    <p className="muted">Placed {when(order.created_at)}{order.scheduled_for && <> · <strong>Scheduled for {when(order.scheduled_for)}</strong></>}</p>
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
      {order.arrive_between && <p className="eta-line">Expected {clock(order.arrive_between[0])} – {clock(order.arrive_between[1])}</p>}
      {order.partner && <p className="partner"><strong>{order.partner.name ?? 'Your delivery partner'}</strong> is bringing your order.
        {order.partner.phone && <a href={'tel:' + order.partner.phone}><Phone size={14}/> Call</a>}</p>}
      {order.delivery_message && <p className="otp-note">{order.delivery_message}</p>}
      <div className="row-actions">
        {order.can_cancel && <button className="link danger" disabled={busy} onClick={cancel}>Cancel order</button>}
        {['delivered', 'cancelled'].includes(order.status) && <button className="secondary-btn" disabled={busy} onClick={again}><RotateCcw size={15}/> Order again</button>}
        {order.status === 'delivered' && <button className="secondary-btn" onClick={showInvoice}><FileText size={15}/> Tax invoice</button>}
      </div>
    </div>

    {(order.can_review_food || order.can_review_partner || order.food_review || order.partner_review) && <div className="panel-card">
      <h3>Ratings</h3>
      {order.food_review ? <p>Food: {'★'.repeat(order.food_review.stars)}{'☆'.repeat(5 - order.food_review.stars)} {order.food_review.text}</p>
        : order.can_review_food && <Stars label="Rate the food" onRate={(s, t) => rate('food', s, t)}/>}
      {order.partner_review ? <p>Delivery: {'★'.repeat(order.partner_review.stars)}{'☆'.repeat(5 - order.partner_review.stars)} {order.partner_review.text}</p>
        : order.can_review_partner && <Stars label="Rate your delivery partner" onRate={(s, t) => rate('partner', s, t)}/>}
    </div>}

    {(order.recipient || order.allergy_note || order.leave_at_door) && <div className="panel-card">
      {order.recipient && <p><Gift size={15}/> For <strong>{order.recipient.name}</strong> ({order.recipient.phone})
        {order.hide_prices && ' · prices hidden from them'}</p>}
      {order.gift_message && <p className="muted">“{order.gift_message}”</p>}
      {order.allergy_note && <p><strong>Allergy note:</strong> {order.allergy_note}</p>}
      {order.leave_at_door && <p>Leave at the door. The handover code is still needed.</p>}
    </div>}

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

    {(!!order.complaints.length || (!open && !!choices.length)) && <div className="panel-card">
      <h3>Help with this order</h3>
      {order.complaints.map(c => <div key={c._id} className="ticket"><p><strong>{c.ticket_no}</strong> · {PROBLEMS[c.type] ?? c.type} ·{' '}
        {c.status === 'open' ? 'Our team is looking into it' : c.status === 'rejected' ? 'Closed' + (c.decision?.note ? ': ' + c.decision.note : '')
          : c.decision?.refund_paise ? `Solved: ${money(c.decision.refund_paise)} refunded to your wallet` : 'Solved'}</p>
        {c.status === 'open' && (c.photo_file_ids?.length ?? 0) < 3 && <label className="upload"><Camera size={15}/> Add a photo ({c.photo_file_ids?.length ?? 0}/3)
          <input type="file" accept="image/png,image/jpeg" disabled={busy} onChange={e => addPhoto(c._id, e.target.files?.[0])}/></label>}
      </div>)}
      {!open && !!choices.length && <form onSubmit={report} className="help-form">
        <label>What went wrong?<select value={chosen} onChange={e => setProblem(e.target.value)}>
          {choices.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Tell us more<textarea rows={3} minLength={10} maxLength={1000} required value={details}
          placeholder="At least 10 characters" onChange={e => setDetails(e.target.value)}/></label>
        <button className="primary-btn" disabled={busy || details.trim().length < 10}>Send report</button>
        <p className="muted">{active ? 'Tell us if your order is late or something else is wrong. ' : ''}{foodWindow ? `Food and delivery problems until ${when(order.complaint_open_until!)}. ` : ''}
          {payWindow ? `Payment problems until ${when(order.dispute_open_until!)}.` : ''}</p>
      </form>}
    </div>}
  </section>;
}
