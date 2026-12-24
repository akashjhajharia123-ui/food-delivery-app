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
function SettingsForm({record,save,busy}:{record:Doc;save:Mutation;busy:boolean}){
  const fees=record.fees??{}, rates=record.partner_rates??{}, pickup=record.default_pickup_address??{};
  const [form,setForm]=useState({line:pickup.line??"",landmark:pickup.landmark??"",lat:String(pickup.location?.coordinates?.[1]??""),lng:String(pickup.location?.coordinates?.[0]??""),platform:String((fees.platform_paise??0)/100),packaging:String((fees.packaging_paise??0)/100),delivery:String((fees.delivery_per_km_paise??0)/100),minimum:String((fees.min_delivery_paise??0)/100),base:String((rates.base_paise??0)/100),perKm:String((rates.per_km_paise??0)/100),cash:String((record.partner_cash_limit_paise??0)/100),timeout:String(record.order_timeout_min??5),radius:String(record.otp_radius_m??200),complaint:String(record.complaint_window_hrs??2),gst:String(record.gst_pct??5)});
  const [error,setError]=useState("");
  async function submit(e:FormEvent){e.preventDefault();setError("");try{
    const lat=Number(form.lat),lng=Number(form.lng);if(!form.lat.trim()||!form.lng.trim()||!Number.isFinite(lat)||!Number.isFinite(lng)||Math.abs(lat)>90||Math.abs(lng)>180)throw new Error("Enter valid pickup coordinates.");
    await save("/admin/settings","PATCH",{default_pickup_address:{...pickup,line:form.line.trim(),landmark:form.landmark,location:{type:"Point",coordinates:[lng,lat]}},fees:{...fees,platform_paise:money(form.platform),packaging_paise:money(form.packaging),delivery_per_km_paise:money(form.delivery),min_delivery_paise:money(form.minimum)},partner_rates:{...rates,base_paise:money(form.base),per_km_paise:money(form.perKm)},partner_cash_limit_paise:money(form.cash),order_timeout_min:Number(form.timeout),otp_radius_m:Number(form.radius),complaint_window_hrs:Number(form.complaint),gst_pct:Number(form.gst)});
  }catch(e){setError(errText(e));}}
  const fields:Array<[keyof typeof form,string,string]>= [["line","Pickup address","text"],["landmark","Landmark (optional)","text"],["lat","Latitude","number"],["lng","Longitude","number"],["platform","Platform fee (₹)","number"],["packaging","Packaging fee (₹)","number"],["delivery","Delivery per km (₹)","number"],["minimum","Minimum delivery fee (₹)","number"],["base","Partner base rate (₹)","number"],["perKm","Partner pay per km (₹)","number"],["cash","Partner cash limit (₹)","number"],["timeout","Acceptance timeout (minutes)","number"],["radius","Delivery verification radius (m)","number"],["complaint","Complaint window (hours)","number"],["gst","GST (%)","number"]];
  return <form className="panel form-grid" onSubmit={submit}>{fields.map(([k,n,t])=><Field key={k} name={n}><input type={t} step={["timeout","radius","complaint"].includes(k)?"1":"any"} min={t==="number"&&!["lat","lng"].includes(k)?0:undefined} required={k!=="landmark"} value={form[k]} onChange={e=>setForm(f=>({...f,[k]:e.target.value}))}/></Field>)}<Notice>Future settings only; existing checkout, partner rates and timeout enforcement are separately coordinated workflows.</Notice>{error&&<p className="error wide">{error}</p>}<div className="wide form-actions"><button disabled={busy}>Save settings</button></div></form>;
}

function MoneyForm({kind,record,save,close,busy}:{kind:"wallet"|"refund";record:Doc;save:Mutation;close:()=>void;busy:boolean}){
 const [amount,setAmount]=useState("");const [direction,setDirection]=useState("credit");const [reason,setReason]=useState("");const [error,setError]=useState("");const [retryKey]=useState(()=>crypto.randomUUID());
 async function submit(e:FormEvent){e.preventDefault();setError("");try{
  const n=money(amount);if(n<1)throw new Error("Amount must be positive.");
  if(!reason.trim())throw new Error("Enter an explanation.");
  if(!window.confirm("Confirm this fictional demo wallet operation?"))return;
  const ok=kind==="wallet"?await save("/admin/ops/wallet-adjust","POST",{user_id:record._id,amount_paise:direction==="debit"?-n:n,reason,idempotency_key:retryKey}):await save("/admin/ops/refunds/"+record._id,"POST",{amount_paise:n,reason});
  if(ok)close();
 }catch(e){setError(errText(e));}}
 return <Modal title={kind==="wallet"?"Adjust demo wallet":"Refund to demo wallet"} close={close}><form className="form-grid" onSubmit={submit}>
 <div className="wide muted">{kind==="wallet"?record.name+" · Current balance "+rupees(record.wallet_balance_paise):"Complaint "+record.ticket_no+" · The backend checks payment evidence and cumulative refund limits. Tips are excluded."}</div>
 {kind==="wallet"&&<Field name="Adjustment type"><select value={direction} onChange={e=>setDirection(e.target.value)}><option value="credit">Credit</option><option value="debit">Debit</option></select></Field>}
 <Field name="Amount (₹)"><input inputMode="decimal" required value={amount} onChange={e=>setAmount(e.target.value)} placeholder="100.00"/></Field>
 <div className="wide"><Field name="Required reason"><textarea rows={3} required maxLength={500} value={reason} onChange={e=>setReason(e.target.value)}/></Field></div>
 {error&&<p role="alert" className="error wide">{error}</p>}<Notice>Simulated money only. If a request fails, retry the same form without changing the amount or reason. Do not create another adjustment.</Notice>
 <div className="form-actions wide"><button className="secondary" type="button" onClick={close}>Cancel</button><button disabled={busy}>{busy?"Processing…":"Confirm"}</button></div>
 </form></Modal>;
}

function FilePreview({fileId}:{fileId:string}){
 const [url,setUrl]=useState("");const [mime,setMime]=useState("");const [error,setError]=useState("");
 useEffect(()=>{const controller=new AbortController();let objectUrl="";setUrl("");setMime("");setError("");
  (async()=>{try{const res=await fetch(BASE+"/admin/media/files/"+encodeURIComponent(fileId),{credentials:"include",cache:"no-store",signal:controller.signal});if(!res.ok){const j=await res.json().catch(()=>null);throw new Error(j?.message||"Unable to read file.");}
   const blob=await res.blob();if(controller.signal.aborted)return;objectUrl=URL.createObjectURL(blob);setUrl(objectUrl);setMime(blob.type);
  }catch(e){if(!controller.signal.aborted)setError(errText(e));}})();
  return()=>{controller.abort();if(objectUrl)URL.revokeObjectURL(objectUrl);};
 },[fileId]);
 if(error)return <p role="alert" className="error">{error}</p>;
 if(!url)return <p className="muted">Loading protected file…</p>;
 if(mime==="application/pdf")return <a className="file-link" href={url} download="bitezy-document.pdf">Download linked PDF</a>;
 return <img className="protected-preview" src={url} alt="Linked evidence or menu photo"/>;
}
function EvidenceViewer({files,title,close}:{files:string[];title:string;close:()=>void}){
 const [selected,setSelected]=useState(files[0]??"");
 return <Modal title={title} close={close}><Notice>Private admin access. Do not share customer or partner evidence.</Notice>{files.length?<><Field name="Select linked document"><select value={selected} onChange={e=>setSelected(e.target.value)}>{files.map((f,i)=><option key={f} value={f}>File {i+1} · {short(f)}</option>)}</select></Field><FilePreview fileId={selected}/></>:<Empty message="No evidence linked."/>}</Modal>;
}
function PhotoForm({meal,close,onSaved}:{meal:Doc;close:()=>void;onSaved:()=>Promise<void>}){
 const [file,setFile]=useState<File|null>(null);const [busy,setBusy]=useState(false);const [error,setError]=useState("");
 async function upload(e:FormEvent){e.preventDefault();if(!file)return;setError("");if(file.size>5*1024*1024){setError("Maximum file size is 5 MB.");return;}setBusy(true);
 try{const data=new FormData();data.append("file",file);const res=await fetch(BASE+"/admin/media/meals/"+meal._id+"/photo",{method:"POST",credentials:"include",body:data});const j=await res.json();if(!res.ok||!j.success)throw new Error(j?.message||"Upload failed.");await onSaved();close();}catch(e){setError(errText(e));}finally{setBusy(false);}}
 return <Modal title={"Meal photo: "+meal.name} close={close}>{meal.photo_file_id?<FilePreview fileId={meal.photo_file_id}/>:<Empty message="No photo linked yet."/>}<form onSubmit={upload} className="form-grid"><div className="wide"><Field name="PNG or JPEG image (max 5 MB)"><input type="file" accept="image/png,image/jpeg" required onChange={e=>setFile(e.target.files?.[0]??null)}/></Field></div>{error&&<p className="error wide" role="alert">{error}</p>}<div className="form-actions wide"><button disabled={busy||!file}>{busy?"Uploading…":"Upload photo"}</button></div></form></Modal>;
}

function Portal({user,onLogout,onExpired}:{user:User;onLogout:()=>Promise<void>;onExpired:()=>void}){
  const [view,setView]=useState<View>("Dashboard");const [data,setData]=useState<Data>({});const [loading,setLoading]=useState(true);const [busy,setBusy]=useState(false);const [error,setError]=useState("");const [success,setSuccess]=useState("");const [query,setQuery]=useState("");const [filter,setFilter]=useState("all");const [side,setSide]=useState(false);const [financeTab,setFinanceTab]=useState("deposits");
  const [modal,setModal]=useState<{kind:"meal"|"catalog"|"order"|"detail"|"wallet"|"refund"|"photo"|"files";row?:Doc}|null>(null);
  const [prep,setPrep]=useState("30"); const requestId=useRef(0);const pending=useRef(false);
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
      else if(view==="Reviews"){result={rows:await api("/admin/media/reviews")};}
      else if(view==="Delivery partners"||view==="Customers"){result={rows:await api("/admin/users?role="+(view==="Customers"?"customer":"partner"))};}
      else if(view==="Finance")result=await api("/admin/portal/finance");
      else if(view==="Settings")result={record:await api("/admin/settings")};
      else if(view==="Complaints")result={rows:await api("/admin/complaints"+(filter!=="all"?"?status="+encodeURIComponent(filter):""))};
      else {const route={"Alerts":"/admin/alerts","Audit logs":"/admin/audit-logs","Data requests":"/admin/portal/requests"}[view as "Alerts"|"Audit logs"|"Data requests"];result={rows:await api(route)};}
      if(id===requestId.current){setData(result);setError("");}
    }catch(e){if(id===requestId.current){if(e instanceof ApiError&&e.status===401)onExpired();else setError(errText(e));}}
    finally{if(id===requestId.current){activeRequest.current=null;setLoading(false);}}
  },[view,filter,reportPeriod,onExpired]);
  useEffect(()=>{setData({});void load();return ()=>{requestId.current++;activeRequest.current=null;};},[load]);
  // Poll only the visible dashboard. Quiet refreshes preserve the current screen.
  useEffect(()=>{
    if(view!=="Dashboard")return;
    const refresh=()=>{if(document.visibilityState==="visible")void load(true);};
    const timer=window.setInterval(refresh,30000);
    document.addEventListener("visibilitychange",refresh);
    return ()=>{window.clearInterval(timer);document.removeEventListener("visibilitychange",refresh);};
  },[view,load]);
  function go(v:View,status="all"){setView(v);setQuery("");setFilter(status);setSuccess("");setError("");setSide(false);setModal(null);}
  const mutate:Mutation=async(path,method,body)=>{
    if(pending.current)return false;pending.current=true;setBusy(true);setError("");setSuccess("");
    try{await api(path,method,body);setSuccess("Saved successfully.");await load();return true;}
    catch(e){if(e instanceof ApiError&&e.status===401)onExpired();else setError(errText(e));return false;}
    finally{pending.current=false;setBusy(false);}
  };
  const reasonAction=async(path:string,question:string,body:Data={})=>{const reason=window.prompt(question);if(!reason?.trim())return;await mutate(path,"POST",{...body,reason:reason.trim(),note:reason.trim()});};
  const reasonOnly=async(path:string,question:string)=>{const reason=window.prompt(question);if(reason?.trim())await mutate(path,"POST",{reason:reason.trim()});};
  const confirmAction=async(path:string,body:Data,question:string)=>{if(window.confirm(question))await mutate(path,"POST",body);};
  const rows=asRows(data.rows).filter(r=>!query.trim()||Object.values(r).filter(v=>typeof v==="string").some(v=>String(v).toLowerCase().includes(query.toLowerCase().trim())));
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
    content=<section className="panel"><Table rows={rows} columns={[{name:"Order",render:r=><><strong>{r.order_no}</strong><small>{date(r.created_at)}</small></>},{name:"Items",render:r=>(r.items??[]).map((x:Data)=>x.qty+" × "+x.name).join(", ")},{name:"Status",render:r=><Status value={r.status}/>},{name:"Total",render:r=>rupees(r.bill?.total_paise)},{name:"Payment",render:r=>label(r.payment?.method)},{name:"Actions",render:r=><div className="actions">{button("Details",()=>setModal({kind:"order",row:r}))}{r.status==="placed"&&button("Accept",()=>{setPrep("30");setModal({kind:"order",row:r});})}{r.status==="accepted"&&button("Preparing",()=>void confirmAction("/admin/orders/"+r._id+"/preparing",{},"Start preparing this order?"))}{r.status==="preparing"&&button("Ready",()=>void confirmAction("/admin/orders/"+r._id+"/ready",{},"Mark this order ready?"))}{["placed","accepted","preparing","ready"].includes(r.status)&&button("Cancel",()=>void reasonOnly("/admin/ops/orders/"+r._id+"/cancel","Reason for cancelling this order? Verified prepaid funds will be refunded to the demo wallet."),"danger")}</div>}]}/><Notice>Manual cancellation before pickup is transactional and restores verified prepaid funds once. Automatic timeouts and reassignment still require shared integration.</Notice></section>;
  }else if(view==="Delivery partners"||view==="Customers"){
    content=<section className="panel"><Table rows={rows} columns={[{name:"Name",render:r=><><strong>{r.name??"Unnamed"}</strong><small>{r.email??r.phone??"—"}</small></>},{name:"Status",render:r=><Status value={r.status}/>},...(view==="Delivery partners"?[{name:"Online",render:(r:Doc)=>r.partner?.online?"Yes":"No"},{name:"Vehicle",render:(r:Doc)=>r.partner?.vehicle?.number??"—"},{name:"Cash held",render:(r:Doc)=>rupees(r.partner?.cash_in_hand_paise)}]:[{name:"Wallet balance",render:(r:Doc)=>rupees(r.wallet_balance_paise)}]),{name:"Actions",render:r=><div className="actions">{button("Details",()=>setModal({kind:"detail",row:r}))}{view==="Delivery partners"&&r.status==="pending"&&button("Approve",()=>void confirmAction("/admin/ops/accounts/"+r._id+"/approve",{reason:"Partner documents reviewed"},"Confirm you have independently reviewed this partner’s documents and vehicle details?"))}{view==="Delivery partners"&&r.status==="pending"&&button("Reject",()=>void reasonOnly("/admin/ops/accounts/"+r._id+"/reject","Reason for rejecting this application?"),"danger")}{view==="Customers"&&button("Wallet",()=>setModal({kind:"wallet",row:r}))}{r.status==="active"&&button("Block",()=>void reasonOnly("/admin/ops/accounts/"+r._id+"/block","Reason for blocking? Open orders, complaints and unsettled partner cash must be resolved first."),"danger")}{r.status==="blocked"&&button("Unblock",()=>void reasonOnly("/admin/ops/accounts/"+r._id+"/unblock","Reason for unblocking?"))}</div>}]}/><Notice>Accounts with outstanding work cannot be blocked. Approval requires vehicle details and linked documents; review linked documents in account details before approving. Account deletion and partner reapplication remain separate workflows.</Notice></section>;
  }else if(view==="Complaints"){
    content=<section className="panel"><Table rows={rows} columns={[{name:"Ticket",render:r=>r.ticket_no},{name:"Issue",render:r=><><strong>{label(r.type)}</strong><small>{r.description}</small></>},{name:"Order",render:r=>short(r.order_id)},{name:"Status",render:r=><Status value={r.status}/>},{name:"Evidence",render:r=>r.photo_file_ids?.length?button("View",()=>setModal({kind:"files",row:{_id:r._id,title:"Complaint evidence",files:r.photo_file_ids}})):"—"},{name:"Decision",render:r=>r.status==="open"?<div className="actions">{button("Refund",()=>setModal({kind:"refund",row:r}))}{button("Reject",()=>void reasonAction("/admin/complaints/"+r._id+"/decide","Reason for rejecting this complaint?",{action:"reject",refund_paise:0}),"danger")}{button("Replacement",()=>void reasonAction("/admin/complaints/"+r._id+"/decide","Record the agreed replacement arrangement:",{action:"replacement",refund_paise:0}))}</div>:label(r.decision?.action)}]}/><Notice>Refunds require a delivered order, verified payment and remaining refundable balance. Approved credits go only to the fictional demo wallet; tips are excluded.</Notice></section>;
  }else if(view==="Finance"){
    const selected=asRows(data[financeTab]);
    content=<><div className="tabs">{[["deposits","Cash deposits"],["wallets","Wallet history"],["earnings","Partner earnings"]].map(([key,name])=><button key={key} className={financeTab===key?"":"secondary"} onClick={()=>setFinanceTab(key)}>{name}</button>)}</div><section className="panel">
    {financeTab==="deposits"?<Table rows={selected} columns={[{name:"Reference",render:r=>r.deposit_ref||"—"},{name:"Partner",render:r=>short(r.partner_id)},{name:"Amount",render:r=>rupees(r.amount_paise)},{name:"Status",render:r=><Status value={r.status}/>},{name:"Actions",render:r=>r.status==="pending"?<div className="actions">{button("Confirm",()=>void confirmAction("/admin/cash/"+r._id+"/confirm",{},"Confirm this verified deposit?"))}{button("Mismatch",()=>void reasonAction("/admin/cash/"+r._id+"/mismatch","Enter the discrepancy reason:"),"danger")}</div>:r.mismatch_reason??"—"}]}/>:financeTab==="wallets"?<Table rows={selected} columns={[{name:"User",render:r=>short(r.user_id)},{name:"Type",render:r=>label(r.type)},{name:"Amount",render:r=>rupees(r.amount_paise)},{name:"Reason",render:r=>label(r.reason)},{name:"Balance",render:r=>rupees(r.balance_after_paise)},{name:"Date",render:r=>date(r.created_at)}]}/>:<Table rows={selected} columns={[{name:"Partner",render:r=>short(r.partner_id)},{name:"Order",render:r=>short(r.order_id)},{name:"Base",render:r=>rupees(r.base_paise)},{name:"Distance",render:r=>rupees(r.distance_paise)},{name:"Total",render:r=>rupees(r.total_paise)}]}/>}<Notice>Current demo deducts cash on submission. Proposed team rule: deduct only on admin confirmation; this remains unchanged until Kanishk approves migration and partner API changes. Adjust demo wallets from Customers and refund from Complaints.</Notice></section></>;
  }else if(view==="Reviews"){
    const reviews=rows.flatMap(r=>["food","partner"].filter(k=>r[k+"_review"]).map(k=>({...r[k+"_review"],_id:r._id+"-"+k,order_id:r._id,order_no:r.order_no,kind:k})));
    content=<section className="panel"><Table rows={reviews} columns={[{name:"Order",render:r=>r.order_no},{name:"Kind",render:r=>r.kind},{name:"Rating",render:r=><span className="rating"><Star size={15}/>{r.stars}/5</span>},{name:"Review",render:r=>r.text||"—"},{name:"Status",render:r=><Status value={r.hidden?"hidden":"available"}/>},{name:"Action",render:r=>r.hidden?button("Restore",()=>void reasonOnly("/admin/media/reviews/"+r.order_id+"/"+r.kind+"/restore","Reason for restoring this review?")):button("Hide",()=>void reasonOnly("/admin/media/reviews/"+r.order_id+"/"+r.kind+"/hide","Reason for hiding this review?"),"danger")}]}/><p className="muted">Reviews are embedded in orders; this view includes up to 500 recently reviewed orders.</p></section>;
  }else if(view==="Settings"){
    content=data.record?<SettingsForm key={JSON.stringify(data.record)} record={data.record} save={mutate} busy={busy}/>:<Empty/>;
  }else if(view==="Audit logs"){
    content=<section className="panel"><Table rows={rows} columns={[{name:"Action",render:r=>r.action},{name:"Actor",render:r=>short(r.actor_id)},{name:"Target",render:r=>r.target?.type+" · "+short(r.target?.id)},{name:"Reason",render:r=>r.reason??"—"},{name:"Date",render:r=>date(r.created_at)}]}/></section>;
  }else if(view==="Alerts"){
    content=<section className="panel"><Table rows={rows} columns={[{name:"Alert",render:r=><><strong>{r.title}</strong><small>{r.body}</small></>},{name:"Type",render:r=>label(r.type)},{name:"Status",render:r=><Status value={r.alert_status??"open"}/>},{name:"Date",render:r=>date(r.created_at)},{name:"Actions",render:r=>button("Acknowledge",()=>void reasonOnly("/admin/media/alerts/"+r._id+"/ack","Record why this alert is acknowledged. This does not resolve the underlying issue."))}]}/><Notice>Acknowledging an alert records review only; it does not reconcile money or complete delivery.</Notice></section>;
  }else{
    content=<section className="panel"><Table rows={rows} columns={[{name:"User",render:r=>short(r.user_id)},{name:"Request",render:r=>label(r.type)},{name:"Status",render:r=><Status value={r.status}/>},{name:"Due",render:r=>date(r.due_at)},{name:"Actions",render:r=><div className="actions">{r.status==="pending"&&button("Start review",()=>void reasonOnly("/admin/media/requests/"+r._id+"/review","Reason for reviewing this request?"))}{["pending","in_review"].includes(r.status)&&button("Reject",()=>void reasonOnly("/admin/media/requests/"+r._id+"/reject","Reason for rejecting this request?"),"danger")}</div>}]}/><Notice>Review and rejection are available. Actual account deletion requires the team-approved retention and financial settlement policy.</Notice></section>;
  }
  const hasSearch=!["Dashboard","Settings","Finance"].includes(view);
  const filterOptions=view==="Orders"?["all","placed","accepted","preparing","ready","picked_up","delivered","cancelled"]:view==="Meals"?["all","available","sold out","deleted"]:view==="Complaints"?["all","open","solved","rejected"]:null;
  return <div className="shell">
    {side&&<button className="mobile-backdrop" aria-label="Close navigation" onClick={()=>setSide(false)}/>}
    <aside className={"sidebar "+(side?"shown":"")}><div className="brand">Bitezy<span>.</span><small>Admin portal</small></div>
      <nav>{navigation.map(group=><div key={group.title} className="navgroup"><h3>{group.title}</h3>{group.items.map(([name,Icon])=><button key={name} className={view===name?"selected":""} onClick={()=>go(name)}><Icon size={18}/><span>{name}</span></button>)}</div>)}</nav>
      <div className="sidebar-footer"><ShieldCheck size={17}/><span>Administrator</span></div>
    </aside>
    <div className="workspace"><header className="topbar"><button className="icon-btn mobile-menu" onClick={()=>setSide(!side)} aria-label="Menu"><Menu/></button><span className="breadcrumb">Admin <ChevronRight size={14}/> {view}</span><div className="identity"><div className="avatar">{(user.name||"A").slice(0,1).toUpperCase()}</div><div><strong>{user.name}</strong><small>{user.email}</small></div><button className="icon-btn" disabled={busy} onClick={onLogout} title="Sign out"><LogOut size={19}/></button></div></header>
    <main className="main"><div className="heading"><div><h1>{view}</h1><p>{view==="Dashboard"?"Operational overview":view==="Finance"?"Cash, wallet and earnings records":"Manage "+view.toLowerCase()}</p></div><button className="secondary" onClick={()=>void load()} disabled={loading||busy}><RefreshCw size={16}/> Refresh</button></div>
    {error&&<div role="alert" className="error">{error}</div>}{success&&<div role="status" className="success"><CheckCircle2 size={17}/>{success}</div>}
    {hasSearch&&<div className="toolbar"><div className="search"><Search size={17}/><input aria-label="Search" placeholder={"Search "+view.toLowerCase()} value={query} onChange={e=>setQuery(e.target.value)}/></div>{filterOptions&&<select aria-label="Filter status" value={filter} onChange={e=>setFilter(e.target.value)}>{filterOptions.map(s=><option key={s} value={s}>{s==="all"?"All statuses":label(s)}</option>)}</select>}</div>}
    {loading?<div className="empty">Loading…</div>:content}
    </main></div>
    {modal?.kind==="photo"&&modal.row&&<PhotoForm meal={modal.row} close={close} onSaved={load}/>}
    {modal?.kind==="files"&&modal.row&&<EvidenceViewer title={modal.row.title??"Linked evidence"} files={modal.row.files??[]} close={close}/>}
    {modal?.kind==="meal"&&<MealForm meal={modal.row} categories={cats} cuisines={cuisines} meals={asRows(data.rows)} save={mutate} busy={busy} close={close}/>}
    {modal?.kind==="catalog"&&<CatalogForm record={modal.row} kind={view==="Categories"?"categories":"cuisines"} save={mutate} busy={busy} close={close}/>}
    {modal?.kind==="order"&&modal.row&&<Modal title={"Order "+modal.row.order_no} close={close}><div className="detail"><Status value={modal.row.status}/><p><b>Items:</b> {(modal.row.items??[]).map((x:Data)=>x.qty+" × "+x.name).join(", ")}</p><p><b>Total:</b> {rupees(modal.row.bill?.total_paise)}</p><p><b>Pickup:</b> {modal.row.pickup_address?.line??"—"}</p><p><b>Delivery:</b> {modal.row.address?.line??"—"}</p><p><b>Instructions:</b> {modal.row.instructions||"—"}</p>{(modal.row.proof_photo_id||modal.row.drop_photo_file_id)&&button("View delivery evidence",()=>setModal({kind:"files",row:{_id:modal.row!._id,title:"Delivery evidence",files:[modal.row!.proof_photo_id??modal.row!.drop_photo_file_id]}}))}<h3>Status history</h3>{(modal.row.status_history??[]).map((s:Data,i:number)=><p key={i}>{label(s.status)} · {date(s.at)}</p>)}{modal.row.status==="placed"&&<form onSubmit={async e=>{e.preventDefault();if(await mutate("/admin/orders/"+modal.row!._id+"/accept","POST",{prep_time_min:Number(prep)}))close();}}><Field name="Estimated preparation minutes"><input type="number" min="5" max="180" value={prep} onChange={e=>setPrep(e.target.value)} required/></Field><button disabled={busy}>Accept order</button></form>}</div></Modal>}
    {(modal?.kind==="wallet"||modal?.kind==="refund")&&modal.row&&<MoneyForm kind={modal.kind} record={modal.row} save={mutate} busy={busy} close={close}/>}
    {modal?.kind==="detail"&&modal.row&&<Modal title={modal.row.name??"Account details"} close={close}><div className="detail"><Status value={modal.row.status}/><p><b>Account:</b> {id(modal.row._id)}</p><p><b>Email:</b> {modal.row.email??"—"}</p><p><b>Phone:</b> {modal.row.phone??"—"}</p><p><b>Role:</b> {modal.row.role}</p><p><b>Vehicle:</b> {modal.row.partner?.vehicle?.number??"—"}</p><p><b>Documents linked:</b> {modal.row.partner?.documents_file_ids?.length??0}</p>{modal.row.partner?.documents_file_ids?.length>0&&button("Review linked documents",()=>setModal({kind:"files",row:{_id:modal.row!._id,title:"Partner verification documents",files:modal.row!.partner.documents_file_ids}}))}<p><b>Joined:</b> {date(modal.row.created_at)}</p></div></Modal>}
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
