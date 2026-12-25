"use client";
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Activity, Archive, ArrowLeft, CheckCircle2, ChevronRight, CircleHelp, ClipboardList, CreditCard, LayoutDashboard, LogOut, Menu, Package, Plus, RefreshCw, Search, Settings, ShieldCheck, Star, Users, Utensils, Wallet, X } from "lucide-react";
import { BASE, api, ApiError, date, label, rupees, type User } from "./lib";
import { DashboardMetrics, type DashboardReport, type ReportPeriod } from "./dashboard";

type Doc = { _id:string; [k:string]:any };
type Data = Record<string,any>;
type View = "Dashboard"|"Meals"|"Categories"|"Cuisines"|"Orders"|"Delivery partners"|"Customers"|"Complaints"|"Finance"|"Reviews"|"Settings"|"Audit logs"|"Alerts"|"Data requests";
const navigation = [
  {title:"Overview",items:[["Dashboard",LayoutDashboard],["Alerts",Activity]]},
  {title:"Catalogue",items:[["Meals",Utensils],["Categories",Package],["Cuisines",Archive]]},
  {title:"Operations",items:[["Orders",ClipboardList],["Delivery partners",Users],["Customers",Users],["Complaints",CircleHelp]]},
  {title:"Administration",items:[["Finance",Wallet],["Reviews",Star],["Settings",Settings],["Audit logs",ShieldCheck],["Data requests",CreditCard]]},
] as const;
const asRows = (x:unknown):Doc[] => Array.isArray(x) ? x : [];
const errText = (e:unknown) => e instanceof Error ? e.message : "Request failed.";
const id = (x:unknown) => typeof x === "string" ? x : "—";
const short = (x:unknown) => typeof x === "string" ? x.slice(-8) : "—";
// Mongo reads naïve timestamps as UTC; do not interpret the deadline as local time.
const deadlineDate=(value?:string)=>value?new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value)?value:value+"Z").toLocaleString("en-IN",{dateStyle:"medium",timeStyle:"short",timeZone:"Asia/Kolkata"})+" IST":"No saved deadline";

function Status({value}:{value:string}) { return <span className={"status "+(["active","confirmed","delivered","ready","available","solved"].includes(value)?"good":["blocked","cancelled","rejected","mismatch","sold out","deleted"].includes(value)?"bad":"neutral")}>{label(value)}</span>; }
function Empty({message="No records to display."}:{message?:string}) { return <div className="empty"><Package size={28}/><p>{message}</p></div>; }
type Column = {name:string; render:(r:Doc)=>ReactNode};
function Table({rows,columns}:{rows:Doc[];columns:Column[]}) {
  if (!rows.length) return <Empty/>;
  return <div className="table-wrap"><table><thead><tr>{columns.map(c=><th key={c.name}>{c.name}</th>)}</tr></thead><tbody>
    {rows.map((r,i)=><tr key={r._id+":"+i}>{columns.map(c=><td key={c.name}>{c.render(r)}</td>)}</tr>)}
  </tbody></table></div>;
}
function Modal({title,children,close}:{title:string;children:ReactNode;close:()=>void}) {
  useEffect(()=>{const fn=(e:KeyboardEvent)=>{if(e.key==="Escape")close();};document.addEventListener("keydown",fn);return ()=>document.removeEventListener("keydown",fn);},[close]);
  return <div className="overlay"><section className="modal" role="dialog" aria-modal="true" aria-label={title}><header><h2>{title}</h2><button className="icon-btn" aria-label="Close" onClick={close}><X size={21}/></button></header>{children}</section></div>;
}
function Field({name,children}:{name:string;children:ReactNode}){return <label className="field"><span>{name}</span>{children}</label>;}
function Notice({children}:{children:ReactNode}){return <div className="notice">{children}</div>;}
type Mutation = (path:string,method:string,body?:unknown)=>Promise<boolean>;
function money(value:string) { if(!/^\d+(\.\d{1,2})?$/.test(value.trim()))throw new Error("Enter a valid amount (up to two decimal places)."); const [a,b=""]=value.trim().split(".");const n=Number(a)*100+Number(b.padEnd(2,"0"));if(!Number.isSafeInteger(n))throw new Error("Amount too large.");return n; }

function MealForm({meal,categories,cuisines,meals,save,close,busy}:{meal?:Doc;categories:Doc[];cuisines:Doc[];meals:Doc[];save:Mutation;close:()=>void;busy:boolean}){
  const [form,setForm]=useState({name:meal?.name??"",restaurant_name:meal?.restaurant_name??"",description:meal?.description??"",price:String((meal?.price_paise??0)/100),food_type:meal?.food_type??"veg",item_type:meal?.item_type??"meal",category_ids:(meal?.category_ids??[]) as string[],cuisine_id:meal?.cuisine_id??"",item_ids:(meal?.item_ids??[]) as string[],in_stock:meal?.in_stock??true,options:JSON.stringify(meal?.option_groups??[],null,2),addons:JSON.stringify(meal?.add_ons??[],null,2)});
  const [error,setError]=useState("");
  const set=(k:string,v:unknown)=>setForm(f=>({...f,[k]:v}));
  async function submit(e:FormEvent){e.preventDefault();setError("");try{
    const {price,options,addons,...rest}=form;
    const payload={...rest,price_paise:money(price),cuisine_id:rest.cuisine_id||null,item_ids:rest.item_type==="combo"?rest.item_ids:[],option_groups:JSON.parse(options),add_ons:JSON.parse(addons)};
    if(payload.price_paise<1)throw new Error("Price must be greater than zero.");
    if(await save("/admin/portal/meals"+(meal?"/"+meal._id:""),meal?"PATCH":"POST",payload))close();
  }catch(e){setError(errText(e));}}
  return <Modal title={meal?"Edit meal":"Add menu item"} close={close}><form onSubmit={submit} className="form-grid">
    <Field name="Meal name"><input required value={form.name} onChange={e=>set("name",e.target.value)}/></Field>
    <Field name="Restaurant label"><input required value={form.restaurant_name} onChange={e=>set("restaurant_name",e.target.value)}/></Field>
    <Field name="Price (₹)"><input required inputMode="decimal" value={form.price} onChange={e=>set("price",e.target.value)}/></Field>
    <Field name="Item type"><select disabled={!!meal} value={form.item_type} onChange={e=>set("item_type",e.target.value)}><option value="meal">Meal</option><option value="combo">Combo</option></select></Field>
    <Field name="Food type"><select disabled={form.item_type==="combo"} value={form.food_type} onChange={e=>set("food_type",e.target.value)}><option value="veg">Vegetarian</option><option value="egg">Egg</option><option value="non_veg">Non vegetarian</option></select></Field>
    <Field name="Cuisine"><select value={form.cuisine_id} onChange={e=>set("cuisine_id",e.target.value)}><option value="">None</option>{cuisines.map(c=><option key={c._id} value={c._id}>{c.name}{c.hidden?" (hidden)":""}</option>)}</select></Field>
    <Field name="Categories (Ctrl-click for multiple)"><select multiple value={form.category_ids} onChange={e=>set("category_ids",Array.from(e.target.selectedOptions,o=>o.value))}>{categories.map(c=><option key={c._id} value={c._id}>{c.name}</option>)}</select></Field>
    {form.item_type==="combo"&&<Field name="Component meals (Ctrl-click for multiple)"><select multiple required value={form.item_ids} onChange={e=>set("item_ids",Array.from(e.target.selectedOptions,o=>o.value))}>{meals.filter(m=>!m.deleted&&m.item_type!=="combo").map(m=><option key={m._id} value={m._id}>{m.name}</option>)}</select></Field>}
    <Field name="Description"><textarea rows={3} value={form.description} onChange={e=>set("description",e.target.value)}/></Field>
    <Field name="Stock status"><select value={form.in_stock?"yes":"no"} onChange={e=>set("in_stock",e.target.value==="yes")}><option value="yes">Available</option><option value="no">Sold out</option></select></Field>
    <details className="wide"><summary>Advanced options and add-ons</summary><p className="muted">JSON arrays. Add-on format: {JSON.stringify({name:"Extra cheese",extra_paise:2500})}. Option group: {"{name, required, choices: [{name, extra_paise}] }"}</p><Field name="Option groups"><textarea rows={5} value={form.options} onChange={e=>set("options",e.target.value)}/></Field><Field name="Add-ons"><textarea rows={4} value={form.addons} onChange={e=>set("addons",e.target.value)}/></Field></details>
    {error&&<p className="error wide" role="alert">{error}</p>}
    <div className="form-actions wide"><button type="button" className="secondary" onClick={close}>Cancel</button><button disabled={busy}>{busy?"Saving…":"Save item"}</button></div>
  </form></Modal>;
}
function CatalogForm({record,kind,save,close,busy}:{record?:Doc;kind:"categories"|"cuisines";save:Mutation;close:()=>void;busy:boolean}){
  const [name,setName]=useState(record?.name??"");const [hidden,setHidden]=useState(!!record?.hidden);const [order,setOrder]=useState(record?.order??0);
  return <Modal close={close} title={record?"Edit "+kind.slice(0,-1):"Add "+(kind==="categories"?"category":"cuisine")}><form className="form-grid" onSubmit={async e=>{e.preventDefault();if(await save("/admin/portal/catalog/"+kind+(record?"/"+record._id:""),record?"PATCH":"POST",{name,hidden,order:Number(order)}))close();}}>
  <Field name="Name"><input required value={name} onChange={e=>setName(e.target.value)}/></Field>{kind==="categories"&&<Field name="Display order"><input type="number" min="0" step="1" required value={order} onChange={e=>setOrder(e.target.value)}/></Field>}
  <label className="check"><input type="checkbox" checked={hidden} onChange={e=>setHidden(e.target.checked)}/> Hidden</label><div className="form-actions wide"><button disabled={busy}>Save</button></div></form></Modal>;
}
function settingsInitial(record:Doc){
  const fees=record.fees??{},rates=record.partner_rates??{},pickup=record.default_pickup_address??{};
  return {line:String(pickup.line??""),landmark:String(pickup.landmark??""),lat:String(pickup.location?.coordinates?.[1]??""),lng:String(pickup.location?.coordinates?.[0]??""),platform:String((fees.platform_paise??0)/100),packaging:String((fees.packaging_paise??0)/100),delivery:String((fees.delivery_per_km_paise??0)/100),minimum:String((fees.min_delivery_paise??0)/100),base:String((rates.base_paise??0)/100),perKm:String((rates.per_km_paise??0)/100),cash:String((record.partner_cash_limit_paise??0)/100),timeout:String(record.order_timeout_min??5),radius:String(record.otp_radius_m??200),complaint:String(record.complaint_window_hrs??2)};
}
function SettingsForm({record,save,busy}:{record:Doc;save:Mutation;busy:boolean}){
  const initial=settingsInitial(record);
  const [form,setForm]=useState(()=>initial);
  const [reason,setReason]=useState("");
  const [error,setError]=useState("");
  type Key=keyof typeof form;
  const changed=(k:Key)=>form[k]!==initial[k];
  const dirty=(Object.keys(form) as Key[]).some(changed);
  function cash(k:Key){const n=money(form[k]);if(n>10000000)throw new Error("Each fee, rate or cash limit must be at most ₹1,00,000.");return n;}
  function whole(k:Key,max:number){const n=Number(form[k]);if(!form[k].trim()||!Number.isInteger(n)||n<1||n>max)throw new Error("Enter a whole number between 1 and "+max+".");return n;}
  async function submit(e:FormEvent){e.preventDefault();setError("");try{
    if(!dirty)return;
    if(!reason.trim())throw new Error("Enter a reason for the settings change.");
    const payload:Data={reason:reason.trim()};
    if(record.updated_at)payload.expected_updated_at=record.updated_at;
    if((["line","landmark","lat","lng"] as Key[]).some(changed)){
      const lat=Number(form.lat),lng=Number(form.lng);
      if(!form.line.trim()||!form.lat.trim()||!form.lng.trim()||!Number.isFinite(lat)||!Number.isFinite(lng)||Math.abs(lat)>90||Math.abs(lng)>180)throw new Error("Enter a pickup address and valid coordinates.");
      payload.default_pickup_address={line:form.line.trim(),landmark:form.landmark.trim(),location:{type:"Point",coordinates:[lng,lat]}};
    }
    const feeChanges:Data={},rateChanges:Data={};
    for(const [key,field] of [["platform","platform_paise"],["packaging","packaging_paise"],["delivery","delivery_per_km_paise"],["minimum","min_delivery_paise"]] as const){if(changed(key))feeChanges[field]=cash(key);}
    for(const [key,field] of [["base","base_paise"],["perKm","per_km_paise"]] as const){if(changed(key))rateChanges[field]=cash(key);}
    if(Object.keys(feeChanges).length)payload.fees=feeChanges;
    if(Object.keys(rateChanges).length)payload.partner_rates=rateChanges;
    if(changed("cash"))payload.partner_cash_limit_paise=cash("cash");
    if(changed("timeout"))payload.order_timeout_min=whole("timeout",1440);
    if(changed("radius"))payload.otp_radius_m=whole("radius",1000);
    if(changed("complaint"))payload.complaint_window_hrs=whole("complaint",720);
    if((changed("radius")||changed("complaint"))&&!window.confirm("OTP radius and complaint window changes can affect current deliveries and eligibility to submit new complaints. Continue?"))return;
    if(await save("/admin/settings","PATCH",payload)){setReason("");}
  }catch(e){setError(errText(e));}}
  function field(k:Key,name:string,opts:{type?:string;min?:number;max?:number;step?:string;maxLength?:number}={}){
    return <Field key={k} name={name}><input {...opts} type={opts.type??"text"} required={k!=="landmark"} value={form[k]} disabled={busy} onChange={e=>setForm(f=>({...f,[k]:e.target.value}))}/></Field>;
  }
  const amount=(k:Key,name:string)=>field(k,name,{type:"number",min:0,max:100000,step:"0.01"});
  const number=(k:Key,name:string,max:number)=>field(k,name,{type:"number",min:1,max,step:"1"});
  if(!record.default_pickup_address)return <Notice>Platform settings must be initialized using the existing database seed before editing.</Notice>;
  return <form className="panel form-grid" onSubmit={submit}>
    <div className="wide"><h2>Pickup location</h2><p className="muted">One pickup point for all meals. Coordinates are used by the existing delivery area and fee calculations.</p></div>
    {field("line","Pickup address",{maxLength:200})}{field("landmark","Landmark (optional)",{maxLength:200})}
    {field("lat","Latitude",{type:"number",min:-90,max:90,step:"any"})}{field("lng","Longitude",{type:"number",min:-180,max:180,step:"any"})}
    <div className="wide"><h2>Customer fees</h2><p className="muted">Future checkouts use these amounts. Packaging is charged per cart line. Demo GST is fixed at 5% in the current checkout.</p></div>
    {amount("platform","Platform fee (₹)")}{amount("packaging","Packaging per cart line (₹)")}{amount("delivery","Delivery per km (₹)")}{amount("minimum","Minimum delivery fee (₹)")}
    <div className="wide"><h2>Delivery partner rates and cash</h2></div>
    {amount("base","Partner base rate (₹)")}{amount("perKm","Partner pay per km (₹)")}{amount("cash","Partner cash collection limit (₹)")}
    <Notice>Partner rates and the cash limit are saved. Finance displays the cash limit; enforcement in partner assignment and earnings calculation still requires partner-app integration.</Notice>
    <div className="wide"><h2>Order and support rules</h2></div>
    {number("timeout","Acceptance timeout (minutes)",1440)}{number("radius","Delivery OTP verification radius (m)",1000)}{number("complaint","Complaint window (hours)",720)}
    <Notice>Placed orders retain their pickup, bill and acceptance deadline. The OTP radius and complaint window are read live and can affect existing orders.</Notice>
    <div className="wide"><Field name="Reason for change"><textarea rows={3} required maxLength={500} disabled={busy} value={reason} onChange={e=>setReason(e.target.value)}/></Field></div>
    <p className="muted wide">Last updated: {record.updated_at?date(record.updated_at):"Not recorded"} {record.updated_by?" · Admin "+short(record.updated_by):""}</p>
    {error&&<p role="alert" className="error wide">{error}</p>}
    <div className="wide form-actions"><button type="button" className="secondary" disabled={busy||(!dirty&&!reason)} onClick={()=>{setForm(initial);setReason("");setError("");}}>Reset unsaved changes</button><button disabled={busy||!dirty||!reason.trim()}>{busy?"Saving…":"Save settings"}</button></div>
  </form>;
}
const settingTitles:Record<string,string>={default_pickup_address:"Pickup address",fees:"Customer fees",partner_rates:"Partner rates",partner_cash_limit_paise:"Partner cash limit",order_timeout_min:"Acceptance timeout",otp_radius_m:"OTP radius",complaint_window_hrs:"Complaint window",gst_pct:"Legacy GST",line:"Address",landmark:"Landmark",label:"Label",location:"Coordinates",platform_paise:"Platform fee",packaging_paise:"Packaging fee",delivery_per_km_paise:"Delivery per km",min_delivery_paise:"Minimum delivery fee",base_paise:"Base pay",per_km_paise:"Pay per km"};
function settingValue(key:string,value:any):string{
  if(value==null)return "Not set";
  if(key.endsWith("_paise")&&typeof value==="number")return rupees(value);
  if(key==="location"&&Array.isArray(value.coordinates))return value.coordinates.join(", ")+" (lng, lat)";
  if(key==="order_timeout_min")return value+" min";
  if(key==="otp_radius_m")return value+" m";
  if(key==="complaint_window_hrs")return value+" hr";
  if(typeof value==="object")return JSON.stringify(value);
  return String(value);
}
function settingChanges(row:Doc){
  const changes:Array<{name:string;before:string;after:string}>=[];
  const before=row.before??{},after=row.after??{};
  for(const key of Object.keys(after)){
    if(!["default_pickup_address","fees","partner_rates","partner_cash_limit_paise","order_timeout_min","otp_radius_m","complaint_window_hrs","gst_pct"].includes(key))continue;
    const old=before[key],next=after[key];
    if(["default_pickup_address","fees","partner_rates"].includes(key)&&next&&typeof next==="object"){
      for(const part of Object.keys(next)){
        if(JSON.stringify(old?.[part])!==JSON.stringify(next[part]))changes.push({name:settingTitles[key]+" · "+(settingTitles[part]??part),before:settingValue(part,old?.[part]),after:settingValue(part,next[part])});
      }
    }else if(JSON.stringify(old)!==JSON.stringify(next))changes.push({name:settingTitles[key]??key,before:settingValue(key,old),after:settingValue(key,next)});
  }
  return changes;
}
function SettingsHistory({revision}:{revision?:string}){
  const [page,setPage]=useState(1),[history,setHistory]=useState<Data>({}),[error,setError]=useState(""),[loading,setLoading]=useState(true);
  useEffect(()=>{let live=true;setLoading(true);setError("");api<Data>("/admin/portal/settings/history?page="+page).then(data=>{if(live)setHistory(data);}).catch(e=>{if(live)setError(errText(e));}).finally(()=>{if(live)setLoading(false);});return()=>{live=false;};},[page,revision]);
  return <section className="panel"><h2>Settings change history</h2>
    {error?<p role="alert" className="error">{error}</p>:loading?<p className="muted">Loading changes…</p>:<Table rows={asRows(history.items)} columns={[
      {name:"Date / admin",render:r=><>{date(r.created_at)}<small>{short(r.actor_id)}</small></>},
      {name:"Changes",render:r=>{const values=settingChanges(r);return values.length?values.map((c,i)=><div key={i}><b>{c.name}</b><small>{c.before} → {c.after}</small></div>):"Legacy update; no recorded field difference";}},
      {name:"Reason",render:r=>r.reason??"Legacy update — reason not recorded"},
    ]}/>}
    <div className="form-actions"><button className="small secondary" disabled={loading||page<=1} onClick={()=>setPage(p=>p-1)}>Previous</button><span className="muted">Page {page} · {history.total??0} changes</span><button className="small secondary" disabled={loading||page*25>=(history.total??0)} onClick={()=>setPage(p=>p+1)}>Next</button></div>
  </section>;
}

function MoneyForm({record,save,close,busy}:{record:Doc;save:Mutation;close:()=>void;busy:boolean}){
 const [amount,setAmount]=useState("");const [direction,setDirection]=useState("credit");const [reason,setReason]=useState("");const [error,setError]=useState("");const [retryKey]=useState(()=>crypto.randomUUID());
 async function submit(e:FormEvent){e.preventDefault();setError("");try{
  const n=money(amount);if(n<1)throw new Error("Amount must be positive.");
  if(!reason.trim())throw new Error("Enter an explanation.");
  if(!window.confirm("Confirm this fictional demo wallet operation?"))return;
  const ok=await save("/admin/ops/wallet-adjust","POST",{user_id:record._id,amount_paise:direction==="debit"?-n:n,reason,idempotency_key:retryKey});
  if(ok)close();
 }catch(e){setError(errText(e));}}
 return <Modal title="Adjust demo wallet" close={close}><form className="form-grid" onSubmit={submit}>
 <div className="wide muted">{record.name+" · Current balance "+rupees(record.wallet_balance_paise)}</div>
 <Field name="Adjustment type"><select value={direction} onChange={e=>setDirection(e.target.value)}><option value="credit">Credit</option><option value="debit">Debit</option></select></Field>
 <Field name="Amount (₹)"><input inputMode="decimal" required value={amount} onChange={e=>setAmount(e.target.value)} placeholder="100.00"/></Field>
 <div className="wide"><Field name="Required reason"><textarea rows={3} required maxLength={500} value={reason} onChange={e=>setReason(e.target.value)}/></Field></div>
 {error&&<p role="alert" className="error wide">{error}</p>}<Notice>Simulated money only. If a request fails, retry the same form without changing the amount or reason. Do not create another adjustment.</Notice>
 <div className="form-actions wide"><button className="secondary" type="button" onClick={close}>Cancel</button><button disabled={busy}>{busy?"Processing…":"Confirm"}</button></div>
 </form></Modal>;
}

function FilePreview({fileId,path,onLoaded}:{fileId:string;path?:string;onLoaded?:()=>void}){
 const [url,setUrl]=useState("");const [mime,setMime]=useState("");const [error,setError]=useState("");
 useEffect(()=>{const controller=new AbortController();let objectUrl="";setUrl("");setMime("");setError("");
  (async()=>{try{const res=await fetch(BASE+(path??"/admin/media/files/"+encodeURIComponent(fileId)),{credentials:"include",cache:"no-store",signal:controller.signal});if(!res.ok){const j=await res.json().catch(()=>null);throw new Error(j?.message||"Unable to read file.");}
   const blob=await res.blob();if(controller.signal.aborted)return;objectUrl=URL.createObjectURL(blob);setUrl(objectUrl);setMime(blob.type);onLoaded?.();
  }catch(e){if(!controller.signal.aborted)setError(errText(e));}})();
  return()=>{controller.abort();if(objectUrl)URL.revokeObjectURL(objectUrl);};
 },[fileId,path,onLoaded]);
 if(error)return <p role="alert" className="error">{error}</p>;
 if(!url)return <p className="muted">Loading protected file…</p>;
 if(mime==="application/pdf")return <a className="file-link" href={url} download="bitezy-document.pdf">Download linked PDF</a>;
 return <img className="protected-preview" src={url} alt="Linked evidence or menu photo"/>;
}
function EvidenceViewer({files,title,close}:{files:string[];title:string;close:()=>void}){
 const [selected,setSelected]=useState(files[0]??"");
 return <Modal title={title} close={close}><Notice>Private admin access. Do not share customer or partner evidence.</Notice>{files.length?<><Field name="Select linked document"><select value={selected} onChange={e=>setSelected(e.target.value)}>{files.map((f,i)=><option key={f} value={f}>File {i+1} · {short(f)}</option>)}</select></Field><FilePreview fileId={selected}/></>:<Empty message="No evidence linked."/>}</Modal>;
}
function PartnerReviewPanel({record,save,close,busy}:{record:Doc;save:Mutation;close:()=>void;busy:boolean}){
 const [report,setReport]=useState<Data|null>(null),[selected,setSelected]=useState(""),[error,setError]=useState(""),[fetching,setFetching]=useState(true);
 const request=useRef(0);
 const load=useCallback(async()=>{
   const current=++request.current;setFetching(true);setError("");
   try{const data=await api<Data>("/admin/portal/partners/"+record._id);if(current===request.current)setReport(data);}
   catch(e){if(current===request.current)setError(errText(e));}
   finally{if(current===request.current)setFetching(false);}
 },[record._id]);
 useEffect(()=>{void load();return()=>{request.current++;};},[load]);
 async function decide(action:"approve"|"reject"|"reopen"){
   if(action==="approve"&&!window.confirm("Confirm that you personally inspected every current document and verified the vehicle details."))return;
   if(action==="reopen"&&!window.confirm("Reopen this rejected application for corrected profile details and fresh uploads? Existing files will be retained in history, but unlinked from the current application."))return;
   const reason=window.prompt(action==="approve"?"Reason for approving this application?":action==="reject"?"Explain why the application was rejected. The applicant can see the reason.":"Explain what the applicant must correct before reapplying.");
   if(!reason?.trim())return;
   if(await save("/admin/ops/accounts/"+record._id+"/"+action,"POST",{reason:reason.trim()}))close();
 }
 const account=report?.account??record,profile=report?.profile??{},performance=report?.performance;
 const docs=asRows(report?.documents),active=asRows(report?.active_deliveries);
 return <Modal title={account.name??"Delivery partner"} close={close}>
   {error&&<p role="alert" className="error">{error}</p>}
   <div className="panel-title"><Status value={account.status}/><button className="small secondary" disabled={fetching||busy} onClick={()=>void load()}><RefreshCw size={15}/> Refresh details</button></div>
   {!report?<p className="muted">{fetching?"Loading partner details…":"Partner details are unavailable."}</p>:<>
     <div className="detail">
       <p><b>Email:</b> {account.email??"—"} · <b>Phone:</b> {account.phone??"—"}</p>
       <p><b>Date of birth:</b> {profile.date_of_birth??"—"} · <b>Vehicle available:</b> {profile.vehicle_available==null?"Not specified":profile.vehicle_available?"Yes":"No"}</p>
       <p><b>Vehicle type:</b> {profile.vehicle?.type??"Not provided"} · <b>Registration:</b> {profile.vehicle?.number??"Not provided"}</p>
       <p><b>Online:</b> {profile.online?"Yes":"No"}</p>
       {profile.rejection_reason&&<p><b>Correction or rejection reason:</b> {profile.rejection_reason}</p>}
       {account.block_reason&&<p><b>Block reason:</b> {account.block_reason}</p>}
     </div>
     <section className="panel"><h2>Verification documents</h2>
       <p className="muted">Open each current document and inspect it before approving. Do not share private applicant files.</p>
       <Table rows={docs} columns={[
         {name:"Document",render:d=>d.filename},
         {name:"Review",render:d=>d.valid?<Status value={d.viewed?"viewed":"not viewed"}/>:<><Status value="rejected"/><small>{d.issue}</small></>},
         {name:"Action",render:d=>d.valid?<button className="small secondary" disabled={selected===d._id} onClick={()=>setSelected(d._id)}>{selected===d._id?"Opened":"Review"}</button>:"—"},
       ]}/>
       {selected&&docs.some(d=>d._id===selected&&d.valid)&&<FilePreview fileId={selected} onLoaded={load}/>}
       {account.status==="pending"&&<>
         {report.approval_issues?.length>0&&<Notice><ul>{report.approval_issues.map((issue:string)=><li key={issue}>{issue}</li>)}</ul></Notice>}
         <div className="form-actions" style={{marginTop:14}}>
           <button className="danger" disabled={busy||fetching||!!error} onClick={()=>void decide("reject")}>Reject application</button>
           <button disabled={busy||fetching||!!error||!report.can_approve} onClick={()=>void decide("approve")}>Approve application</button>
         </div>
       </>}
       {account.status==="rejected"&&<div className="form-actions" style={{marginTop:14}}>
         <button disabled={busy||fetching||!!error} onClick={()=>void decide("reopen")}>Request corrected application</button>
       </div>}
     </section>
     <section className="panel"><div className="panel-title"><h2>Active deliveries ({report.active_count})</h2></div>
       <Table rows={active} columns={[{name:"Order",render:r=>r.order_no},{name:"Status",render:r=><Status value={r.status}/>},{name:"Placed",render:r=>date(r.created_at)}]}/>
       {report.active_count>active.length&&<p className="muted">Showing {active.length} most recent active orders.</p>}
     </section>
     <section className="panel"><div className="panel-title"><h2>Performance · all time</h2></div>
       <div className="report-cards">
         {[
           ["Delivered orders",performance?.delivered??0],
           ["Visible reviews",performance?.rating_count??0],
           ["Average rating",performance?.rating_average==null?"—":Number(performance.rating_average).toFixed(2)+" / 5"],
           ["Recorded earnings",rupees(performance?.recorded_earnings_paise)],
           ["Cash in hand",rupees(performance?.cash_in_hand_paise)],
           ["Pending deposits",performance?.pending_deposits??0],
           ["Deposit mismatches",performance?.mismatched_deposits??0],
           ["Cancelled while assigned",performance?.cancelled_while_assigned??0],
         ].map(([name,value])=><div className="report-card" key={name}><span>{name}</span><strong>{value}</strong></div>)}
       </div><p className="muted">Recorded earnings are not settlement proof. Orders cancelled while assigned are recorded for context, not attributed to partner fault.</p>
     </section>
     <section className="panel"><h2>Recent account decisions</h2><Table rows={asRows(report.action_history)} columns={[
       {name:"Action",render:r=>label(r.action?.replace("users.",""))},{name:"Reason",render:r=>r.reason??"—"},{name:"Date",render:r=>date(r.created_at)},
     ]}/></section>
   </>}
 </Modal>;
}

function DeletionChecks({checks}:{checks:Data}){
 const examples=asRows(checks.refund_examples);
 return <section className="panel"><h2>Deletion readiness checks</h2>
   <div className="report-cards">
     {[
       ["Active orders",checks.active_orders],
       ["Open complaints",checks.open_complaints],
       ["Refund discrepancies",checks.refund_discrepancies],
       ["Demo wallet balance",rupees(checks.wallet_balance_paise)],
     ].map(([name,value])=><div className="report-card" key={name}><span>{name}</span><strong>{value}</strong></div>)}
   </div>
   {checks.checks_clear?<p className="muted">No outstanding issues detected by these checks.</p>:<Notice><ul>{(checks.blockers??[]).map((issue:string)=><li key={issue}>{issue}</li>)}</ul></Notice>}
   {examples.length>0&&<><h3>Refund records requiring review</h3><Table rows={examples} columns={[
     {name:"Order",render:r=>r.order_no},{name:"Recorded",render:r=>rupees(r.recorded_paise)},
     {name:"Credited",render:r=>rupees(r.credited_paise)},{name:"Issue",render:r=>(r.issues??[]).join(" ")},
   ]}/>{checks.refund_discrepancies>examples.length&&<p className="muted">Showing {examples.length} of {checks.refund_discrepancies} affected orders.</p>}</>}
   <p className="muted">These are point-in-time checks, not authorization to erase an account. Final deletion and wallet settlement require the agreed team policy.</p>
 </section>;
}

function CustomerDetailPanel({record,close,openRequest}:{record:Doc;close:()=>void;openRequest:(request:Doc)=>void}){
 const [report,setReport]=useState<Data|null>(null),[page,setPage]=useState(1),[error,setError]=useState(""),[fetching,setFetching]=useState(true);
 const request=useRef(0);
 const load=useCallback(async()=>{
   const current=++request.current;setFetching(true);setError("");
   try{const data=await api<Data>("/admin/portal/customers/"+record._id+"?page="+page);if(current===request.current)setReport(data);}
   catch(e){if(current===request.current)setError(errText(e));}
   finally{if(current===request.current)setFetching(false);}
 },[record._id,page]);
 useEffect(()=>{void load();return()=>{request.current++;};},[load]);
 const account=report?.account??record;
 return <Modal title={account.name??"Customer details"} close={close}>
   {error&&<p role="alert" className="error">{error}</p>}
   <div className="panel-title"><Status value={account.status}/><button className="small secondary" disabled={fetching} onClick={()=>void load()}><RefreshCw size={15}/> Refresh details</button></div>
   {!report?<p className="muted">{fetching?"Loading customer details…":"Customer details are unavailable."}</p>:<>
     <div className="detail">
       <p><b>Account ID:</b> {account._id}</p><p><b>Email:</b> {account.email??"—"}</p>
       <p><b>Phone:</b> {account.phone??"—"} {account.phone_verified_at?"(verified)":""}</p>
       <p><b>Joined:</b> {date(account.created_at)} · <b>Demo wallet:</b> {rupees(account.wallet_balance_paise)}</p>
       {account.block_reason&&<p><b>Block reason:</b> {account.block_reason}</p>}
     </div>
     <section className="panel"><div className="panel-title"><h2>Order history ({report.order_count})</h2></div>
       <Table rows={asRows(report.orders)} columns={[
         {name:"Order",render:r=><><strong>{r.order_no}</strong><small>{date(r.created_at)}</small></>},
         {name:"Status",render:r=><Status value={r.status}/>},
         {name:"Payment",render:r=>label(r.payment?.method)},
         {name:"Bill + tip",render:r=>rupees(Number(r.bill?.total_paise??0)+Number(r.tip_paise??0))},
         {name:"Recorded refund",render:r=>rupees(r.refund_paise??0)},
       ]}/>
       <div className="form-actions"><button className="small secondary" disabled={fetching||page===1} onClick={()=>setPage(p=>p-1)}>Previous</button>
         <span className="muted">Page {report.orders_page}</span>
         <button className="small secondary" disabled={fetching||page*report.page_size>=report.order_count} onClick={()=>setPage(p=>p+1)}>Next</button></div>
     </section>
     <DeletionChecks checks={report.checks}/>
     <section className="panel"><h2>Recent deletion requests</h2><Table rows={asRows(report.requests)} columns={[
       {name:"Requested",render:r=>date(r.created_at)},{name:"Due",render:r=>date(r.due_at)},
       {name:"Status",render:r=><Status value={r.status}/>},
       {name:"Action",render:r=><button className="small secondary" onClick={()=>openRequest(r)}>Review details</button>},
     ]}/></section>
     <section className="panel"><h2>Recent account decisions</h2><Table rows={asRows(report.action_history)} columns={[
       {name:"Action",render:r=>label(r.action?.replace("users.",""))},{name:"Reason",render:r=>r.reason??"—"},
       {name:"Date",render:r=>date(r.created_at)},
     ]}/></section>
   </>}
 </Modal>;
}

function DeletionRequestPanel({record,save,close,busy}:{record:Doc;save:Mutation;close:()=>void;busy:boolean}){
 const [report,setReport]=useState<Data|null>(null),[error,setError]=useState(""),[fetching,setFetching]=useState(true);
 const request=useRef(0);
 const load=useCallback(async()=>{
   const current=++request.current;setFetching(true);setError("");
   try{const data=await api<Data>("/admin/portal/requests/"+record._id+"/review");if(current===request.current)setReport(data);}
   catch(e){if(current===request.current)setError(errText(e));}
   finally{if(current===request.current)setFetching(false);}
 },[record._id]);
 useEffect(()=>{void load();return()=>{request.current++;};},[load]);
 async function decide(action:"review"|"reject"|"record-checks"){
   const prompts={review:"Reason for starting review?",reject:"Reason for rejecting this deletion request? This will be sent to the customer.","record-checks":"Record what you checked. This saves an audit entry without deleting data or moving money."};
   const reason=window.prompt(prompts[action]);if(!reason?.trim())return;
   const path=action==="record-checks"?"/admin/portal/requests/":"/admin/media/requests/";
   if(await save(path+record._id+"/"+action,"POST",{reason:reason.trim()}))await load();
 }
 return <Modal title="Account deletion request" close={close}>
   {error&&<p role="alert" className="error">{error}</p>}
   <div className="panel-title"><Status value={report?.request?.status??record.status}/><button className="small secondary" disabled={fetching||busy} onClick={()=>void load()}><RefreshCw size={15}/> Refresh review</button></div>
   {!report?<p className="muted">{fetching?"Loading deletion review…":"Review details are unavailable."}</p>:<>
     <div className="detail"><p><b>Customer:</b> {report.account.name??"Unnamed"} · {report.account.email??report.account.phone??"—"}</p>
       <p><b>Requested:</b> {date(report.request.created_at)} · <b>Due:</b> {date(report.request.due_at)}</p></div>
     <DeletionChecks checks={report.checks}/>
     <div className="form-actions">
       {["pending","in_review"].includes(report.request.status)&&<button className="danger" disabled={busy||fetching||!!error} onClick={()=>void decide("reject")}>Reject request</button>}
       {report.request.status==="pending"&&<button disabled={busy||fetching||!!error} onClick={()=>void decide("review")}>Start review</button>}
       {report.request.status==="in_review"&&<button disabled={busy||fetching||!!error} onClick={()=>void decide("record-checks")}>Record checks</button>}
     </div>
     <section className="panel"><h2>Review history</h2><Table rows={asRows(report.history)} columns={[
       {name:"Action",render:r=>label(r.action?.replace("data_requests.",""))},
       {name:"Reason",render:r=>r.reason??"—"},
       {name:"Checks",render:r=>r.action==="data_requests.check"?(r.after?.checks_clear?"No issues detected":(r.after?.blockers??[]).join(" ")):"—"},
       {name:"Date",render:r=>date(r.created_at)},
     ]}/></section>
   </>}
 </Modal>;
}

function FinanceCards({items}:{items:[string,ReactNode][]}){
 return <div className="report-cards">{items.map(([name,value])=><div className="report-card" key={name}><span>{name}</span><strong>{value}</strong></div>)}</div>;
}

function DepositReviewPanel({record,save,close,busy,mutationError}:{record:Doc;save:Mutation;close:()=>void;busy:boolean;mutationError:string}){
 const [report,setReport]=useState<Data|null>(null),[error,setError]=useState(""),[fetching,setFetching]=useState(true);
 const [actual,setActual]=useState(""),[reference,setReference]=useState(""),[reason,setReason]=useState("");
 const request=useRef(0);
 const load=useCallback(async()=>{
   const current=++request.current;setFetching(true);setError("");
   try{const result=await api<Data>("/admin/portal/finance/deposits/"+record._id);if(current===request.current){setReport(result);setReference(result.entry.deposit_ref??"");setActual("");setReason("");}}
   catch(e){if(current===request.current)setError(errText(e));}
   finally{if(current===request.current)setFetching(false);}
 },[record._id]);
 useEffect(()=>{void load();return()=>{request.current++;};},[load]);
 const entry=report?.entry??record,cash=report?.cash??{};
 const paise=/^\d{1,12}(\.\d{1,2})?$/.test(actual.trim())?Math.round(Number(actual)*100):0;
 const canConfirm=!!report&&!report.duplicate_reference&&!!entry.deposit_ref?.trim()&&cash.difference_paise===0&&cash.expected_cash_paise>=0&&!cash.unknown_deposit_paise&&paise===entry.amount_paise;
 async function decide(action:"confirm"|"mismatch"|"correct"){
   if(!reason.trim())return;
   if(action==="confirm"&&(!canConfirm||!window.confirm("Confirm this exact simulated deposit? The submission already reduced the recorded cash balance; no second deduction will occur.")))return;
   const body:Data={reason:reason.trim()};
   if(action==="confirm"){body.verified_amount_paise=paise;body.expected_reference=entry.deposit_ref??"";}
   if(action==="correct"){body.reference=reference.trim();body.expected_reference=entry.deposit_ref??"";}
   if(await save("/admin/cash/"+record._id+"/"+action,"POST",body))await load();
 }
 return <Modal title="Cash deposit review" close={close}>
   {(error||mutationError)&&<p className="error" role="alert">{error||mutationError}</p>}
   <div className="panel-title"><Status value={entry.status}/><button className="small secondary" disabled={fetching||busy} onClick={()=>void load()}><RefreshCw size={15}/> Refresh review</button></div>
   {!report?<p className="muted">{fetching?"Loading deposit…":"Deposit details are unavailable."}</p>:<>
     <div className="detail"><p><b>Partner:</b> {report.partner.name??short(entry.partner_id)}</p>
       <p><b>Submitted amount:</b> {rupees(entry.amount_paise)} · <b>Reference:</b> {entry.deposit_ref||"Not provided"}</p>
       <p><b>Submitted:</b> {date(entry.created_at)}</p>
       {entry.mismatch_reason&&<p><b>Mismatch reason:</b> {entry.mismatch_reason}</p>}
     </div>
     <FinanceCards items={[
       ["Stored cash",rupees(cash.recorded_cash_paise)],["Expected cash from ledger",rupees(cash.expected_cash_paise)],
       ["Difference",rupees(cash.difference_paise)],["Unverified submissions",rupees((cash.pending_paise??0)+(cash.mismatch_paise??0)+(cash.unknown_deposit_paise??0))],
     ]}/>
     {report.duplicate_reference&&<Notice>Another deposit has this reference. Investigate before confirming.</Notice>}
     {!!cash.difference_paise&&<Notice>The stored balance does not reconcile to collection minus submitted deposits. Do not confirm until reconciled.</Notice>}
     <p className="muted">This is a simulated verification. Compare the submission with independently checked demo evidence; the system does not verify external bank transfers.</p>
     {entry.status==="pending"&&<><Field name="Verified amount in rupees"><input inputMode="decimal" placeholder="Enter independently verified amount" value={actual} onChange={e=>setActual(e.target.value)}/></Field>
       <Field name="Reason / verification note"><textarea value={reason} maxLength={500} onChange={e=>setReason(e.target.value)}/></Field>
       <div className="form-actions"><button className="danger" disabled={busy||fetching||!reason.trim()} onClick={()=>void decide("mismatch")}>Flag mismatch</button>
         <button disabled={busy||fetching||!!error||!reason.trim()||!canConfirm} onClick={()=>void decide("confirm")}>Confirm deposit</button></div>
     </>}
     {entry.status==="mismatch"&&<><Notice>Correct the reference or record resolution of a discrepancy for the same submitted amount. Amount corrections require an agreed compensating-ledger policy; the original amount cannot be edited.</Notice>
       <Field name="Verified reference"><input value={reference} maxLength={100} onChange={e=>setReference(e.target.value)}/></Field>
       <Field name="Correction reason"><textarea value={reason} maxLength={500} onChange={e=>setReason(e.target.value)}/></Field>
       <div className="form-actions"><button disabled={busy||fetching||!!error||!reason.trim()||!reference.trim()} onClick={()=>void decide("correct")}>Return for verification</button></div>
     </>}
     <section className="panel"><h2>Decision history</h2><Table rows={asRows(report.history)} columns={[
       {name:"Action",render:r=>label(r.action?.replace("cash.deposit.",""))},{name:"Reason",render:r=>r.reason??"—"},
       {name:"Reference",render:r=>r.before?.deposit_ref!==r.after?.deposit_ref?<>{r.before?.deposit_ref||"Missing"} → {r.after?.deposit_ref||"Missing"}</>:r.after?.deposit_ref??"—"},
       {name:"Date",render:r=>date(r.created_at)},
     ]}/></section>
   </>}
 </Modal>;
}

function FinanceReadPanel({record,kind,close}:{record:Doc;kind:"wallet"|"order";close:()=>void}){
 const [report,setReport]=useState<Data|null>(null),[error,setError]=useState(""),[fetching,setFetching]=useState(true);
 const target=kind==="wallet"?record.user_id:record.order_id;
 const request=useRef(0);
 const load=useCallback(async()=>{
   const current=++request.current;setFetching(true);setError("");
   try{const data=await api<Data>("/admin/portal/finance/"+(kind==="wallet"?"wallets":"orders")+"/"+target);if(current===request.current)setReport(data);}
   catch(e){if(current===request.current)setError(errText(e));}
   finally{if(current===request.current)setFetching(false);}
 },[kind,target]);
 useEffect(()=>{void load();return()=>{request.current++;};},[load]);
 return <Modal title={kind==="wallet"?"Customer wallet reconciliation":"Order payment reconciliation"} close={close}>
   {error&&<p role="alert" className="error">{error}</p>}
   <div className="form-actions"><button className="small secondary" disabled={fetching} onClick={()=>void load()}><RefreshCw size={15}/> Refresh reconciliation</button></div>
   {!report?<p className="muted">{fetching?"Checking records…":"Reconciliation unavailable."}</p>:kind==="wallet"?<>
     <h3>{report.account.name??short(target)}</h3><FinanceCards items={[
       ["Ledger credits",rupees(report.credits_paise)],["Ledger debits",rupees(report.debits_paise)],
       ["Expected balance",rupees(report.expected_paise)],["Stored balance",rupees(report.recorded_paise)],["Difference",rupees(report.difference_paise)],
     ]}/>
     {report.difference_paise!==0?<Notice>Balance discrepancy. Review the ledger and opening balance before making any adjustment.</Notice>:<p className="muted">Wallet credits less debits match the stored balance.</p>}
     <p className="muted">Assumes an opening balance of zero. This report never changes a wallet.</p>
   </>:<>
     <div className="panel-title"><h3>{report.order.order_no}</h3><Status value={report.order.status}/></div>
     <FinanceCards items={[
       ["Bill (excluding tip)",rupees(report.order.bill?.total_paise)],["Tip",rupees(report.order.tip_paise??0)],
       ["Verified wallet debits",rupees(report.wallet_charged_paise)],["Recorded cash collection",rupees(report.cash_collected_paise)],
       ["Credited refunds",rupees(report.wallet_refunded_paise)],["Order refund total",rupees(report.order.refund_paise??0)],
       ["Remaining calculated refund cap",rupees(report.remaining_refundable_paise)],["Recorded partner earnings",report.earning?rupees(report.earning.total_paise):"Not recorded"],
     ]}/>
     {report.issues?.length?<Notice><ul>{(report.issues as string[]).map(issue=><li key={issue}>{issue}</li>)}</ul></Notice>:<p className="muted">No discrepancies detected by these checks.</p>}
     <p className="muted">The refund cap is a calculation, not approval; issue eligible refunds through Complaints. Recorded earnings do not establish that a partner has been paid.</p>
   </>}
 </Modal>;
}

function ComplaintReviewPanel({record,save,close,busy,mutationError}:{record:Doc;save:Mutation;close:()=>void;busy:boolean;mutationError:string}){
 const [report,setReport]=useState<Data|null>(null),[error,setError]=useState(""),[fetching,setFetching]=useState(true);
 const [selected,setSelected]=useState(""),[reason,setReason]=useState(""),[amount,setAmount]=useState("");
 const request=useRef(0);
 const load=useCallback(async()=>{
   const current=++request.current;setFetching(true);setError("");
   try{const data=await api<Data>("/admin/portal/complaints/"+record._id);if(current===request.current)setReport(data);}
   catch(e){if(current===request.current)setError(errText(e));}
   finally{if(current===request.current)setFetching(false);}
 },[record._id]);
 useEffect(()=>{void load();return()=>{request.current++;};},[load]);
 const complaint=report?.complaint??record,order=report?.order,refund=report?.refund;
 const evidence=asRows(report?.evidence),canRefund=!!refund?.eligible;
 let paise=0;try{paise=money(amount);}catch{/* Only enable for a valid amount. */}
 const refundAmountValid=paise>0&&paise<=Math.min(refund?.remaining_paise??0,10_000_000);
 async function decide(action:"refund"|"reject"|"replacement"|"resolve"){
   if(!reason.trim())return;
   if(action==="refund"&&(!canRefund||!refundAmountValid||!window.confirm("Credit "+rupees(paise)+" to this customer's simulated wallet? This closes the complaint and records the reason.")))return;
   if(action==="replacement"&&!window.confirm("Record the agreed replacement arrangement? No replacement order will be created automatically."))return;
   const path=action==="refund"?"/admin/ops/refunds/":action==="resolve"?"/admin/portal/complaints/":"/admin/complaints/";
   const suffix=action==="refund"?"":action==="resolve"?"/resolve":"/decide";
   const body=action==="refund"?{amount_paise:paise,reason:reason.trim()}:action==="resolve"?{reason:reason.trim()}:{action,refund_paise:0,note:reason.trim()};
   if(await save(path+record._id+suffix,"POST",body)){setReason("");setAmount("");await load();}
 }
 return <Modal title={"Support case "+complaint.ticket_no} close={close}>
   {(error||mutationError)&&<p className="error" role="alert">{error||mutationError}</p>}
   <div className="panel-title"><Status value={complaint.status}/><button className="small secondary" disabled={fetching||busy} onClick={()=>void load()}><RefreshCw size={15}/> Refresh case</button></div>
   {!report?<p className="muted">{fetching?"Loading case…":"Case details are unavailable."}</p>:<>
     <div className="detail">
       <p><b>Reported by:</b> {report.reporter?.name??short(complaint.raised_by)} · {label(report.reporter_role)} {report.reporter?.phone||report.reporter?.email?" · "+(report.reporter?.phone??report.reporter?.email):""}</p>
       <p><b>Order:</b> {order?.order_no??short(complaint.order_id)} {order&&<Status value={order.status}/>}</p>
       <p><b>Issue:</b> {label(complaint.type)} · {date(complaint.created_at)}</p><p>{complaint.description||"No description."}</p>
       {order&&<p><b>Current assigned partner:</b> {order.partner_id?short(order.partner_id):"Unassigned"}</p>}
       {report.linkage_issue&&<Notice>{report.linkage_issue} Investigate with the team before deciding.</Notice>}
       {complaint.resolution&&<p><b>Resolution:</b> {complaint.resolution}</p>}
       {!complaint.resolution&&complaint.decision?.note&&<p><b>Decision:</b> {complaint.decision.note}</p>}
     </div>
     <section className="panel"><h2>Private complaint evidence</h2>
       <Table rows={evidence} columns={[
         {name:"Photo",render:r=>r.filename},
         {name:"Review",render:r=>r.valid?<Status value={r.viewed?"viewed":"not viewed"}/>:<><Status value="invalid"/><small>{r.issue}</small></>},
         {name:"Action",render:r=>r.valid?<button className="small secondary" disabled={selected===r._id} onClick={()=>setSelected(r._id)}>Open photo</button>:"—"},
       ]}/>
       {selected&&evidence.some(r=>r._id===selected&&r.valid)&&<FilePreview fileId={selected} path={"/admin/portal/complaints/"+record._id+"/evidence/"+selected} onLoaded={load}/>}
       {evidence.length===0&&<p className="muted">No photos were submitted; evidence is optional.</p>}
       {report.evidence_issues?.length>0&&<Notice><ul>{report.evidence_issues.map((issue:string)=><li key={issue}>{issue}</li>)}</ul></Notice>}
     </section>
     {report.reporter_role==="customer"&&<section className="panel"><h2>Refund eligibility</h2>
       <FinanceCards items={[
         ["Order bill",rupees(refund.bill_paise)],["Tip (excluded)",rupees(refund.tip_paise)],
         ["Recorded payment evidence",rupees(refund.verified_payment_paise)],["Credited refunds",rupees(refund.credited_refunds_paise)],
         ["Remaining eligible bill",rupees(refund.remaining_paise)],
       ]}/>
       {refund.blockers?.length>0&&<Notice><ul>{refund.blockers.map((issue:string)=><li key={issue}>{issue}</li>)}</ul></Notice>}
       {complaint.status==="open"&&canRefund&&<><Field name="Refund amount in rupees"><input value={amount} inputMode="decimal" onChange={e=>setAmount(e.target.value)} placeholder="Enter partial refund amount"/></Field>
         <button className="small secondary" disabled={fetching||busy||refund.remaining_paise>10_000_000} onClick={()=>setAmount((refund.remaining_paise/100).toFixed(2))}>Use full remaining refund</button></>}
       <p className="muted">Refunds are credited to the simulated wallet once per complaint, with cumulative order-level limits.</p>
     </section>}
     {complaint.status==="open"&&!report.linkage_issue&&<section className="panel"><h2>Record resolution</h2>
       <Field name="Reason or resolution (sent to reporter)"><textarea rows={3} value={reason} maxLength={500} onChange={e=>setReason(e.target.value)} placeholder="Explain the investigation and decision"/></Field>
       <div className="form-actions">
         <button className="danger" disabled={busy||fetching||!reason.trim()||!report.can_reject} onClick={()=>void decide("reject")}>Reject case</button>
         {report.reporter_role==="customer"&&order?.status==="delivered"&&<button className="secondary" disabled={busy||fetching||!reason.trim()||!report.can_replace||!!error} onClick={()=>void decide("replacement")}>Record replacement</button>}
         <button className="secondary" disabled={busy||fetching||!reason.trim()||!report.can_resolve||!!error} onClick={()=>void decide("resolve")}>Resolve without refund</button>
         {canRefund&&<button disabled={busy||fetching||!reason.trim()||!refundAmountValid||!!error} onClick={()=>void decide("refund")}>Credit refund</button>}
       </div>
       <p className="muted">Record actual resolution only after investigating. Resolving a report does not change delivery status, issue a delivery code, or assign a partner. Use Orders for those actions.</p>
     </section>}
     <section className="panel"><h2>Case audit history</h2><Table rows={asRows(report.history)} columns={[
       {name:"Action",render:r=>label(r.action?.replace("complaints.",""))},
       {name:"Reason",render:r=>r.reason??(r.after?.file_id?"Photo preview opened":"—")},{name:"Date",render:r=>date(r.created_at)},
     ]}/></section>
   </>}
 </Modal>;
}

function ReviewModerationPanel({record,save,close,busy,mutationError}:{record:Doc;save:Mutation;close:()=>void;busy:boolean;mutationError:string}){
 const [report,setReport]=useState<Data|null>(null),[error,setError]=useState(""),[fetching,setFetching]=useState(true),[reason,setReason]=useState("");
 const request=useRef(0);
 const load=useCallback(async()=>{
   const current=++request.current;setFetching(true);setError("");
   try{const data=await api<Data>("/admin/portal/reviews/"+record.order_id+"/"+record.kind);if(current===request.current)setReport(data);}
   catch(e){if(current===request.current)setError(errText(e));}
   finally{if(current===request.current)setFetching(false);}
 },[record.order_id,record.kind]);
 useEffect(()=>{void load();return()=>{request.current++;};},[load]);
 const review=report?.review;
 async function decide(){
   if(!reason.trim()||!review)return;
   const action=review.hidden?"restore":"hide";
   if(await save("/admin/media/reviews/"+record.order_id+"/"+record.kind+"/"+action,"POST",{reason:reason.trim()})){setReason("");await load();}
 }
 return <Modal title="Review moderation" close={close}>
   {(error||mutationError)&&<p className="error" role="alert">{error||mutationError}</p>}
   <div className="form-actions"><button className="small secondary" disabled={fetching||busy} onClick={()=>void load()}><RefreshCw size={15}/> Refresh review</button></div>
   {!report?<p className="muted">{fetching?"Loading review…":"Review unavailable."}</p>:<>
     <div className="detail"><p><b>Order:</b> {report.order_no} · {label(record.kind)} review</p>
       <p className="rating"><Star size={15}/>{review.stars}/5 <Status value={review.hidden?"hidden":"available"}/></p>
       <p>{review.text||"No written review."}</p>{review.hide_reason&&<p><b>Hide reason:</b> {review.hide_reason}</p>}
     </div>
     <Field name="Moderation reason (sent to reviewer)"><textarea maxLength={500} value={reason} onChange={e=>setReason(e.target.value)} rows={3}/></Field>
     <div className="form-actions"><button className={review.hidden?"":"danger"} disabled={busy||fetching||!!error||!reason.trim()} onClick={()=>void decide()}>{review.hidden?"Restore review":"Hide review"}</button></div>
     <p className="muted">Moderation changes visibility only; the original review remains in the order.</p>
     <section className="panel"><h2>Moderation history</h2><Table rows={asRows(report.history)} columns={[
       {name:"Action",render:r=>label(r.action?.replace("reviews.",""))},{name:"Reason",render:r=>r.reason??r.after?.reason??"—"},
       {name:"Date",render:r=>date(r.created_at)},
     ]}/></section>
   </>}
 </Modal>;
}

function PhotoForm({meal,close,onSaved}:{meal:Doc;close:()=>void;onSaved:()=>Promise<void>}){
 const [file,setFile]=useState<File|null>(null);const [busy,setBusy]=useState(false);const [error,setError]=useState("");
 async function upload(e:FormEvent){e.preventDefault();if(!file)return;setError("");if(file.size>5*1024*1024){setError("Maximum file size is 5 MB.");return;}setBusy(true);
 try{const data=new FormData();data.append("file",file);const res=await fetch(BASE+"/admin/media/meals/"+meal._id+"/photo",{method:"POST",credentials:"include",body:data});const j=await res.json();if(!res.ok||!j.success)throw new Error(j?.message||"Upload failed.");await onSaved();close();}catch(e){setError(errText(e));}finally{setBusy(false);}}
 return <Modal title={"Meal photo: "+meal.name} close={close}>{meal.photo_file_id?<FilePreview fileId={meal.photo_file_id}/>:<Empty message="No photo linked yet."/>}<form onSubmit={upload} className="form-grid"><div className="wide"><Field name="PNG or JPEG image (max 5 MB)"><input type="file" accept="image/png,image/jpeg" required onChange={e=>setFile(e.target.files?.[0]??null)}/></Field></div>{error&&<p className="error wide" role="alert">{error}</p>}<div className="form-actions wide"><button disabled={busy||!file}>{busy?"Uploading…":"Upload photo"}</button></div></form></Modal>;
}

function Portal({user,onLogout,onExpired}:{user:User;onLogout:()=>Promise<void>;onExpired:()=>void}){
  const [view,setView]=useState<View>("Dashboard");const [data,setData]=useState<Data>({});const [loading,setLoading]=useState(true);const [busy,setBusy]=useState(false);const [error,setError]=useState("");const [success,setSuccess]=useState("");const [query,setQuery]=useState("");const [filter,setFilter]=useState("all");const [side,setSide]=useState(false);const [financeTab,setFinanceTab]=useState("deposits");
  const [modal,setModal]=useState<{kind:"meal"|"catalog"|"order"|"detail"|"wallet"|"photo"|"files"|"request"|"deposit"|"finance-wallet"|"finance-order"|"complaint"|"moderate"|"audit";row?:Doc}|null>(null);
  const [prep,setPrep]=useState("30"); const requestId=useRef(0);const pending=useRef(false);
  const [financePage,setFinancePage]=useState(1),[financeStatus,setFinanceStatus]=useState("all");
  const [supportPage,setSupportPage]=useState(1),[reporterFilter,setReporterFilter]=useState("all"),[reviewKind,setReviewKind]=useState("all"),[reviewVisibility,setReviewVisibility]=useState("all");
  const supportQuery=view==="Complaints"||view==="Reviews"?query.trim():"";
  const [auditPage,setAuditPage]=useState(1);
  const auditQuery=view==="Audit logs"?query.trim():"";
  const [customerPage,setCustomerPage]=useState(1);
  const customerQuery=view==="Customers"?query.trim():"";
  const [reportPeriod,setReportPeriod]=useState<ReportPeriod>("7d");
  const activeRequest=useRef<number|null>(null);
  const close=useCallback(()=>setModal(null),[]);
  const load=useCallback(async(quiet=false)=>{
    if(quiet&&activeRequest.current!==null)return;
    const id=++requestId.current;activeRequest.current=id;
    if(!quiet){setLoading(true);setError("");}
    try{
      let result:Data;
      if(view==="Dashboard"){
        const [overview,report]=await Promise.all([
          api<Data>("/admin/portal/overview"),
          api<DashboardReport>("/admin/portal/metrics?period="+reportPeriod)
            .then(metrics=>({metrics})).catch(e=>{
              if(e instanceof ApiError&&e.status===401)throw e;
              return {metricsError:errText(e)};
            }),
        ]);
        result={...overview,...report};
      }
      else if(view==="Meals"){const [meals,catalog]=await Promise.all([api<Doc[]>("/admin/menu-items"),api<Data>("/admin/portal/catalog")]);result={rows:meals,...catalog};}
      else if(view==="Categories"||view==="Cuisines"){const c=await api<Data>("/admin/portal/catalog");result={rows:c[view.toLowerCase()]};}
      else if(view==="Orders"){result={rows:await api("/admin/orders"+(filter!=="all"?"?status="+encodeURIComponent(filter):""))};}
      else if(view==="Reviews"){result=await api<Data>("/admin/portal/reviews?"+new URLSearchParams({q:supportQuery,page:String(supportPage),kind:reviewKind,visibility:reviewVisibility}));}
      else if(view==="Customers"){result=await api<Data>("/admin/portal/customers?"+new URLSearchParams({q:customerQuery,status:filter,page:String(customerPage)}));}
      else if(view==="Delivery partners"){result={rows:await api("/admin/users?role=partner")};}
      else if(view==="Finance"){
        const [overview,records]=await Promise.all([
          api<Data>("/admin/portal/finance/overview"),
          api<Data>("/admin/portal/finance/records?"+new URLSearchParams({kind:financeTab,status:financeStatus,page:String(financePage)})),
        ]);result={overview,...records};
      }
      else if(view==="Settings")result={record:await api("/admin/settings")};
      else if(view==="Audit logs")result=await api<Data>("/admin/portal/audit-history?"+new URLSearchParams({q:auditQuery,page:String(auditPage)}));
      else if(view==="Complaints")result=await api<Data>("/admin/portal/complaints?"+new URLSearchParams({q:supportQuery,page:String(supportPage),status:filter,reporter:reporterFilter}));
      else {const route={"Alerts":"/admin/alerts","Data requests":"/admin/portal/requests"}[view as "Alerts"|"Data requests"];result={rows:await api(route)};}
      if(id===requestId.current){setData(result);setError("");}
    }catch(e){if(id===requestId.current){if(e instanceof ApiError&&e.status===401)onExpired();else setError(errText(e));}}
    finally{if(id===requestId.current){activeRequest.current=null;setLoading(false);}}
  },[view,filter,reportPeriod,onExpired,customerQuery,customerPage,financeTab,financeStatus,financePage,supportQuery,supportPage,reporterFilter,reviewKind,reviewVisibility,auditQuery,auditPage]);
  useEffect(()=>{setData({});void load();return ()=>{requestId.current++;activeRequest.current=null;};},[load]);
  // Poll only the visible dashboard. Quiet refreshes preserve the current screen.
  useEffect(()=>{
    if(view!=="Dashboard")return;
    const refresh=()=>{if(document.visibilityState==="visible")void load(true);};
    const timer=window.setInterval(refresh,30000);
    document.addEventListener("visibilitychange",refresh);
    return ()=>{window.clearInterval(timer);document.removeEventListener("visibilitychange",refresh);};
  },[view,load]);
  function go(v:View,status="all"){setView(v);setQuery("");setCustomerPage(1);setSupportPage(1);setAuditPage(1);setReporterFilter("all");setReviewKind("all");setReviewVisibility("all");setFinancePage(1);setFinanceStatus("all");setFilter(status);setSuccess("");setError("");setSide(false);setModal(null);}
  const mutate:Mutation=async(path,method,body)=>{
    if(pending.current)return false;pending.current=true;setBusy(true);setError("");setSuccess("");
    try{await api(path,method,body);setSuccess("Saved successfully.");await load();return true;}
    catch(e){if(e instanceof ApiError&&e.status===401)onExpired();else setError(errText(e));return false;}
    finally{pending.current=false;setBusy(false);}
  };
  const reasonOnly=async(path:string,question:string)=>{const reason=window.prompt(question);if(reason?.trim())await mutate(path,"POST",{reason:reason.trim()});};
  const confirmAction=async(path:string,body:Data,question:string)=>{if(window.confirm(question))await mutate(path,"POST",body);};
  async function removePartner(order:Doc){
    if(order.status!=="ready"||!order.partner_id||!order.updated_at||!order.status_history?.length)return;
    const reason=window.prompt("Reason for removing this partner? The ready order will become available to other eligible partners.");
    if(!reason?.trim())return;
    if(await mutate("/admin/ops/orders/"+order._id+"/unassign","POST",{
      partner_id:order.partner_id,expected_updated_at:order.updated_at,
      expected_history_length:order.status_history.length,reason:reason.trim(),
    }))close();
  }
  async function reissueDeliveryCode(order:Doc){
    if(order.status!=="picked_up"||!order.partner_id||!order.updated_at||!order.status_history?.length)return;
    const reason=window.prompt("Confirm the recipient's reported verification problem. Enter the reason for issuing a fresh delivery code.");
    if(!reason?.trim())return;
    if(!window.confirm("Issue a fresh code to the existing recipient's simulated inbox? The previous code will no longer work. This does not complete delivery."))return;
    if(await mutate("/admin/ops/orders/"+order._id+"/reissue-delivery-otp","POST",{
      partner_id:order.partner_id,expected_updated_at:order.updated_at,
      expected_history_length:order.status_history.length,reason:reason.trim(),
    })){close();setSuccess("New delivery code issued to the recipient. The previous code is invalid.");}
  }
  const rows=asRows(data.rows).filter(r=>["Customers","Complaints","Reviews","Audit logs"].includes(view)||!query.trim()||Object.values(r).filter(v=>typeof v==="string").some(v=>String(v).toLowerCase().includes(query.toLowerCase().trim())));
  const cats=asRows(data.categories), cuisines=asRows(data.cuisines);
  const button=(text:string,fn:()=>void,style="secondary")=><button className={"small "+style} disabled={busy} onClick={fn}>{text}</button>;
  let content:ReactNode=null;
  if(view==="Dashboard"){
    const counts=data.counts??{};const tiles=[["Pending orders","placed","Orders"],["Active orders","active_orders","Orders"],["Delivered (all time)","delivered","Orders"],["Pending approvals","partners_pending","Delivery partners"],["Customers","customers","Customers"],["Menu items","meals","Meals"],["Sold out","sold_out","Meals"],["Open complaints","complaints","Complaints"],["Pending deposits","deposits","Finance"]] as const;
    content=<><div className="stats">{tiles.map(([t,k,v])=><button className="stat" key={k} onClick={()=>go(v,k==="placed"?"placed":k==="delivered"?"delivered":k==="complaints"?"open":"all")}><span>{t}</span><strong>{counts[k]??"—"}</strong><ChevronRight size={17}/></button>)}</div>
      <DashboardMetrics report={data.metrics} error={data.metricsError} period={reportPeriod}
        onPeriod={setReportPeriod} openOrders={status=>go("Orders",status)}/>
      <section className="panel"><div className="panel-title"><h2>Recent orders</h2>{button("View orders",()=>go("Orders"))}</div><Table rows={asRows(data.recent_orders)} columns={[{name:"Order",render:r=>r.order_no},{name:"Status",render:r=><Status value={r.status}/>},{name:"Total",render:r=>rupees(r.bill?.total_paise)},{name:"Created",render:r=>date(r.created_at)}]}/></section></>;
  }else if(view==="Meals"){
    content=<section className="panel"><div className="panel-title"><h2>Menu catalogue</h2><button onClick={()=>setModal({kind:"meal"})}><Plus size={17}/> Add item</button></div>
      <Table rows={rows.filter(r=>filter==="all"||(filter==="deleted"?r.deleted:!r.deleted&&(filter==="available"?r.in_stock:!r.in_stock)))} columns={[{name:"Meal",render:r=><><strong>{r.name}</strong><small>{r.restaurant_name} · {r.item_type??"meal"}</small></>},{name:"Cuisine",render:r=>cuisines.find(x=>x._id===r.cuisine_id)?.name??"—"},{name:"Price",render:r=>rupees(r.price_paise)},{name:"Stock",render:r=><Status value={r.deleted?"deleted":r.in_stock?"available":"sold out"}/>},{name:"Actions",render:r=>r.deleted?"Archived":<div className="actions">{button("Edit",()=>setModal({kind:"meal",row:r}))}{button(r.photo_file_id?"Photo":"Add photo",()=>setModal({kind:"photo",row:r}))}{button(r.in_stock?"Sell out":"Restock",()=>void mutate("/admin/menu-items/"+r._id,"PATCH",{in_stock:!r.in_stock}))}{button("Archive",()=>{if(window.confirm("Archive this item? It will no longer be orderable."))void mutate("/admin/menu-items/"+r._id,"DELETE");},"danger")}</div>}]}/>
      <p className="muted">Combo availability at checkout also depends on individual component meals. An archived meal is never hard-deleted.</p></section>;
  }else if(view==="Categories"||view==="Cuisines"){
    content=<section className="panel"><div className="panel-title"><h2>{view}</h2><button onClick={()=>setModal({kind:"catalog"})}><Plus size={17}/> Add</button></div><Table rows={rows} columns={[{name:"Name",render:r=>r.name},...(view==="Categories"?[{name:"Order",render:(r:Doc)=>r.order??0}]:[]),{name:"Visibility",render:r=><Status value={r.hidden?"hidden":"available"}/>},{name:"Actions",render:r=>button("Edit",()=>setModal({kind:"catalog",row:r}))}]}/><p className="muted">Hiding a category does not automatically hide every associated meal.</p></section>;
  }else if(view==="Orders"){
    content=<section className="panel"><Table rows={rows} columns={[{name:"Order",render:r=><><strong>{r.order_no}</strong><small>{date(r.created_at)}</small>{r.status==="placed"&&<small>{r.accept_by?"Accept by "+deadlineDate(r.accept_by):"No saved acceptance deadline"}</small>}{r.cancelled_by==="timeout"&&<small>Automatic cancellation</small>}</>},{name:"Items",render:r=>(r.items??[]).map((x:Data)=>x.qty+" × "+x.name).join(", ")},{name:"Status",render:r=><><Status value={r.status}/>{r.status==="picked_up"&&(r.otp_locked||r.otp_attempts>=5)&&<small className="status bad">OTP verification paused</small>}</>},{name:"Total",render:r=>rupees(r.bill?.total_paise)},{name:"Payment",render:r=>label(r.payment?.method)},{name:"Delivery partner",render:r=>r.partner_id?<><strong>{r.assigned_partner?.name??"Assigned partner"}</strong><small>{short(r.partner_id)}</small></>:<span className="muted">Unassigned</span>},{name:"Actions",render:r=><div className="actions">{button("Details",()=>setModal({kind:"order",row:r}))}{r.status==="placed"&&button("Accept",()=>{setPrep("30");setModal({kind:"order",row:r});})}{r.status==="accepted"&&button("Preparing",()=>void confirmAction("/admin/orders/"+r._id+"/preparing",{},"Start preparing this order?"))}{r.status==="preparing"&&button("Ready",()=>void confirmAction("/admin/orders/"+r._id+"/ready",{},"Mark this order ready?"))}{["placed","accepted","preparing","ready"].includes(r.status)&&button("Cancel",()=>void reasonOnly("/admin/ops/orders/"+r._id+"/cancel","Reason for cancelling this order? Verified prepaid funds will be refunded to the demo wallet."),"danger")}</div>}]}/><Notice>Manual cancellation before pickup is transactional and restores verified prepaid funds once. A ready order can be returned to the available partner queue from its details. New orders automatically expire if not accepted by their saved deadline. The worker reconciles refunds; review any payment discrepancies in Alerts.</Notice></section>;
  }else if(view==="Delivery partners"||view==="Customers"){
    const partners=view==="Delivery partners";
    content=<section className="panel"><Table rows={partners&&filter!=="all"?rows.filter(r=>r.status===filter):rows} columns={[{name:"Name",render:r=><><strong>{r.name??"Unnamed"}</strong><small>{r.email??r.phone??"—"}</small></>},{name:"Status",render:r=><><Status value={r.status}/>{partners&&r.status==="pending"&&<small>{r.partner?.documents_file_ids?.length?"Submitted documents":"Awaiting documents"}</small>}</>},...(partners?[{name:"Online",render:(r:Doc)=>r.partner?.online?"Yes":"No"},{name:"Vehicle",render:(r:Doc)=>r.partner?.vehicle?.number??"Not provided"},{name:"Cash held",render:(r:Doc)=>rupees(r.partner?.cash_in_hand_paise)}]:[{name:"Wallet balance",render:(r:Doc)=>rupees(r.wallet_balance_paise)}]),{name:"Actions",render:r=><div className="actions">{button(partners&&["pending","rejected"].includes(r.status)?"Review application":"Details",()=>setModal({kind:"detail",row:r}))}{!partners&&button("Wallet",()=>setModal({kind:"wallet",row:r}))}{r.status==="active"&&button("Block",()=>void reasonOnly("/admin/ops/accounts/"+r._id+"/block","Reason for blocking? Open orders, complaints and unsettled partner cash must be resolved first."),"danger")}{r.status==="blocked"&&button("Unblock",()=>void reasonOnly("/admin/ops/accounts/"+r._id+"/unblock","Reason for unblocking?"))}</div>}]}/><Notice>{partners?"Review documents and vehicle details before approving. A rejected application can be reopened for corrections. Accounts with outstanding work cannot be blocked.":"Accounts with outstanding work cannot be blocked. Review deletion requests from customer details or Data requests."}</Notice>{!partners&&<div className="form-actions"><button className="small secondary" disabled={loading||customerPage<=1} onClick={()=>setCustomerPage(p=>p-1)}>Previous</button><span className="muted">Page {data.page??customerPage} · {data.total??0} customers</span><button className="small secondary" disabled={loading||customerPage*(data.page_size??25)>=(data.total??0)} onClick={()=>setCustomerPage(p=>p+1)}>Next</button></div>}</section>;
  }else if(view==="Complaints"){
    content=<section className="panel"><Table rows={rows} columns={[
      {name:"Ticket",render:r=><><strong>{r.ticket_no}</strong><small>{date(r.created_at)}</small></>},
      {name:"Reported by",render:r=><><strong>{r.person?.name??short(r.raised_by)}</strong><small>{label(r.reporter_role)}</small></>},
      {name:"Issue",render:r=><><strong>{label(r.type)}</strong><small>{r.description}</small></>},
      {name:"Order",render:r=><>{r.order?.order_no??short(r.order_id)}{r.order?.status&&<small>{label(r.order.status)}</small>}</>},
      {name:"Status",render:r=><><Status value={r.status}/>{r.decision?.action&&<small>{label(r.decision.action)}</small>}</>},
      {name:"Evidence",render:r=>(r.photo_file_ids?.length??0)+" photos"},
      {name:"Action",render:r=>button("Review case",()=>setModal({kind:"complaint",row:r}))},
    ]}/><Notice>Review order context and linked evidence before deciding. Partner and customer reports can be resolved without changing the order or moving money.</Notice><div className="form-actions"><button className="small secondary" disabled={loading||supportPage<=1} onClick={()=>setSupportPage(p=>p-1)}>Previous</button><span className="muted">Page {data.page??supportPage} · {data.total??0} records</span><button className="small secondary" disabled={loading||supportPage*(data.page_size??25)>=(data.total??0)} onClick={()=>setSupportPage(p=>p+1)}>Next</button></div></section>;
  }else if(view==="Finance"){
    const overview=data.overview??{},cash=overview.cash??{},selected=asRows(data.rows),limit=overview.cash_limit_paise;
    content=<>
      <section className="panel"><h2>Finance overview · all time</h2>
        <FinanceCards items={[
          ["Stored partner cash",rupees(cash.recorded_cash_paise)],["Expected ledger cash",rupees(cash.expected_cash_paise)],
          ["Cash difference",rupees(cash.difference_paise)],["Confirmed deposits",rupees(cash.confirmed_paise)],
          ["Pending deposits",rupees(cash.pending_paise)],["Deposit mismatches",rupees(cash.mismatch_paise)],
          ["Unclassified deposits",rupees(cash.unknown_deposit_paise)],
          ["Wallet credits",rupees(overview.wallet?.credit?.amount_paise)],["Wallet debits",rupees(overview.wallet?.debit?.amount_paise)],
          ["Recorded earnings",rupees(overview.earnings?.total_paise)],
        ]}/>
        <p className="muted">All amounts are simulated and based on stored records. Partner earnings are not confirmed settlements. {limit!=null?"Configured partner cash limit: "+rupees(limit)+".":""}</p>
      </section>
      <div className="tabs">{[["deposits","Cash deposits"],["partners","Partner cash"],["wallets","Wallet history"],["earnings","Partner earnings"]].map(([key,name])=><button key={key} className={financeTab===key?"":"secondary"} onClick={()=>{setFinanceTab(key);setFinancePage(1);setFinanceStatus("all");}}>{name}</button>)}</div>
      <section className="panel">
        {financeTab==="deposits"&&<><div className="panel-title"><h2>Deposit verification</h2><select aria-label="Deposit status" value={financeStatus} onChange={e=>{setFinanceStatus(e.target.value);setFinancePage(1);}}>{["all","pending","mismatch","confirmed"].map(x=><option key={x} value={x}>{x==="all"?"All statuses":label(x)}</option>)}</select></div>
          <Table rows={selected} columns={[
            {name:"Reference",render:r=><><strong>{r.deposit_ref||"Missing"}</strong><small>{date(r.created_at)}</small></>},
            {name:"Partner",render:r=>r.account_name??short(r.partner_id)},
            {name:"Amount",render:r=>rupees(r.amount_paise)},{name:"Status",render:r=><Status value={r.status}/>},
            {name:"Action",render:r=>button("Review",()=>setModal({kind:"deposit",row:r}))},
          ]}/><Notice>Submission currently deducts recorded partner cash. Confirmation verifies the same deposit without deducting again. Reference corrections preserve the amount and decision history.</Notice></>}
        {financeTab==="partners"&&<><h2>Partner cash reconciliation</h2><Table rows={selected} columns={[
          {name:"Partner",render:r=><><strong>{r.name??short(r._id)}</strong><small>{r.email??"—"}</small></>},
          {name:"Stored cash",render:r=><>{rupees(r.cash?.recorded_cash_paise)}{limit!=null&&r.cash?.recorded_cash_paise>=limit&&<small className="status bad">At cash limit</small>}</>},
          {name:"Collected",render:r=>rupees(r.cash?.collected_paise)},
          {name:"Submitted",render:r=>rupees(r.cash?.submitted_paise)},
          {name:"Unverified",render:r=>rupees((r.cash?.pending_paise??0)+(r.cash?.mismatch_paise??0)+(r.cash?.unknown_deposit_paise??0))},
          {name:"Difference",render:r=><>{rupees(r.cash?.difference_paise)}{r.cash?.difference_paise!==0&&<small className="status bad">Review</small>}</>},
          {name:"Recorded earnings",render:r=>rupees(r.earnings?.total_paise)},
        ]}/><Notice>Expected cash equals collections less all submitted deposits under the existing partner accounting behavior. A difference requires investigation; no balance is automatically changed.</Notice></>}
        {financeTab==="wallets"&&<><h2>Wallet transactions</h2><Table rows={selected} columns={[
          {name:"Customer",render:r=>r.account_name??short(r.user_id)},{name:"Type",render:r=>label(r.type)},
          {name:"Amount",render:r=>rupees(r.amount_paise)},{name:"Reason",render:r=><>{label(r.reason)}{r.note&&<small>{r.note}</small>}</>},
          {name:"Balance after",render:r=>rupees(r.balance_after_paise)},{name:"Date",render:r=>date(r.created_at)},
          {name:"Checks",render:r=><div className="actions">{button("Wallet",()=>setModal({kind:"finance-wallet",row:r}))}{r.order_id&&button("Order",()=>setModal({kind:"finance-order",row:r}))}</div>},
        ]}/><p className="muted">Use Customers for wallet adjustments and Complaints for eligible refunds. Each movement keeps its existing ledger and retry key.</p></>}
        {financeTab==="earnings"&&<><h2>Recorded partner earnings</h2><Table rows={selected} columns={[
          {name:"Partner",render:r=>r.account_name??short(r.partner_id)},{name:"Order",render:r=>short(r.order_id)},
          {name:"Base",render:r=>rupees(r.base_paise)},{name:"Distance",render:r=>rupees(r.distance_paise)},{name:"Tip",render:r=>rupees(r.tip_paise??0)},
          {name:"Total",render:r=>rupees(r.total_paise)},{name:"Action",render:r=>button("Verify order",()=>setModal({kind:"finance-order",row:r}))},
        ]}/><Notice>No settlement ledger is currently defined. These are recorded earnings, not proof of payment or a settlement instruction.</Notice></>}
        <div className="form-actions"><button className="small secondary" disabled={loading||financePage<=1} onClick={()=>setFinancePage(p=>p-1)}>Previous</button><span className="muted">Page {data.page??financePage} · {data.total??0} records</span><button className="small secondary" disabled={loading||financePage*(data.page_size??25)>=(data.total??0)} onClick={()=>setFinancePage(p=>p+1)}>Next</button></div>
      </section>
    </>;
  }else if(view==="Reviews"){
    content=<section className="panel"><Table rows={rows} columns={[
      {name:"Order",render:r=>r.order_no},{name:"Kind",render:r=>label(r.kind)},
      {name:"Rating",render:r=><span className="rating"><Star size={15}/>{r.stars}/5</span>},
      {name:"Review",render:r=>r.text||"—"},
      {name:"Status",render:r=><><Status value={r.hidden?"hidden":"available"}/>{r.hide_reason&&<small>{r.hide_reason}</small>}</>},
      {name:"Action",render:r=>button("Moderate",()=>setModal({kind:"moderate",row:r}))},
    ]}/><p className="muted">Hide or restore a review with an explanation. Original reviews remain on the order.</p><div className="form-actions"><button className="small secondary" disabled={loading||supportPage<=1} onClick={()=>setSupportPage(p=>p-1)}>Previous</button><span className="muted">Page {data.page??supportPage} · {data.total??0} records</span><button className="small secondary" disabled={loading||supportPage*(data.page_size??25)>=(data.total??0)} onClick={()=>setSupportPage(p=>p+1)}>Next</button></div></section>;
  }else if(view==="Settings"){
    content=data.record?<><SettingsForm key={JSON.stringify(data.record)} record={data.record} save={mutate} busy={busy}/><SettingsHistory key={data.record.updated_at??"initial"} revision={data.record.updated_at}/></>:<Empty/>;
  }else if(view==="Audit logs"){
    content=<section className="panel"><Table rows={asRows(data.items)} columns={[
      {name:"Action",render:r=>r.action},{name:"Actor",render:r=>r.actor_role==="system"?"System":<>{short(r.actor_id)}<small>{r.actor_role??"Legacy"}</small></>},
      {name:"Target",render:r=><>{r.target?.type??"—"}<small>{r.target?.id??"—"}</small></>},
      {name:"Reason",render:r=>r.reason??"—"},{name:"Date",render:r=>deadlineDate(r.created_at)},
      {name:"Action details",render:r=>button("View changes",()=>setModal({kind:"audit",row:r}))}
    ]}/><div className="form-actions"><button className="small secondary" disabled={loading||auditPage<=1} onClick={()=>setAuditPage(p=>p-1)}>Previous</button><span className="muted">Page {data.page??auditPage} · {data.total??0} records</span><button className="small secondary" disabled={loading||auditPage*(data.page_size??25)>=(data.total??0)} onClick={()=>setAuditPage(p=>p+1)}>Next</button></div></section>;
  }else if(view==="Alerts"){
    content=<section className="panel"><Table rows={rows} columns={[{name:"Alert",render:r=><><strong>{r.title}</strong><small>{r.body}</small>{r.order_id&&<small>Order {short(r.order_id)}</small>}</>},{name:"Type",render:r=>label(r.type)},{name:"Status",render:r=><Status value={r.alert_status??"open"}/>},{name:"Date",render:r=>date(r.created_at)},{name:"Actions",render:r=><div className="actions">{r.type==="otp_failed"&&button("View picked-up orders",()=>go("Orders","picked_up"))}{button("Acknowledge",()=>void reasonOnly("/admin/media/alerts/"+r._id+"/ack","Record why this alert is acknowledged. This does not resolve the underlying issue."))}</div>}]}/><Notice>Acknowledging an alert records review only; it does not reconcile money or complete delivery.</Notice></section>;
  }else{
    content=<section className="panel"><Table rows={filter==="all"?rows:rows.filter(r=>r.status===filter)} columns={[{name:"User",render:r=>short(r.user_id)},{name:"Request",render:r=>label(r.type)},{name:"Status",render:r=><Status value={r.status}/>},{name:"Due",render:r=>date(r.due_at)},{name:"Actions",render:r=>button("Review details",()=>setModal({kind:"request",row:r}))}]}/><Notice>Check active orders, complaints, refund reconciliation and wallet balance before recording review. Final deletion requires the team-approved retention and settlement policy. Showing up to 100 recent requests.</Notice></section>;
  }
  const hasSearch=!["Dashboard","Settings","Finance"].includes(view);
  const filterOptions=view==="Orders"?["all","placed","accepted","preparing","ready","picked_up","delivered","cancelled"]:view==="Meals"?["all","available","sold out","deleted"]:view==="Complaints"?["all","open","solved","rejected"]:view==="Delivery partners"?["all","pending","active","rejected","blocked"]:view==="Customers"?["all","active","blocked","pending","rejected"]:view==="Data requests"?["all","pending","in_review","rejected","completed"]:null;
  return <div className="shell">
    {side&&<button className="mobile-backdrop" aria-label="Close navigation" onClick={()=>setSide(false)}/>}
    <aside className={"sidebar "+(side?"shown":"")}><div className="brand">Bitezy<span>.</span><small>Admin portal</small></div>
      <nav>{navigation.map(group=><div key={group.title} className="navgroup"><h3>{group.title}</h3>{group.items.map(([name,Icon])=><button key={name} className={view===name?"selected":""} onClick={()=>go(name)}><Icon size={18}/><span>{name}</span></button>)}</div>)}</nav>
      <div className="sidebar-footer"><ShieldCheck size={17}/><span>Administrator</span></div>
    </aside>
    <div className="workspace"><header className="topbar"><button className="icon-btn mobile-menu" onClick={()=>setSide(!side)} aria-label="Menu"><Menu/></button><span className="breadcrumb">Admin <ChevronRight size={14}/> {view}</span><div className="identity"><div className="avatar">{(user.name||"A").slice(0,1).toUpperCase()}</div><div><strong>{user.name}</strong><small>{user.email}</small></div><button className="icon-btn" disabled={busy} onClick={onLogout} title="Sign out"><LogOut size={19}/></button></div></header>
    <main className="main"><div className="heading"><div><h1>{view}</h1><p>{view==="Dashboard"?"Operational overview":view==="Finance"?"Cash, wallet and earnings records":"Manage "+view.toLowerCase()}</p></div><button className="secondary" onClick={()=>void load()} disabled={loading||busy}><RefreshCw size={16}/> Refresh</button></div>
    {error&&<div role="alert" className="error">{error}</div>}{success&&<div role="status" className="success"><CheckCircle2 size={17}/>{success}</div>}
    {hasSearch&&<div className="toolbar"><div className="search"><Search size={17}/><input aria-label="Search" placeholder={"Search "+view.toLowerCase()} value={query} maxLength={100} onChange={e=>{setQuery(e.target.value);if(view==="Customers")setCustomerPage(1);if(view==="Audit logs")setAuditPage(1);if(view==="Complaints"||view==="Reviews")setSupportPage(1);}}/></div>{filterOptions&&<select aria-label="Filter status" value={filter} onChange={e=>{setFilter(e.target.value);if(view==="Customers")setCustomerPage(1);if(view==="Complaints")setSupportPage(1);}}>{filterOptions.map(s=><option key={s} value={s}>{s==="all"?"All statuses":label(s)}</option>)}</select>}
     {view==="Complaints"&&<select aria-label="Reporter role" value={reporterFilter} onChange={e=>{setReporterFilter(e.target.value);setSupportPage(1);}}>{["all","customer","partner"].map(s=><option key={s} value={s}>{s==="all"?"All reporters":label(s)}</option>)}</select>}
     {view==="Reviews"&&<><select aria-label="Review kind" value={reviewKind} onChange={e=>{setReviewKind(e.target.value);setSupportPage(1);}}>{["all","food","partner"].map(s=><option key={s} value={s}>{s==="all"?"All review kinds":label(s)}</option>)}</select><select aria-label="Review visibility" value={reviewVisibility} onChange={e=>{setReviewVisibility(e.target.value);setSupportPage(1);}}>{["all","visible","hidden"].map(s=><option key={s} value={s}>{s==="all"?"All visibility":label(s)}</option>)}</select></>}
    </div>}
    {loading?<div className="empty">Loading…</div>:content}
    </main></div>
    {modal?.kind==="audit"&&modal.row&&<Modal title={modal.row.action} close={close}><div className="detail"><p><b>Actor:</b> {modal.row.actor_role??"Legacy"} · {modal.row.actor_id}</p><p><b>Date:</b> {deadlineDate(modal.row.created_at)}</p><p><b>Target:</b> {modal.row.target?.type} · {modal.row.target?.id}</p><p><b>Reason:</b> {modal.row.reason??"Not recorded"}</p><h3>Before</h3><pre className="audit-json">{modal.row.before==null?"Not recorded":JSON.stringify(modal.row.before,null,2)}</pre><h3>After</h3><pre className="audit-json">{modal.row.after==null?"Not recorded":JSON.stringify(modal.row.after,null,2)}</pre></div></Modal>}
    {modal?.kind==="photo"&&modal.row&&<PhotoForm meal={modal.row} close={close} onSaved={load}/>}
    {modal?.kind==="files"&&modal.row&&<EvidenceViewer title={modal.row.title??"Linked evidence"} files={modal.row.files??[]} close={close}/>}
    {modal?.kind==="meal"&&<MealForm meal={modal.row} categories={cats} cuisines={cuisines} meals={asRows(data.rows)} save={mutate} busy={busy} close={close}/>}
    {modal?.kind==="catalog"&&<CatalogForm record={modal.row} kind={view==="Categories"?"categories":"cuisines"} save={mutate} busy={busy} close={close}/>}
    {modal?.kind==="order"&&modal.row&&<Modal title={"Order "+modal.row.order_no} close={close}><div className="detail"><Status value={modal.row.status}/><p><b>Items:</b> {(modal.row.items??[]).map((x:Data)=>x.qty+" × "+x.name).join(", ")}</p><p><b>Total:</b> {rupees(modal.row.bill?.total_paise)}</p><p><b>Pickup:</b> {modal.row.pickup_address?.line??"—"}</p><p><b>Delivery:</b> {modal.row.address?.line??"—"}</p><p><b>Instructions:</b> {modal.row.instructions||"—"}</p>{modal.row.status==="placed"&&<p><b>Accept by:</b> {deadlineDate(modal.row.accept_by)}</p>}{modal.row.status==="cancelled"&&<><p><b>Cancellation reason:</b> {modal.row.cancel_reason||"—"}</p><p><b>Refund recorded:</b> {rupees(modal.row.refund_paise)}</p></>}<p><b>Preparation estimate:</b> {modal.row.prep_time_min!=null?modal.row.prep_time_min+" minutes":"—"}</p><p><b>Delivery partner:</b> {modal.row.partner_id?(modal.row.assigned_partner?.name??"Assigned partner")+" · "+short(modal.row.partner_id):"Unassigned"}</p>{modal.row.status==="ready"&&modal.row.partner_id&&modal.row.updated_at&&modal.row.status_history?.length>0&&button("Remove partner",()=>void removePartner(modal.row!),"danger")}{modal.row.status==="picked_up"&&<><p><b>Delivery verification:</b> {modal.row.otp_locked||modal.row.otp_attempts>=5?<Status value="blocked"/>:<Status value="active"/>} · {Number(modal.row.otp_attempts??0)}/5 failed attempts</p>{modal.row.partner_id&&modal.row.updated_at&&modal.row.status_history?.length>0&&button("Issue fresh delivery OTP",()=>void reissueDeliveryCode(modal.row!),"danger")}<p className="muted">Verify the reported issue before resetting. The code is sent only through the existing recipient's simulated delivery inbox.</p></>}{(modal.row.proof_photo_id||modal.row.drop_photo_file_id)&&button("View delivery evidence",()=>setModal({kind:"files",row:{_id:modal.row!._id,title:"Delivery evidence",files:[modal.row!.proof_photo_id??modal.row!.drop_photo_file_id]}}))}<h3>Status history</h3>{(modal.row.status_history??[]).map((s:Data,i:number)=><p key={i}>{label(s.status)}{s.event?" · "+label(s.event):""} · {date(s.at)}</p>)}{modal.row.status==="placed"&&<form onSubmit={async e=>{e.preventDefault();if(await mutate("/admin/orders/"+modal.row!._id+"/accept","POST",{prep_time_min:Number(prep)}))close();}}><Field name="Estimated preparation minutes"><input type="number" min="5" max="180" value={prep} onChange={e=>setPrep(e.target.value)} required/></Field><button disabled={busy}>Accept order</button></form>}</div></Modal>}
    {modal?.kind==="wallet"&&modal.row&&<MoneyForm record={modal.row} save={mutate} busy={busy} close={close}/>}
    {modal?.kind==="detail"&&modal.row&&view==="Delivery partners"&&<PartnerReviewPanel key={modal.row._id} record={modal.row} save={mutate} close={close} busy={busy}/>}
    {modal?.kind==="detail"&&modal.row&&view==="Customers"&&<CustomerDetailPanel key={modal.row._id} record={modal.row} close={close} openRequest={row=>setModal({kind:"request",row})}/>}
    {modal?.kind==="request"&&modal.row&&<DeletionRequestPanel key={modal.row._id} record={modal.row} close={close} save={mutate} busy={busy}/>}
    {modal?.kind==="deposit"&&modal.row&&<DepositReviewPanel key={modal.row._id} record={modal.row} save={mutate} close={close} busy={busy} mutationError={error}/>}
    {(modal?.kind==="finance-wallet"||modal?.kind==="finance-order")&&modal.row&&<FinanceReadPanel key={modal.row._id+modal.kind} record={modal.row} kind={modal.kind==="finance-wallet"?"wallet":"order"} close={close}/>}
    {modal?.kind==="complaint"&&modal.row&&<ComplaintReviewPanel key={modal.row._id} record={modal.row} save={mutate} close={close} busy={busy} mutationError={error}/>}
    {modal?.kind==="moderate"&&modal.row&&<ReviewModerationPanel key={modal.row._id} record={modal.row} save={mutate} close={close} busy={busy} mutationError={error}/>}
    {modal&&error&&<div className="toast" role="alert">{error}</div>}
  </div>;
}

export default function Page(){
  const [user,setUser]=useState<User|null>(null),[checking,setChecking]=useState(true),[email,setEmail]=useState(""),[password,setPassword]=useState(""),[loading,setLoading]=useState(false),[error,setError]=useState("");
  const expired=useCallback(()=>{setUser(null);setError("Session expired. Please sign in again.");},[]);
  useEffect(()=>{let active=true;api<{user:User}>("/auth/me").then(r=>{if(active&&r.user.role==="admin")setUser(r.user);}).catch(e=>{if(active&&(!(e instanceof ApiError)||e.status!==401))setError(errText(e));}).finally(()=>{if(active)setChecking(false);});return()=>{active=false;};},[]);
  async function login(e:FormEvent){e.preventDefault();setLoading(true);setError("");try{const result=await api<{user:User}>("/auth/login","POST",{email,password});if(result.user.role!=="admin")throw new Error("This account does not have admin permissions.");setUser(result.user);setPassword("");}catch(e){setError(errText(e));}finally{setLoading(false);}}
  async function logout(){try{await api("/auth/logout","POST");setUser(null);setError("");}catch(e){if(e instanceof ApiError&&e.status===401)setUser(null);else setError(errText(e));}}
  if(checking)return <div className="login">Checking session…</div>;
  if(user)return <>{error&&<div className="toast">{error}</div>}<Portal user={user} onLogout={logout} onExpired={expired}/></>;
  return <main className="login"><section className="login-card"><div className="brand">Bitezy<span>.</span></div><h1>Admin sign in</h1><p className="muted">Manage Bitezy operations.</p><form onSubmit={login}><Field name="Email address"><input type="email" required autoComplete="username" value={email} onChange={e=>setEmail(e.target.value)} placeholder="admin@example.com"/></Field><Field name="Password"><input type="password" required autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} placeholder="Enter your password"/></Field>{error&&<p className="error" role="alert">{error}</p>}<button disabled={loading}>{loading?"Signing in…":"Sign in"}</button></form></section></main>;
}
