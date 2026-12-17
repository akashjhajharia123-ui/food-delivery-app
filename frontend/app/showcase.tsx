'use client';

import Image from 'next/image';
import { useEffect, useRef, useState } from 'react';
import { Brand } from './brand';
import { meals } from './menu';

// The food photo carousel. It moves every 4 seconds, stops while a finger,
// mouse or keyboard is on it, and never moves on its own for people who turn off motion.
export function Showcase({ selected, onSelect }: { selected: number; onSelect: (index: number) => void }) {
  const [paused, setPaused] = useState(false);
  const touchStart = useRef<number | null>(null);
  const dish = meals[selected];
  const go = (index: number) => onSelect((index + meals.length) % meals.length);

  useEffect(() => {
    if (paused || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const timer = window.setTimeout(() => go(selected + 1), 4000);
    return () => window.clearTimeout(timer);
  });

  return <section className="showcase" aria-label="Featured meals" aria-roledescription="carousel"
    onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}
    onFocus={() => setPaused(true)} onBlur={() => setPaused(false)}
    onTouchStart={e => { setPaused(true); touchStart.current = e.touches[0].clientX; }}
    onTouchEnd={e => {
      const start = touchStart.current;
      touchStart.current = null;
      if (start !== null) {
        const moved = e.changedTouches[0].clientX - start;
        if (Math.abs(moved) > 40) go(selected + (moved < 0 ? 1 : -1));
      }
    }}>
    <div className="frame">
    {meals.map((meal, i) => <Image key={meal.photo} src={meal.photo} alt="" fill unoptimized priority={i === 0}
      sizes="(max-width: 760px) 100vw, 50vw" className={'photo' + (i === selected ? ' on' : '')} />)}
    <div className="showcase-top"><Brand /></div>
    <div className="showcase-bottom">
      <div aria-live={paused ? 'polite' : 'off'} aria-atomic="true">
        <p className="dish">{dish.name}</p>
        <p className="kitchen">{dish.kitchen}, ₹{dish.price}</p>
      </div>
      <div className="dots" role="group" aria-label="Choose a meal">
        {meals.map((meal, i) => <button key={meal.name} type="button" aria-label={'Show ' + meal.name}
          aria-pressed={selected === i} onClick={() => go(i)} />)}
      </div>
    </div>
    </div>
  </section>;
}
