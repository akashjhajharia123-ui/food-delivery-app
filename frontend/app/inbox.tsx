'use client';

import { useRef, useState } from 'react';
import { Inbox as InboxIcon, X } from 'lucide-react';
import { api, liveMobile, type InboxMessage } from './lib/api';

export function DemoInbox({ onLink }: { onLink: (action: 'verify' | 'reset', token: string) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [messages, setMessages] = useState<InboxMessage[]>([]);

  const [error, setError] = useState('');
  async function open() {
    const res = await api.demoInbox();
    setError(res.ok ? '' : res.message);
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
      <p className="hint">{liveMobile ? 'Local demo only. Use test numbers. No real SMS or email is sent.' : 'Simulated texts and emails in this browser.'}</p>
      {!messages.length && <p className="empty">{error || 'No messages yet. Request a code or a link first.'}</p>}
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
