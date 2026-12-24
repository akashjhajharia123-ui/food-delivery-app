'use client';

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { Check, Gift } from 'lucide-react';
import { Brand } from '../../brand';
import { account, money, showTime, type OrderStatus, type Tracking } from '../../lib/api';
import '../../catalogue.css';
import '../../customer/customer.css';

const STEPS: { status: OrderStatus; label: string }[] = [
  { status: 'placed', label: 'Order placed' }, { status: 'accepted', label: 'Kitchen accepted' },
  { status: 'preparing', label: 'Being prepared' }, { status: 'ready', label: 'Ready for pickup' },
  { status: 'picked_up', label: 'On the way' }, { status: 'delivered', label: 'Delivered' },
];

// Opened from the demo text the recipient of a gift order receives. No sign-in needed.
export default function TrackPage() {
  const { token } = useParams<{ token: string }>();
  const [view, setView] = useState<Tracking | null>(null);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);
  useEffect(() => { account.track(token).then(r => r.ok ? setView(r.data) : setError(r.message)); }, [token, tick]);
  useEffect(() => {
    if (!view || ['delivered', 'cancelled'].includes(view.status)) return;
    const timer = setInterval(() => setTick(t => t + 1), 15000);
    return () => clearInterval(timer);
  }, [view]);
  const reached = (s: OrderStatus) => view?.timeline.find(h => h.status === s);

  return <main className="shop">
    <header><Brand/></header>
    <section className="page" aria-labelledby="track-title">
      {error ? <p role="alert">{error}</p> : !view ? <p role="status">Loading…</p> : <>
        <h2 id="track-title"><Gift size={26}/> Food for {view.recipient_name ?? 'you'}</h2>
        {view.gift_message && <p className="notice">“{view.gift_message}”</p>}
        {view.scheduled_for && <p className="eta-line">Arriving around {showTime(view.scheduled_for)}</p>}
        <div className="panel-card">
          {view.status === 'cancelled' ? <p className="cancelled"><strong>This order was cancelled.</strong></p> :
          <ol className="timeline">{STEPS.map(step => {
            const hit = reached(step.status);
            return <li key={step.status} className={hit ? 'done' : ''} aria-current={view.status === step.status ? 'step' : undefined}>
              <span className="dot">{hit && <Check size={12}/>}</span>
              <span>{step.label}{hit && <small>{showTime(hit.at)}</small>}</span></li>;
          })}</ol>}
        </div>
        <div className="panel-card">
          <h3>What's coming</h3>
          {view.items.map((i, k) => <div className="bill-row" key={k}><span>{i.qty} × {i.name}</span>
            {i.price_paise !== undefined && <span>{money(i.price_paise)}</span>}</div>)}
          {!view.prices_hidden && !!view.to_collect_paise && <p className="muted">To pay the rider in cash: {money(view.to_collect_paise)}</p>}
          {view.prices_hidden && <p className="muted">It's a gift, so prices aren't shown.</p>}
          <p className="muted">When the rider arrives, they'll ask for the delivery code from your text message.</p>
        </div>
        <p className="muted">Order {view.order_no} · Bitezy demo</p>
      </>}
    </section>
  </main>;
}
