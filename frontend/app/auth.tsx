'use client';

import { useEffect, useRef, useState } from 'react';
import { Eye, EyeOff, Mail, Smartphone } from 'lucide-react';
import { api, rules, type ApiFail, type User } from './lib/api';

export type Screen =
  | { name: 'welcome' } | { name: 'phone' } | { name: 'otp'; phone: string }
  | { name: 'profile'; phone: string } | { name: 'email'; tab: 'signin' | 'create' }
  | { name: 'check-email'; email: string } | { name: 'forgot' } | { name: 'reset'; token: string }
  | { name: 'guest' } | { name: 'home'; user: User; note?: string };

type Go = (screen: Screen) => void;

// ---------- small shared pieces ----------

function Heading({ title, text }: { title: string; text?: React.ReactNode }) {
  return <header className="heading">
    <h1 tabIndex={-1}>{title}</h1>
    {text && <p className="subtitle">{text}</p>}
  </header>;
}

function Alert({ error }: { error: { message: string } | null }) {
  return <p className="alert" role="alert" hidden={!error}>{error?.message}</p>;
}

function Submit({ busy, disabled, children }: { busy: boolean; disabled?: boolean; children: React.ReactNode }) {
  return <button type="submit" className="action primary" disabled={busy || disabled} aria-busy={busy}>
    {busy ? <span className="spinner" aria-hidden="true" /> : null}{children}
  </button>;
}

function Password({ id, label, value, onChange, autoComplete, hint }: {
  id: string; label: string; value: string; onChange: (v: string) => void; autoComplete: string; hint?: string;
}) {
  const [shown, setShown] = useState(false);
  return <div className="field-group">
    <label htmlFor={id}>{label}</label>
    <div className="input-wrap">
      <input id={id} className="field" type={shown ? 'text' : 'password'} value={value} maxLength={128}
        autoComplete={autoComplete} aria-describedby={hint ? id + '-hint' : undefined} required
        onChange={e => onChange(e.target.value)} />
      <button type="button" className="eye" aria-label={shown ? 'Hide password' : 'Show password'}
        aria-pressed={shown} onClick={() => setShown(!shown)}>{shown ? <EyeOff size={19} /> : <Eye size={19} />}</button>
    </div>
    {hint && <p className="hint" id={id + '-hint'}>{hint}</p>}
  </div>;
}

function Consent({ terms, setTerms, offers, setOffers }: {
  terms: boolean; setTerms: (v: boolean) => void; offers: boolean; setOffers: (v: boolean) => void;
}) {
  return <div className="consent">
    <label className="check"><input type="checkbox" checked={terms} required onChange={e => setTerms(e.target.checked)} />
      <span>I agree to the <a href="#terms">Terms</a> and <a href="#privacy">Privacy Policy</a></span></label>
    <label className="check"><input type="checkbox" checked={offers} onChange={e => setOffers(e.target.checked)} />
      <span>Send me offers and updates (optional)</span></label>
  </div>;
}

function useFocusHeading() {
  // Moves keyboard and screen-reader focus to the new screen's title.
  useEffect(() => { document.querySelector<HTMLElement>('.content h1')?.focus({ preventScroll: true }); }, []);
}

function useSeconds(until: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (until <= now) return;
    const timer = window.setTimeout(() => setNow(Date.now()), 250);
    return () => window.clearTimeout(timer);
  }, [until, now]);
  return Math.max(0, Math.ceil((until - now) / 1000));
}

const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

// ---------- 1. Welcome ----------

export function Welcome({ go }: { go: Go }) {
  return <>
    <Heading title="Hungry? Let’s get you in." text="Sign in, or explore meals as a guest." />
    <div className="stack">
      <button className="action primary" onClick={() => go({ name: 'phone' })}><Smartphone size={20} /> Continue with mobile</button>
      <button className="action secondary" onClick={() => go({ name: 'email', tab: 'signin' })}><Mail size={20} /> Continue with email</button>
      <button className="action text" onClick={() => go({ name: 'guest' })}>Explore as guest</button>
    </div>
    <p className="legal">By continuing, you agree to our <a href="#terms">Terms</a> and <a href="#privacy">Privacy Policy</a>.</p>
  </>;
}

// ---------- 2. Mobile number ----------

export function PhoneStep({ go, initial }: { go: Go; initial?: string }) {
  useFocusHeading();
  const [digits, setDigits] = useState(initial ?? '');
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFail | null>(null);
  const valid = rules.isValidPhone(digits);
  const showInvalid = touched && digits.length > 0 && !valid;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!valid || busy) return;
    setBusy(true);
    const res = await api.requestOtp('+91' + digits);
    setBusy(false);
    if (res.ok || res.error_code === 'OTP_COOLDOWN') go({ name: 'otp', phone: digits });
    else setError(res);
  }

  return <form onSubmit={submit} noValidate>
    <Heading title="Your mobile number" text="We’ll text you a 6-digit code to sign in or create your account." />
    <div className="field-group">
      <label htmlFor="phone">Mobile number</label>
      <div className={'input-wrap phone' + (showInvalid ? ' invalid' : '')}>
        <span className="prefix" aria-hidden="true">+91</span>
        <input id="phone" className="field" type="tel" inputMode="numeric" autoComplete="tel-national"
          placeholder="98765 43210" value={rules.formatPhone(digits)} aria-invalid={showInvalid}
          aria-describedby="phone-help" onBlur={() => setTouched(true)}
          onChange={e => { setDigits(rules.phoneDigits(e.target.value)); setError(null); }} />
      </div>
      <p className={'hint' + (showInvalid ? ' bad' : '')} id="phone-help">
        {showInvalid ? 'Enter a valid 10-digit mobile number.' : 'Indian numbers only, for now.'}</p>
    </div>
    <Alert error={error} />
    <Submit busy={busy} disabled={!valid}>Send code</Submit>
    <p className="demo-note">Demo: no real SMS is sent. Open the demo inbox to read the code.</p>
  </form>;
}

// ---------- 3. One-time code ----------

export function OtpStep({ go, phone, onSignedIn }: { go: Go; phone: string; onSignedIn: (u: User) => void }) {
  useFocusHeading();
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFail | null>(null);
  const [resendAt, setResendAt] = useState(() => Date.now() + 30_000);
  const [lockedUntil, setLockedUntil] = useState(0);
  const resendIn = useSeconds(resendAt);
  const lockIn = useSeconds(lockedUntil);
  const input = useRef<HTMLInputElement>(null);
  const locked = lockIn > 0;

  async function verify(value: string) {
    if (busy || value.length !== 6) return;
    setBusy(true);
    const res = await api.verifyOtp('+91' + phone, value);
    setBusy(false);
    if (res.ok) {
      if (res.data.result === 'signed_in') onSignedIn(res.data.user);
      else go({ name: 'profile', phone });
      return;
    }
    setError(res);
    setCode('');
    if (res.error_code === 'OTP_VERIFY_BLOCKED') setLockedUntil(Date.now() + (res.retry_after ?? 900) * 1000);
    else input.current?.focus();
  }

  async function resend() {
    setError(null);
    const res = await api.requestOtp('+91' + phone);
    if (res.ok) setResendAt(Date.now() + res.data.resend_after * 1000);
    else {
      setError(res);
      if (res.retry_after) setResendAt(Date.now() + res.retry_after * 1000);
    }
    input.current?.focus();
  }

  return <form onSubmit={e => { e.preventDefault(); verify(code); }} noValidate>
    <Heading title="Enter the code" text={<>Sent to {rules.maskPhone(phone)}.{' '}
      <button type="button" className="link" onClick={() => go({ name: 'phone' })}>Change number</button></>} />
    <label htmlFor="otp" className="sr-only">6-digit code</label>
    <div className={'otp' + (error && !locked ? ' invalid' : '')} onClick={() => input.current?.focus()}>
      <input id="otp" ref={input} className="otp-input" inputMode="numeric" autoComplete="one-time-code"
        maxLength={6} value={code} disabled={locked || busy} autoFocus aria-invalid={!!error}
        onChange={e => {
          const next = e.target.value.replace(/\D/g, '').slice(0, 6);
          setCode(next); setError(null);
          if (next.length === 6) verify(next);
        }} />
      {Array.from({ length: 6 }, (_, i) => <span key={i} aria-hidden="true"
        className={'box' + (i === Math.min(code.length, 5) && !locked ? ' current' : '') + (code[i] ? ' filled' : '')}>{code[i] ?? ''}</span>)}
    </div>
    <Alert error={error} />
    {locked
      ? <button type="button" className="action secondary" onClick={() => go({ name: 'email', tab: 'signin' })}>
          <Mail size={20} /> Sign in with email instead</button>
      : <Submit busy={busy} disabled={code.length !== 6}>Verify</Submit>}
    <p className="resend">
      {locked ? `You can try mobile again in ${clock(lockIn)}.`
        : resendIn > 0 ? `Resend code in ${clock(resendIn)}`
        : <button type="button" className="link" onClick={resend}>Resend code</button>}
    </p>
  </form>;
}

// ---------- 4. New mobile user: name and consent ----------

export function ProfileStep({ go, phone, onSignedIn }: { go: Go; phone: string; onSignedIn: (u: User) => void }) {
  useFocusHeading();
  const [name, setName] = useState('');
  const [terms, setTerms] = useState(false);
  const [offers, setOffers] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFail | null>(null);
  const expired = error?.error_code === 'REGISTRATION_EXPIRED';

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (!rules.isValidName(name)) return setError({ ok: false, error_code: 'INVALID_NAME', message: 'Enter your name using letters only.' });
    if (!terms) return setError({ ok: false, error_code: 'TERMS_REQUIRED', message: 'Accept the Terms and Privacy Policy to create your account.' });
    setBusy(true);
    const res = await api.registerMobile(name.trim(), terms, offers);
    setBusy(false);
    if (res.ok) onSignedIn(res.data.user);
    else setError(res);
  }

  return <form onSubmit={submit} noValidate>
    <Heading title="Welcome to Bitezy!" text={`${rules.maskPhone(phone)} is verified. One last step.`} />
    <div className="field-group">
      <label htmlFor="name">Your name</label>
      <input id="name" className="field" autoComplete="name" maxLength={60} value={name} disabled={expired}
        onChange={e => { setName(e.target.value); setError(null); }} />
    </div>
    <Consent terms={terms} setTerms={v => { setTerms(v); setError(null); }} offers={offers} setOffers={setOffers} />
    <Alert error={error} />
    {expired
      ? <button type="button" className="action primary" onClick={() => go({ name: 'phone' })}>Verify number again</button>
      : <Submit busy={busy}>Create account</Submit>}
  </form>;
}

// ---------- 5. Email: sign in or create account ----------

export function EmailStep({ go, tab, onSignedIn }: { go: Go; tab: 'signin' | 'create'; onSignedIn: (u: User) => void }) {
  useFocusHeading();
  const creating = tab === 'create';
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [terms, setTerms] = useState(false);
  const [offers, setOffers] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFail | null>(null);
  const fail = (error_code: string, message: string) => setError({ ok: false, error_code, message });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (creating && !rules.isValidName(name)) return fail('INVALID_NAME', 'Enter your name using letters only.');
    if (!rules.isValidEmail(email)) return fail('INVALID_EMAIL', 'Enter a valid email address.');
    if (creating) {
      const problem = rules.passwordProblem(password);
      if (problem) return fail('WEAK_PASSWORD', problem);
      if (!terms) return fail('TERMS_REQUIRED', 'Accept the Terms and Privacy Policy to create your account.');
    } else if (!password) return fail('PASSWORD_REQUIRED', 'Enter your password.');
    setBusy(true);
    if (creating) {
      const res = await api.emailRegister(name.trim(), email, password, terms, offers);
      setBusy(false);
      if (res.ok) go({ name: 'check-email', email: res.data.email });
      else setError(res);
    } else {
      const res = await api.emailSignIn(email, password);
      setBusy(false);
      if (res.ok) onSignedIn(res.data.user);
      else { setError(res); setPassword(''); }
    }
  }

  const switchTab = (next: 'signin' | 'create') => { setError(null); go({ name: 'email', tab: next }); };

  return <form onSubmit={submit} noValidate>
    <Heading title={creating ? 'Create your account' : 'Sign in with email'} />
    <div className="tabs" role="tablist" aria-label="Account">
      <button type="button" role="tab" aria-selected={!creating} onClick={() => switchTab('signin')}>Sign in</button>
      <button type="button" role="tab" aria-selected={creating} onClick={() => switchTab('create')}>Create account</button>
    </div>
    {creating && <div className="field-group">
      <label htmlFor="full-name">Your name</label>
      <input id="full-name" className="field" autoComplete="name" maxLength={60} value={name} onChange={e => setName(e.target.value)} />
    </div>}
    <div className="field-group">
      <label htmlFor="email">Email address</label>
      <input id="email" className="field" type="email" autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} />
    </div>
    <Password id="password" label="Password" value={password} onChange={setPassword}
      autoComplete={creating ? 'new-password' : 'current-password'} hint={creating ? 'At least 8 characters.' : undefined} />
    {!creating && <button type="button" className="link forgot" onClick={() => go({ name: 'forgot' })}>Forgot password?</button>}
    {creating && <Consent terms={terms} setTerms={setTerms} offers={offers} setOffers={setOffers} />}
    <Alert error={error} />
    <Submit busy={busy}>{creating ? 'Create account' : 'Sign in'}</Submit>
    {!creating && <p className="demo-note">Demo account: riya@example.com, password bitezy-demo-pass</p>}
  </form>;
}

export function CheckEmail({ email, go }: { email: string; go: Go }) {
  useFocusHeading();
  return <>
    <Heading title="Check your inbox" text={<>We sent a verification link to <strong>{email}</strong>. Open it to finish creating your account.</>} />
    <button className="action secondary" onClick={() => go({ name: 'email', tab: 'signin' })}>Back to sign in</button>
    <p className="demo-note">Demo: open the demo inbox below to find the link.</p>
  </>;
}

// ---------- 6. Forgot and reset password ----------

export function ForgotStep({ go }: { go: Go }) {
  useFocusHeading();
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<ApiFail | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!rules.isValidEmail(email)) return setError({ ok: false, error_code: 'INVALID_EMAIL', message: 'Enter a valid email address.' });
    setBusy(true);
    const res = await api.forgotPassword(email);
    setBusy(false);
    if (res.ok) setSent(true); else setError(res);
  }

  if (sent) return <>
    <Heading title="Check your inbox" text="If an account exists for this email, we’ve sent a reset link. It works once and expires in 15 minutes." />
    <button className="action secondary" onClick={() => go({ name: 'email', tab: 'signin' })}>Back to sign in</button>
  </>;

  return <form onSubmit={submit} noValidate>
    <Heading title="Reset your password" text="Enter your account email and we’ll send you a link to choose a new password." />
    <div className="field-group">
      <label htmlFor="reset-email">Email address</label>
      <input id="reset-email" className="field" type="email" autoComplete="email" value={email}
        onChange={e => { setEmail(e.target.value); setError(null); }} />
    </div>
    <Alert error={error} />
    <Submit busy={busy}>Send reset link</Submit>
  </form>;
}

export function ResetStep({ token, go, onSignedIn }: { token: string; go: Go; onSignedIn: (u: User, note: string) => void }) {
  useFocusHeading();
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFail | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const problem = rules.passwordProblem(password);
    if (problem) return setError({ ok: false, error_code: 'WEAK_PASSWORD', message: problem });
    setBusy(true);
    const res = await api.resetPassword(token, password);
    setBusy(false);
    if (res.ok) onSignedIn(res.data.user, 'Password changed. Your other devices were signed out.');
    else setError(res);
  }

  const dead = error?.error_code === 'LINK_INVALID';
  return <form onSubmit={submit} noValidate>
    <Heading title="Choose a new password" text="You’ll stay signed in here. Other devices will be signed out." />
    <Password id="new-password" label="New password" value={password} onChange={v => { setPassword(v); setError(null); }}
      autoComplete="new-password" hint="At least 8 characters." />
    <Alert error={error} />
    {dead ? <button type="button" className="action primary" onClick={() => go({ name: 'forgot' })}>Request a new link</button>
      : <Submit busy={busy}>Save password</Submit>}
  </form>;
}
