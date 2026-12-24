'use client';

import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Banknote, CalendarClock, Gift, MapPin, Plus, Wallet } from 'lucide-react';
import { account, money, type Address, type CheckoutChoice, type Checkout as Preview, type Recipient } from '../lib/api';
import { AddressForm } from './address-form';
import { ContactLink } from './contact';

const TIPS = [0, 2000, 3000, 5000];

export function Checkout({ onBack, onPlaced }: { onBack: () => void; onPlaced: (orderId: string) => void }) {
  const [addresses, setAddresses] = useState<Address[] | null>(null);
  const [addressId, setAddressId] = useState('');
  const [adding, setAdding] = useState(false);
  const [method, setMethod] = useState<'cod' | 'wallet'>('cod');
  const [tip, setTip] = useState(0);
  const [instructions, setInstructions] = useState('');
  const [noCutlery, setNoCutlery] = useState(false);
  const [allergy, setAllergy] = useState('');
  const [later, setLater] = useState(false);
  const [when, setWhen] = useState('');
  const [forSomeone, setForSomeone] = useState(false);
  const [recipient, setRecipient] = useState<Recipient>({ name: '', phone: '' });
  const [saved, setSaved] = useState<Recipient[]>([]);
  const [saveRecipient, setSaveRecipient] = useState(true);
  const [gift, setGift] = useState('');
  const [hidePrices, setHidePrices] = useState(false);
  const [door, setDoor] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  // One key per checkout: if the network drops and the customer taps again, the server returns the same order.
  const key = useRef(crypto.randomUUID());

  useEffect(() => { account.recipients().then(r => r.ok && setSaved(r.data)); }, []);
  useEffect(() => {
    account.addresses().then(res => {
      if (!res.ok) return setError(res.message);
      setAddresses(res.data);
      if (res.data.length) setAddressId(res.data[0]._id); else setAdding(true);
    });
  }, []);
  useEffect(() => {
    if (!addressId) return;
    let active = true;
    account.preview({ address_id: addressId, payment_method: method, tip_paise: tip, instructions, no_cutlery: noCutlery }).then(res => {
      if (!active) return;
      if (res.ok) { setPreview(res.data); setError(''); } else { setPreview(null); setError(res.message); }
    });
    return () => { active = false; };
    // instructions and cutlery don't change the price, so they don't trigger a new preview
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [addressId, method, tip, refresh]);

  async function saveAddress(a: Parameters<typeof account.addAddress>[0]) {
    setBusy(true);
    const res = await account.addAddress(a);
    setBusy(false);
    if (!res.ok) return setError(res.message);
    setAddresses(res.data); setAdding(false);
    setAddressId((a.make_default ? res.data[0] : res.data[res.data.length - 1])._id);
  }

  const choice = (): CheckoutChoice => ({
    address_id: addressId, payment_method: method, tip_paise: tip, instructions, no_cutlery: noCutlery,
    allergy_note: allergy.trim(), scheduled_for: later && when ? new Date(when).toISOString() : null,
    recipient: forSomeone ? { name: recipient.name.trim(), phone: recipient.phone.trim() } : null,
    save_recipient: forSomeone && saveRecipient, gift_message: forSomeone ? gift.trim() : '',
    hide_prices: forSomeone && hidePrices, leave_at_door: method === 'wallet' && door,
  });
  async function place() {
    if (!preview) return;
    setBusy(true); setError('');
    const res = await account.placeOrder(choice(), preview.bill.total_paise, key.current);
    setBusy(false);
    if (res.ok) return onPlaced(res.data.order._id);
    setError(res.message);
    if (res.error_code !== 'NETWORK_ERROR') setRefresh(r => r + 1);   // show the latest prices
  }

  const lowWallet = method === 'wallet' && preview && !preview.wallet_enough;
  const pad = (n: number) => String(n).padStart(2, '0');
  const local = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const earliest = local(new Date(Date.now() + 50 * 60000));
  const latest = local(new Date(Date.now() + 47 * 3600000));
  const incomplete = (later && !when) || (forSomeone && (!recipient.name.trim() || recipient.phone.replace(/\D/g, '').length < 10));
  return <section className="page checkout" aria-labelledby="checkout-title">
    <button className="link back-link" onClick={onBack}><ArrowLeft size={16}/> Back to menu</button>
    <h2 id="checkout-title">Checkout</h2>

    <div className="panel-card">
      <h3><MapPin size={18}/> Deliver to</h3>
      {addresses === null ? <p role="status">Loading addresses…</p> : <>
        {addresses.map(a => <label key={a._id} className="option">
          <input type="radio" name="address" checked={addressId === a._id} onChange={() => setAddressId(a._id)}/>
          <span><strong>{a.label}</strong>{a.is_default && <small> · Default</small>}<br/><small>{a.line}{a.landmark ? ', ' + a.landmark : ''}</small></span>
        </label>)}
        {adding ? <AddressForm busy={busy} onSave={saveAddress} onCancel={addresses.length ? () => setAdding(false) : undefined}/>
          : <button className="link" onClick={() => setAdding(true)}><Plus size={15}/> Add a new address</button>}
      </>}
    </div>

    {preview && !preview.mobile_verified && <div className="panel-card needs-mobile">
      <h3>Verify your mobile number</h3>
      <p className="muted">The rider needs a number to reach you. You only do this once.</p>
      <ContactLink only="phone" onUser={() => setRefresh(r => r + 1)}/>
    </div>}

    {preview && <>
      <div className="panel-card">
        <h3>Your order</h3>
        {preview.items.map((i, k) => <div className="bill-row" key={k}>
          <span>{i.qty} × {i.name}{(Object.values(i.choices ?? {}).length || i.add_ons?.length) ?
            <small>{[...Object.values(i.choices ?? {}), ...(i.add_ons ?? [])].join(', ')}</small> : null}</span>
          <span>{money(i.line_total_paise)}</span></div>)}
        <label>Instructions for the kitchen or rider <span>Optional</span>
          <textarea rows={2} maxLength={300} value={instructions} placeholder="e.g. ring the bell once" onChange={e => setInstructions(e.target.value)}/></label>
        <label>Allergies or food restrictions <span>Optional. The kitchen sees this.</span>
          <input value={allergy} maxLength={200} placeholder="e.g. no peanuts" onChange={e => setAllergy(e.target.value)}/></label>
        <label className="tick"><input type="checkbox" checked={noCutlery} onChange={e => setNoCutlery(e.target.checked)}/>No cutlery, please</label>
      </div>

      <div className="panel-card">
        <h3><CalendarClock size={18}/> When</h3>
        {!later && <p className="eta-line">Arrives in about {preview.eta_min[0]}–{preview.eta_min[1]} minutes</p>}
        <div className="chips" role="radiogroup" aria-label="When to deliver">
          <button role="radio" aria-checked={!later} onClick={() => setLater(false)}>As soon as possible</button>
          <button role="radio" aria-checked={later} onClick={() => setLater(true)}>Schedule for later</button>
        </div>
        {later && <label>Delivery time <span>Between 45 minutes and 2 days from now, 11 am to 11 pm</span>
          <input type="datetime-local" value={when} min={earliest} max={latest} step={900} onChange={e => setWhen(e.target.value)}/></label>}
      </div>

      <div className="panel-card">
        <h3><Gift size={18}/> Ordering for someone else?</h3>
        <label className="tick"><input type="checkbox" checked={forSomeone} onChange={e => setForSomeone(e.target.checked)}/>Yes, someone else will receive it</label>
        {forSomeone && <>
          {!!saved.length && <div className="chips" aria-label="Saved recipients">{saved.map(r =>
            <button key={r.phone} aria-pressed={recipient.phone === r.phone} onClick={() => setRecipient(r)}>{r.name}</button>)}</div>}
          <label>Their name<input value={recipient.name} maxLength={60} onChange={e => setRecipient({ ...recipient, name: e.target.value })}/></label>
          <label>Their mobile number <span>They get a demo text with the order details</span>
            <input value={recipient.phone} inputMode="tel" maxLength={16} placeholder="98765 43210" onChange={e => setRecipient({ ...recipient, phone: e.target.value })}/></label>
          <label>Gift message <span>Optional</span><input value={gift} maxLength={200} placeholder="Happy birthday!" onChange={e => setGift(e.target.value)}/></label>
          <label className="tick"><input type="checkbox" checked={hidePrices} onChange={e => setHidePrices(e.target.checked)}/>Hide prices from them</label>
          <label className="tick"><input type="checkbox" checked={saveRecipient} onChange={e => setSaveRecipient(e.target.checked)}/>Save for next time</label>
        </>}
      </div>

      <div className="panel-card">
        <h3>Tip your delivery partner</h3>
        <div className="chips" role="radiogroup" aria-label="Tip">
          {TIPS.map(t => <button key={t} role="radio" aria-checked={tip === t} onClick={() => setTip(t)}>{t ? money(t) : 'No tip'}</button>)}
        </div>
        <p className="muted">The whole tip goes to your partner.</p>
      </div>

      <div className="panel-card">
        <h3>Pay with</h3>
        <label className="option"><input type="radio" name="pay" checked={method === 'cod'} onChange={() => setMethod('cod')}/>
          <span><Banknote size={16}/> <strong>Cash on delivery</strong><br/><small>Pay the rider when your food arrives</small></span></label>
        <label className="option"><input type="radio" name="pay" checked={method === 'wallet'} onChange={() => setMethod('wallet')}/>
          <span><Wallet size={16}/> <strong>Demo wallet</strong><br/><small>Balance {money(preview.wallet_balance_paise)}</small></span></label>
        {lowWallet && <p role="alert">Your wallet balance is too low for this order. Choose cash on delivery.</p>}
        {method === 'wallet' && <label className="tick"><input type="checkbox" checked={door} onChange={e => setDoor(e.target.checked)}/>
          Leave it at my door (the rider still needs your handover code)</label>}
      </div>

      <div className="panel-card bill">
        <h3>Bill</h3>
        <div className="bill-row"><span>Meals</span><span>{money(preview.bill.items_paise)}</span></div>
        {!!preview.bill.packaging_paise && <div className="bill-row"><span>Packaging</span><span>{money(preview.bill.packaging_paise)}</span></div>}
        <div className="bill-row"><span>Delivery ({preview.distance_km} km)</span><span>{money(preview.bill.delivery_fee_paise)}</span></div>
        <div className="bill-row"><span>Platform fee</span><span>{money(preview.bill.platform_fee_paise)}</span></div>
        <div className="bill-row"><span>GST (5%)</span><span>{money(preview.bill.gst_paise)}</span></div>
        {!!tip && <div className="bill-row"><span>Tip</span><span>{money(tip)}</span></div>}
        <div className="bill-row total"><span>To pay</span><span>{money(preview.payable_paise)}</span></div>
      </div>
    </>}

    {error && <p role="alert" className="notice">{error}</p>}
    <div className="sticky-action">
      <button className="primary-btn wide" disabled={!preview || busy || !!lowWallet || !!incomplete || !preview.mobile_verified} onClick={place}>
        {busy ? 'Placing order…' : preview ? `Place order · ${money(preview.payable_paise)}` : 'Choose an address'}</button>
      <p className="muted">Demo only: no real payment or delivery.</p>
    </div>
  </section>;
}
