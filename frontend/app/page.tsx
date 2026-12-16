'use client';

import Image from 'next/image';
import { useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, CircleHelp, Mail, Smartphone, X } from 'lucide-react';
import { Brand, Slice } from './brand';
import { meals } from './menu';
import { LoginPreview, MenuPreview } from './preview';

type Screen = 'welcome' | 'mobile' | 'email' | 'guest' | 'sample';

function Showcase({ selected, onSelect }: { selected: number; onSelect: (index: number) => void }) {
  const dish = meals[selected];
  const move = (amount: number) => onSelect((selected + amount + meals.length) % meals.length);

  return <section aria-label="Featured meals" aria-roledescription="carousel" className="showcase">
    <Image src={dish.photo} alt="" fill unoptimized priority className="object-cover" />
    <Brand />
    <div className="showcase-bottom">
      <div className="flex items-end justify-between gap-3">
        <div aria-live="polite" aria-atomic="true">
          <h2>{dish.name}</h2>
          <p>{dish.kitchen} <span>·</span> ₹{dish.price}</p>
        </div>
        <div className="arrows flex gap-2.5">
          <button type="button" aria-label="Previous meal" onClick={() => move(-1)}><ChevronLeft /></button>
          <button type="button" aria-label="Next meal" onClick={() => move(1)}><ChevronRight /></button>
        </div>
      </div>
      <div className="positions flex gap-2">
        {meals.map((meal, i) => <button key={meal.name} aria-label={'Show ' + meal.name}
          aria-pressed={selected === i} onClick={() => onSelect(i)} />)}
      </div>
    </div>
  </section>;
}

function About() {
  const dialog = useRef<HTMLDialogElement>(null);
  return <footer>
    <button className="quiet inline-flex items-center gap-2" onClick={() => dialog.current?.showModal()}>
      <CircleHelp size={16} /> How this demo works
    </button>
    <dialog ref={dialog} aria-labelledby="about-heading">
      <button className="close" aria-label="Close" onClick={() => dialog.current?.close()}><X size={21} /></button>
      <h2 id="about-heading">Try MealLane</h2>
      <p>Choose mobile or email to see the sign-in screens with a sample account. You can also browse as a guest.</p>
      <p>This preview runs in your browser. It sends no messages, stores no credentials and places no orders. Refresh to start over.</p>
    </dialog>
  </footer>;
}

export default function Home() {
  const [screen, setScreen] = useState<Screen>('welcome');
  const [selected, setSelected] = useState(0);
  const home = () => setScreen('welcome');
  return <main className="shell">
    <Showcase selected={selected} onSelect={setSelected} />
    <section className="panel" aria-label="Customer welcome">
      {screen !== 'welcome' && <button className="back inline-flex items-center gap-2" onClick={home}>
        <ArrowLeft size={18} /> Back to welcome
      </button>}
      <div className="content" key={screen}>
        {screen === 'welcome' && <>
          <Slice />
          <h1>Let’s eat<span>!</span></h1>
          <p className="subtitle">Sign in or create an account to get started.</p>
          <div className="actions grid gap-3.5">
            <button className="action primary" onClick={() => setScreen('mobile')}>
              <Smartphone size={21} /> Continue with mobile
            </button>
            <button className="action secondary" onClick={() => setScreen('email')}>
              <Mail size={21} /> Continue with email
            </button>
          </div>
          <div className="divider flex items-center gap-4">or</div>
          <button className="guest inline-flex items-center gap-2.5" onClick={() => setScreen('guest')}>
            Continue as guest <ArrowRight size={19} />
          </button>
        </>}
        {(screen === 'mobile' || screen === 'email') &&
          <LoginPreview method={screen} onExplore={() => setScreen('sample')} />}
        {(screen === 'guest' || screen === 'sample') &&
          <MenuPreview guest={screen === 'guest'} selected={selected} onSelect={setSelected} />}
      </div>
      <About />
    </section>
  </main>;
}
