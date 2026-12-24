'use client';

import Image from 'next/image';
import { useState } from 'react';
import { meals } from './menu';
import type { User } from './lib/api';

// What a person sees after signing in or choosing guest. The real menu comes in a later step.
export function MenuPreview({ user, note, selected, onSelect, onSignIn, onSignOut }: {
  user: User | null; note?: string; selected: number; onSelect: (i: number) => void;
  onSignIn: () => void; onSignOut: () => void;
}) {
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();
  const matches = meals.map((meal, i) => ({ ...meal, i }))
    .filter(meal => !q || meal.name.toLowerCase().includes(q) || meal.category.toLowerCase().includes(q));

  return <div>
    <header className="heading">
      <h1 tabIndex={-1}>{user ? !user.name ? "You’re in!" : `Hi, ${user.name.split(' ')[0]}` : 'Browsing as guest'}</h1>
      <p className="subtitle">{user ? 'You’re signed in. Here’s what’s cooking today.' : 'Sign in when you’re ready to order.'}</p>
    </header>
    {note && <p className="notice" role="status">{note}</p>}
    <input type="search" className="field" aria-label="Search meals" placeholder="Search meals"
      value={query} onChange={e => setQuery(e.target.value)} />
    <ul className="meals">
      {matches.map(meal => <li key={meal.name}>
        <button type="button" className="meal" aria-pressed={selected === meal.i} onClick={() => onSelect(meal.i)}>
          <Image src={meal.photo} alt="" width={56} height={56} unoptimized />
          <span><strong>{meal.name}</strong><small>{meal.kitchen}</small></span>
          <span className="price">₹{meal.price}</span>
        </button>
      </li>)}
    </ul>
    {!matches.length && <p role="status" className="hint">No meals match “{query}”.</p>}
    {user ? <button className="action secondary" onClick={onSignOut}>Sign out</button>
      : <button className="action primary" onClick={onSignIn}>Sign in to order</button>}
  </div>;
}
