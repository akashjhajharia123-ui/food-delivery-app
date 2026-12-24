'use client';

import { useEffect, useState } from 'react';
import { Check, Inbox, Mail, Smartphone } from 'lucide-react';
import { account, liveMobile, type ContactStatus, type User } from '../lib/api';

// Add a verified mobile (6-digit code) or an email (one-time link) to the signed-in account.
// Messages are simulated: the "Demo inbox" button shows what would have been sent.
export function ContactLink({ only, onUser }: { only?: 'phone'; onUser: (u: User) => void }) {
  const [status, setStatus] = useState<ContactStatus | null>(null);
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [inbox, setInbox] = useState<{ channel: 'sms' | 'email'; to: string; body: string; token?: string }[] | null>(null);
  const [message, setMessage] = useState('');
  const [changing, setChanging] = useState<'phone' | 'email' | null>(null);
  const [current, setCurrent] = useState('');
  const [busy, setBusy] = useState(false);
  const refresh = () => account.contactStatus().then(r => r.ok && setStatus(r.data));
  useEffect(() => { refresh(); }, []);

  async function act<T>(work: Promise<{ ok: true; data: T } | { ok: false; message: string }>, done: (d: T) => void) {
    setBusy(true); setMessage('');
    const res = await work;
    setBusy(false);
    if (res.ok) done(res.data); else setMessage(res.message);
  }
  const showInbox = () => act(account.contactInbox(), setInbox);
  const signedIn = (d: { user: User }, note: string) => { onUser(d.user); setInbox(null); setCode(''); setMessage(note); refresh(); };
  if (!status) return null;

  return <div className="contact">
    <div className="contact-row">
      <Smartphone size={17}/>
      {status.phone_verified && changing !== 'phone' ? <span><strong>{status.phone}</strong> <em className="ok"><Check size={13}/>Verified</em>
          {only !== 'phone' && <button className="link change" onClick={() => setChanging('phone')}>Change</button>}</span>
        : status.pending_phone ? <form className="inline-form" onSubmit={e => { e.preventDefault();
            act(account.verifyPhone(code), d => signedIn(d, 'Mobile number verified.')); }}>
            <label>Code sent to {status.pending_phone}<input value={code} inputMode="numeric" maxLength={6} autoComplete="one-time-code"
              placeholder="6-digit code" onChange={e => setCode(e.target.value.replace(/\D/g, ''))}/></label>
            <button className="primary-btn" disabled={busy || code.length !== 6}>Verify</button>
          </form>
        : <form className="email-form" onSubmit={e => { e.preventDefault();
            act(account.addPhone(phone, changing === 'phone' ? current : undefined), () => { setChanging(null); setCurrent(''); refresh(); }); }}>
            <label>{changing === 'phone' ? 'New mobile number' : 'Mobile number'}<input value={phone} inputMode="tel" maxLength={16}
              placeholder="98765 43210" onChange={e => setPhone(e.target.value)}/></label>
            {changing === 'phone' && status.has_password && <label>Current password<input type="password" value={current}
              autoComplete="current-password" onChange={e => setCurrent(e.target.value)}/></label>}
            <span className="row-actions"><button className="primary-btn" disabled={busy || phone.replace(/\D/g, '').length < 10}>Send code</button>
              {changing === 'phone' && <button type="button" className="link" onClick={() => setChanging(null)}>Cancel</button>}</span>
          </form>}
    </div>
    {status.pending_phone && !status.phone_verified && <p className="row-actions">
      <button className="link" disabled={busy} onClick={() => act(account.addPhone(status.pending_phone!), () => setMessage('New code sent.'))}>Send again</button>
      {liveMobile && <button className="link" onClick={showInbox}><Inbox size={14}/> Demo inbox</button>}</p>}

    {only !== 'phone' && <div className="contact-row">
      <Mail size={17}/>
      {status.email && changing !== 'email' && !status.pending_email ? <span><strong>{status.email}</strong>
          <button className="link change" onClick={() => setChanging('email')}>Change</button></span>
        : status.pending_email ? <span>We sent a link to <strong>{status.pending_email}</strong>.{' '}
            {liveMobile && <button className="link" onClick={showInbox}>Open demo inbox</button>}</span>
        : <form className="email-form" onSubmit={e => { e.preventDefault();
            act(account.addEmail(email, password, changing === 'email' ? current : undefined), () => { setChanging(null); setCurrent(''); refresh(); }); }}>
            <label>{changing === 'email' ? 'New email' : 'Email'}<input type="email" value={email} maxLength={120} placeholder="you@example.com" onChange={e => setEmail(e.target.value)}/></label>
            {changing === 'email' && <label>Current password<input type="password" value={current} autoComplete="current-password"
              onChange={e => setCurrent(e.target.value)}/></label>}
            {!status.has_password && <label>Password for email sign-in<input type="password" value={password} minLength={8} maxLength={72}
              autoComplete="new-password" onChange={e => setPassword(e.target.value)}/></label>}
            <span className="row-actions"><button className="secondary-btn" disabled={busy || !email.includes('@') || (!status.has_password && password.length < 8)}>Send link</button>
              {changing === 'email' && <button type="button" className="link" onClick={() => setChanging(null)}>Cancel</button>}</span>
          </form>}
    </div>}

    {inbox && <div className="demo-box" role="region" aria-label="Demo inbox">
      <strong>Demo inbox</strong> <small>Simulated messages. Nothing was really sent.</small>
      {!inbox.length && <p className="muted">No messages yet.</p>}
      {inbox.map((m, i) => <div key={i} className="demo-msg"><small>{m.channel === 'sms' ? 'Text to' : 'Email to'} {m.to}</small><p>{m.body}</p>
        {m.token && <button className="primary-btn" disabled={busy}
          onClick={() => act(account.verifyEmail(m.token!), d => signedIn(d, 'Email added. You can now sign in with it too.'))}>Confirm email</button>}
      </div>)}
      <button className="link" onClick={() => setInbox(null)}>Close inbox</button>
    </div>}
    {message && <p role="status" className="notice">{message}</p>}
  </div>;
}
