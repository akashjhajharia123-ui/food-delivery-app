import Image from 'next/image';
import { useState } from 'react';
import { ArrowRight, Check, Search } from 'lucide-react';
import { meals } from './menu';

// Keep this walkthrough isolated from real sign-in until the API is integrated.
export function LoginPreview({ method, onExplore }: { method: 'mobile' | 'email'; onExplore: () => void }) {
  const mobile = method === 'mobile';
  const [code, setCode] = useState('');
  const [entered, setEntered] = useState('');
  const [error, setError] = useState('');
  const [open, setOpen] = useState(false);
  const send = () => {
    const random = crypto.getRandomValues(new Uint32Array(1))[0];
    setCode(String(100000 + random % 900000));
  };

  if (code) return <div className="flow">
    <p className="eyebrow">Mobile preview</p>
    <h1>Enter your code</h1>
    <p className="subtitle">Open the demo inbox below to find your six-digit code.</p>
    <form onSubmit={event => {
      event.preventDefault();
      if (entered === code) onExplore();
      else setError('Check the six digits in your demo inbox.');
    }}>
      <label htmlFor="otp">One-time code</label>
      <input className="field" id="otp" autoFocus inputMode="numeric" autoComplete="off"
        placeholder="000000" value={entered} onChange={e => {
          setError('');
          setEntered(e.target.value.replace(/\D/g, '').slice(0, 6));
        }} />
      {error && <p className="error" role="alert">{error}</p>}
      <button className="action primary" disabled={entered.length !== 6}>Verify demo code</button>
    </form>
    <button className="guest" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? 'Hide demo inbox' : 'Open demo inbox'}
    </button>
    {open && <p className="receipt" role="status">Your MealLane demo code is <strong>{code}</strong></p>}
  </div>;

  return <div className="flow">
    <p className="eyebrow">Sign-in preview</p>
    <h1>{mobile ? 'Your mobile number' : 'Sign in with email'}</h1>
    <p className="subtitle">{mobile
      ? 'Try the sample number below. The code stays in this browser.'
      : 'Use the sample account below to explore the menu.'}</p>
    <div className="form-fields">
      {mobile ? <>
        <label htmlFor="sample-phone">Mobile number</label>
        <div className="field flex items-center gap-4">
          <span className="prefix">+91</span><input id="sample-phone" readOnly value="98765 43210" />
        </div>
      </> : <>
        <label htmlFor="sample-email">Email address</label>
        <input className="field" id="sample-email" readOnly value="riya@example.com" />
        <label htmlFor="sample-password">Password</label>
        <input className="field" id="sample-password" readOnly value="••••••••••••" />
      </>}
      <button className="action primary" onClick={mobile ? send : onExplore}>
        {mobile ? 'Send demo code' : 'Continue with demo account'} <ArrowRight size={19} />
      </button>
    </div>
  </div>;
}

export function MenuPreview({ guest, selected, onSelect }: {
  guest: boolean; selected: number; onSelect: (index: number) => void;
}) {
  const [query, setQuery] = useState('');
  const matches = meals.map((meal, i) => ({ ...meal, i })).filter(meal =>
    meal.name.toLowerCase().includes(query.trim().toLowerCase()));
  return <div className="flow">
    <p className="eyebrow">{guest ? 'Browsing as guest' : 'Demo account · Riya'}</p>
    <h1>On the menu</h1>
    <p className="subtitle">Choose a meal to preview it.</p>
    <label className="field search flex items-center gap-3">
      <Search size={20} /><input type="search" aria-label="Search sample meals" placeholder="Search meals"
        value={query} onChange={e => setQuery(e.target.value)} />
    </label>
    <div className="grid gap-3">
      {matches.map(meal => <button key={meal.name} className="item flex items-center gap-3" aria-pressed={selected === meal.i}
        onClick={() => onSelect(meal.i)}>
        <Image src={meal.photo} alt="" width={56} height={56} className="size-14 rounded-xl object-cover" unoptimized />
        <span className="grow">{meal.name}<small>{meal.kitchen} · ₹{meal.price}</small></span>
        {selected === meal.i && <Check size={20} color="var(--red)" />}
      </button>)}
      {!matches.length && <p role="status">No sample meals match. <button className="guest" onClick={() => setQuery('')}>Clear search</button></p>}
    </div>
  </div>;
}
