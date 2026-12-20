"use client";

import { useEffect, useState, useRef } from "react";
import { Bike, MapPin, PackageCheck, Banknote, Wallet, RefreshCw, LogOut, Navigation, Power, ArrowRight } from "lucide-react";
import { api, ApiError, locate, type Overview, type Offer } from "./api";

const money = (value:number) => "₹" + (value / 100).toLocaleString("en-IN");
const pause = () => api("partner/location", "DELETE");

export default function Home() {
  const [view, setView] = useState<Overview | null>(null);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [theme, setTheme] = useState("system");
  const [connected, setConnected] = useState(true);
  const lock = useRef(false);
  const denied = useRef(false);

  async function sync() {
    const state = await api<Overview>("partner/dashboard");
    if (state.sharing && denied.current) {
      await pause();
      state.sharing = false;
    }
    setView(state);
    setOffers([]);
    if (state.online && state.sharing && !state.active)
      setOffers(await api<Offer[]>("partner/orders/available"));
  }

  async function run(action?: () => Promise<unknown>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await action?.();
      await sync();
    } catch (e) {
      setOffers([]);
      if (e instanceof ApiError && e.status === 401) {
        setView(null);
        if (action && e.message !== "Sign in to continue.") setError(e.message);
      } else {
        setError(e instanceof Error ? e.message : "Refresh to try again.");
      }
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  useEffect(() => {
    setTheme(localStorage.getItem("partner-theme") || "system");
    setConnected(navigator.onLine);
    let disposed = false;
    let permission: PermissionStatus | undefined;
    function offline() { setConnected(false); setOffers([]); }
    function refresh() { setConnected(navigator.onLine); if (navigator.onLine) void run(); }
    function check() {
      denied.current = permission?.state === "denied";
      if (denied.current) { setOffers([]); refresh(); }
    }
    void (async () => {
      try { permission = await navigator.permissions?.query({ name: "geolocation" }); }
      catch { /* Some browsers only support the location prompt. */ }
      if (disposed) return;
      permission?.addEventListener("change", check);
      denied.current = permission?.state === "denied";
      refresh();
      if (!navigator.onLine) setBusy(false);
    })();
    window.addEventListener("offline", offline);
    window.addEventListener("online", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      disposed = true;
      permission?.removeEventListener("change", check);
      window.removeEventListener("offline", offline);
      window.removeEventListener("online", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, []);

  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);

  async function gps() {
    try {
      const position = await locate();
      denied.current = false;
      return position;
    } catch (e) {
      if (view?.sharing) {
        await pause();
        setView({...view, sharing:false});
      }
      throw e;
    }
  }

  const disabled = busy || !connected;
  const status = !view?.online ? "Offline" : view.sharing ? "Online" : "Paused";
  return <main>
    <header>
      <div className="logo"><Bike size={28}/> Bitezy <small>Partner</small></div>
      <select aria-label="Theme" value={theme} onChange={e=>{
        localStorage.setItem("partner-theme", e.target.value); setTheme(e.target.value);
      }}>
        <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
      </select>
      {view && <button aria-label="Sign out" disabled={disabled} onClick={()=>run(async()=>{
        await api("partner/status","PATCH",{online:false});
        await api("auth/logout","POST");
        setView(null);
      })}><LogOut/></button>}
    </header>
    {!connected && <p role="alert">No internet. Showing the last update. Actions are paused.</p>}
    {error && <p role="alert">{error}</p>}
    {!view ? busy ? <p role="status">Checking your session…</p> :
      <form onSubmit={e=>{
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        void run(()=>api("auth/login","POST",Object.fromEntries(data)));
      }}>
        <span className="badge"><Bike/> Delivery partner</span>
        <h1>Ready to ride?</h1>
        <p>Sign in with an approved partner account.</p>
        <label>Email<input type="email" name="email" autoComplete="email" required/></label>
        <label>Password<input type="password" name="password" autoComplete="current-password" required/></label>
        <button className="primary" disabled={disabled}>Sign in <ArrowRight size={20}/></button>
        <a className="apply-link" href="/apply">Apply or resume registration</a>
        <small>Local learning project · Use test accounts only</small>
      </form> :
      <>
        <div className="row"><h1>Hello, {view.name.split(" ")[0]}</h1>
          <button aria-label="Refresh dashboard" disabled={disabled} onClick={()=>run()}><RefreshCw/></button>
        </div>
        <section className="hero">
          <div className="row"><div><small>Availability</small><h2>{status}</h2></div>
            <button className="primary" disabled={disabled} onClick={()=>run(async()=>{
              const online = !view.online;
              const location = online ? await gps() : undefined;
              await api("partner/status","PATCH",{online,location});
            })}><Power size={19}/>{view.online ? "Go offline" : "Go online"}</button>
          </div>
          <div className="row gps"><span><Navigation size={18}/> Location sharing</span>
            <button role="switch" aria-label="Location sharing" aria-checked={view.sharing} disabled={disabled}
              onClick={()=>run(async()=>view.sharing ? pause() : api("partner/location","PATCH",await gps()))}>
              {view.sharing ? "On" : "Off"}</button>
          </div>
        </section>
        <h3>Today <small>IST</small></h3>
        <div className="metrics">
          <article><Wallet/><strong>{money(view.earned)}</strong>Earnings</article>
          <article><PackageCheck/><strong>{view.completed}</strong>Delivered</article>
          <article><Banknote/><strong>{money(view.cash)}</strong>Cash held</article>
        </div>
        {view.active ? <>
          <h3>Active delivery</h3>
          <article><strong>{view.active.order_no}</strong>{view.active.status==="ready"?"Reserved for pickup":"On the way"}
            {view.active.status==="ready" && <details>
              <summary>Release order</summary>
              <form className="release" onSubmit={event=>{
                event.preventDefault();
                const reason = new FormData(event.currentTarget).get("reason");
                void run(()=>api("partner/orders/"+view.active?.id+"/release","POST",{reason}));
              }}>
                <label>Reason for release<input name="reason" required maxLength={300} pattern=".*\S.*"/></label>
                <button disabled={disabled}>Confirm release</button>
              </form>
            </details>}
          </article>
        </> : <>
          <h3>Available orders</h3>
          {!offers.length && <article className="empty"><Bike size={36}/><p>
            {!connected ? "Reconnect to check orders." : !view.online ? "Go online to see ready orders." :
              !view.sharing ? "Turn on location sharing to resume orders." :
              error ? "Refresh to check availability." : "No eligible orders right now. Refresh to check again."}
          </p></article>}
          {offers.map(o=><article className="offer" key={o.id}>
            <div className="row"><b>{o.number}</b><span>{o.items} items · {o.method==="cod" ? "Collect "+money(o.cash) : "Prepaid"}</span></div>
            <p><MapPin size={16}/> {o.pickup}</p>
            <div className="row"><span>{o.quote == null ? "Pay not quoted" : money(o.quote)+" pay"}</span>
              <button className="primary" disabled={disabled} onClick={()=>run(async()=>{
                await api("partner/location","PATCH",await gps());
                await api("partner/orders/"+o.id+"/accept","POST");
              })}>Accept order</button>
            </div>
          </article>)}
        </>}
      </>}
  </main>;
}
