'use client';

import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, CircleHelp, X } from 'lucide-react';
import { CheckEmail, EmailStep, ForgotStep, OtpStep, ProfileStep, ResetStep, Welcome, type Screen } from './auth';
import { DemoInbox } from './inbox';
import { api, liveMobile, type User } from './lib/api';
import { Catalogue } from './catalogue';
import { MenuPreview } from './menu-preview';
import { Showcase } from './showcase';

function About() {
  const dialog = useRef<HTMLDialogElement>(null);
  return <>
    <button type="button" className="quiet" onClick={() => dialog.current?.showModal()}><CircleHelp size={16} /> How this demo works</button>
    <dialog ref={dialog} className="sheet" aria-labelledby="about-title">
      <div className="sheet-head">
        <h2 id="about-title">How this demo works</h2>
        <button type="button" className="close" aria-label="Close" onClick={() => dialog.current?.close()}><X size={20} /></button>
      </div>
      <p>Sign in with mobile or email, or explore as a guest. Codes and links go to the demo inbox instead of your phone or email.</p>
      <p>{liveMobile ? 'Mobile and email accounts are saved in local MongoDB. Use fictional details only. Meals come from the local menu.' : 'This browser remembers your mobile demo greeting for seven days or until you sign out.'} No real messages, payments or orders.</p>
    </dialog>
  </>;
}

// Where the Back button goes from each screen.
const backTo: Partial<Record<Screen['name'], Screen>> = {
  otp: { name: 'welcome' }, email: { name: 'welcome' }, 'check-email': { name: 'email', tab: 'signin' },
  forgot: { name: 'email', tab: 'signin' }, reset: { name: 'email', tab: 'signin' }, guest: { name: 'welcome' },
};

export default function Home() {
  const [screen, setScreen] = useState<Screen>({ name: 'welcome' });
  const [selected, setSelected] = useState(0);
  const [lastPhone, setLastPhone] = useState('');
  const [linkError, alertLink] = useState('');
  const go = (next: Screen) => { alertLink(''); if (next.name === 'otp') setLastPhone(next.phone); setScreen(next); };
  const signedIn = (user: User, note?: string) => setScreen({ name: 'home', user, note });
  useEffect(() => {
    let cancelled = false;
    api.restore().then(user => {
      if (user && !cancelled) setScreen(current => current.name === 'welcome' ? { name: 'home', user } : current);
    });
    return () => { cancelled = true; };
  }, []);
  const back = backTo[screen.name];

  async function onLink(action: 'verify' | 'reset', token: string) {
    if (action === 'reset') return setScreen({ name: 'reset', token });
    const res = await api.verifyEmail(token);
    if (res.ok) signedIn(res.data.user, 'Email verified. Welcome to Bitezy!');
    else alertLink(res.message);
  }
  if (liveMobile && (screen.name === 'guest' || screen.name === 'home')) {
    return <Catalogue user={screen.name === 'home' ? screen.user : null}
      note={linkError || (screen.name === 'home' ? screen.note : undefined)}
      exit={async () => {
        if (screen.name === 'home') {
          const result = await api.signOut();
          if (!result.ok && result.error_code !== 'UNAUTHENTICATED') return alertLink(result.message);
        }
        go({ name: 'welcome' });
      }} />;
  }
  return <main className="shell">
    <Showcase selected={selected} onSelect={setSelected} />
    <section className="panel" aria-label="Sign in to Bitezy">
      <div className="panel-top">
        {back && <button type="button" className="back" onClick={() => go(back)}><ArrowLeft size={18} /> Back</button>}
      </div>
      <div className="content" key={screen.name + ('tab' in screen ? screen.tab : '')}>
        {linkError && <p className="alert" role="alert">{linkError}</p>}
        {screen.name === 'welcome' && <Welcome go={go} initial={lastPhone} />}
        {screen.name === 'otp' && <OtpStep go={go} phone={screen.phone} onSignedIn={u => signedIn(u)} />}
        {screen.name === 'profile' && <ProfileStep user={screen.user} phone={screen.phone} onSignedIn={u => signedIn(u, 'Account created.')} />}
        {screen.name === 'email' && <EmailStep go={go} tab={screen.tab} onSignedIn={u => signedIn(u)} />}
        {screen.name === 'check-email' && <CheckEmail go={go} email={screen.email} />}
        {screen.name === 'forgot' && <ForgotStep go={go} />}
        {screen.name === 'reset' && <ResetStep go={go} token={screen.token} onSignedIn={signedIn} />}
        {(screen.name === 'guest' || screen.name === 'home') &&
          <MenuPreview user={screen.name === 'home' ? screen.user : null} note={screen.name === 'home' ? screen.note : undefined}
            selected={selected} onSelect={setSelected} onSignIn={() => go({ name: 'welcome' })}
            onSignOut={async () => { const result = await api.signOut();
              if (result.ok || result.error_code === 'UNAUTHENTICATED') go({ name: 'welcome' });
              else alertLink(result.message); }} />}
      </div>
      <footer className="panel-foot">
        <DemoInbox onLink={onLink} />
        <About />
      </footer>
    </section>
  </main>;
}
