'use client';

import { useRef, useState } from 'react';
import { Inbox as InboxIcon, X } from 'lucide-react';
import { api, type InboxMessage } from './lib/api';

// Stand-in for SMS and email while we have a ₹0 budget. Messages come from the (mock) backend's
// demo inbox endpoint, the same way they will when the real backend is ready.
export function DemoInbox({ onLink }: { onLink: (action: 'verify' | 'reset', token: string) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [messages, setMessages] = useState<InboxMessage[]>([]);

  async function open() {
    const res = await api.demoInbox();
    setMessages(res.ok ? res.data : []);
    dialog.current?.showModal();
  }

  return <>
    <button type="button" className="quiet" onClick={open}><InboxIcon size={16} /> Demo inbox</button>
    <dialog ref={dialog} className="sheet" aria-labelledby="inbox-title" onClick={e => { if (e.target === dialog.current) dialog.current.close(); }}>
      <div className="sheet-head">
        <h2 id="inbox-title">Demo inbox</h2>
        <button type="button" className="close" aria-label="Close inbox" onClick={() => dialog.current?.close()}><X size={20} /></button>
      </div>
      <p className="hint">Texts and emails Bitezy would have sent. Nothing leaves this browser.</p>
      {!messages.length && <p className="empty">No messages yet. Request a code or a link first.</p>}
      <ul className="messages">
        {messages.map(m => <li key={m.id}>
          <p className="meta"><span>{m.channel === 'sms' ? 'SMS' : 'Email'} to {m.to}</span>
            <time>{new Date(m.at).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })}</time></p>
          {m.subject && <p className="subject">{m.subject}</p>}
          <p>{m.body}</p>
          {m.link && <button type="button" className="link" onClick={() => { dialog.current?.close(); onLink(m.link!.action, m.link!.token); }}>
            {m.link.label}</button>}
        </li>)}
      </ul>
    </dialog>
  </>;
}
