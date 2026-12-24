'use client';

import { useEffect, useState } from 'react';
import { ArrowLeft, Bell, Download, Gift, MapPin, Trash2, UserRound, Wallet } from 'lucide-react';
import { account, money, showTime, rules, type Address, type DeletionRequest, type Notice, type Recipient, type User, type WalletEntry } from '../lib/api';
import { AddressForm } from './address-form';
import { ContactLink } from './contact';

const REASONS: Record<string, string> = { order_payment: 'Paid for an order', refund: 'Refund', admin_adjust: 'Added by Bitezy' };
const day = showTime;

export function Account({ user, onBack, onUser, onOpenOrder }: {
  user: User; onBack: () => void; onUser: (u: User) => void; onOpenOrder: (id: string) => void;
}) {
  const [name, setName] = useState(user.name ?? '');
  const [addresses, setAddresses] = useState<Address[]>([]);
  const [editing, setEditing] = useState<string | 'new' | null>(null);
  const [wallet, setWallet] = useState<{ balance_paise: number; transactions: WalletEntry[] } | null>(null);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [deletion, setDeletion] = useState<DeletionRequest>(null);
  const [recipients, setRecipients] = useState<Recipient[]>([]);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    account.addresses().then(r => r.ok && setAddresses(r.data));
    account.wallet().then(r => r.ok && setWallet(r.data));
    account.deletion().then(r => r.ok && setDeletion(r.data));
    account.recipients().then(r => r.ok && setRecipients(r.data));
    account.notices().then(r => { if (r.ok) { setNotices(r.data.items); if (r.data.unread) account.readNotices(); } });
  }, []);

  async function run<T>(work: Promise<{ ok: true; data: T } | { ok: false; message: string }>, done: (data: T) => void, success = '') {
    setBusy(true); setMessage('');
    const res = await work;
    setBusy(false);
    if (res.ok) { done(res.data); if (success) setMessage(success); } else setMessage(res.message);
  }
  async function download() {
    await run(account.exportData(), data => {
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
      const a = Object.assign(document.createElement('a'), { href: url, download: 'bitezy-my-data.json' });
      a.click(); URL.revokeObjectURL(url);
    }, 'Your data was downloaded.');
  }

  return <section className="page account" aria-labelledby="account-title">
    <button className="link back-link" onClick={onBack}><ArrowLeft size={16}/> Back to menu</button>
    <h2 id="account-title">Account</h2>
    {message && <p role="status" className="notice">{message}</p>}

    <div className="panel-card">
      <h3><UserRound size={18}/> Profile</h3>
      <form className="inline-form" onSubmit={e => { e.preventDefault();
        run(account.saveName(name.trim()), d => onUser(d.user), 'Name saved.'); }}>
        <label>Name<input value={name} maxLength={60} onChange={e => setName(e.target.value)}/></label>
        <button className="primary-btn" disabled={busy || !rules.isValidName(name) || name.trim() === user.name}>Save</button>
      </form>
      <ContactLink onUser={onUser}/>
      {user.email && <details className="password-box">
        <summary>Change password</summary>
        <form className="email-form" onSubmit={e => { e.preventDefault();
          const f = new FormData(e.currentTarget);
          run(account.changePassword(String(f.get('current')), String(f.get('next'))), d => { onUser(d.user); (e.target as HTMLFormElement).reset(); },
            'Password changed. Your other devices were signed out.'); }}>
          <label>Current password<input name="current" type="password" required autoComplete="current-password"/></label>
          <label>New password<input name="next" type="password" required minLength={8} maxLength={72} autoComplete="new-password"/></label>
          <button className="secondary-btn" disabled={busy}>Save new password</button>
        </form>
      </details>}
    </div>

    <div className="panel-card">
      <h3><MapPin size={18}/> Saved addresses</h3>
      {addresses.map(a => editing === a._id ?
        <AddressForm key={a._id} initial={a} busy={busy} onCancel={() => setEditing(null)}
          onSave={v => run(account.editAddress(a._id, v), d => { setAddresses(d); setEditing(null); }, 'Address updated.')}/> :
        <div className="address-row" key={a._id}>
          <span><strong>{a.label}</strong>{a.is_default && <small> · Default</small>}<br/><small>{a.line}{a.landmark ? ', ' + a.landmark : ''}</small></span>
          <span className="row-actions">
            {!a.is_default && <button className="link" disabled={busy} onClick={() => run(account.makeDefault(a._id), setAddresses)}>Make default</button>}
            <button className="link" onClick={() => setEditing(a._id)}>Edit</button>
            <button className="link danger" aria-label={'Delete ' + a.label} disabled={busy}
              onClick={() => confirm('Delete this address?') && run(account.deleteAddress(a._id), setAddresses)}><Trash2 size={15}/></button>
          </span>
        </div>)}
      {editing === 'new' ? <AddressForm busy={busy} onCancel={() => setEditing(null)}
          onSave={v => run(account.addAddress(v), d => { setAddresses(d); setEditing(null); }, 'Address saved.')}/>
        : addresses.length < 10 && <button className="link" onClick={() => setEditing('new')}>+ Add an address</button>}
    </div>

    {!!recipients.length && <div className="panel-card">
      <h3><Gift size={18}/> People you order for</h3>
      {recipients.map(r => <div className="address-row" key={r.phone}><span><strong>{r.name}</strong><br/><small>{r.phone}</small></span>
        <button className="link danger" aria-label={'Forget ' + r.name} disabled={busy}
          onClick={() => run(account.forgetRecipient(r.phone), setRecipients)}><Trash2 size={15}/></button></div>)}
    </div>}

    <div className="panel-card">
      <h3><Wallet size={18}/> Demo wallet</h3>
      {wallet && <>
        <p className="balance">{money(wallet.balance_paise)}</p>
        <p className="muted">Refunds come here. You can pay for orders with it. Demo money only.</p>
        {wallet.transactions.map(t => <div className="bill-row" key={t._id}>
          <span>{REASONS[t.reason] ?? t.reason}<small>{day(t.created_at)}</small></span>
          <span className={t.type}>{t.type === 'credit' ? '+' : '−'}{money(t.amount_paise)}</span></div>)}
      </>}
    </div>

    <div className="panel-card">
      <h3><Bell size={18}/> Updates</h3>
      {!notices.length && <p className="muted">No updates yet.</p>}
      {notices.slice(0, 15).map(n => <div className={'notice-row' + (n.read ? '' : ' unread')} key={n._id}>
        <span><strong>{n.title}</strong><small>{n.body} · {day(n.created_at)}</small></span>
        {n.order_id && <button className="link" onClick={() => onOpenOrder(n.order_id!)}>View</button>}</div>)}
    </div>

    <div className="panel-card">
      <h3>Your data</h3>
      <p className="muted">Download everything Bitezy stores about you, or ask us to delete your account.</p>
      <div className="row-actions">
        <button className="secondary-btn" disabled={busy} onClick={download}><Download size={15}/> Download my data</button>
        {deletion && ['pending', 'in_review'].includes(deletion.status) ?
          <span className="muted">Deletion requested on {day(deletion.created_at)}. We'll finish by {day(deletion.due_at)}.</span> :
          <button className="link danger" disabled={busy} onClick={() => confirm('Ask Bitezy to delete your account? This cannot be undone once completed.')
            && run(account.requestDeletion(), setDeletion, 'Deletion requested. An admin will complete it within 30 days.')}>Delete my account</button>}
      </div>
    </div>
  </section>;
}
