"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Bike, CheckCircle2, Clock3, FileCheck2, ChevronLeft } from "lucide-react";

type RecordView = {name:string; email:string; phone:string|null; vehicle_available:boolean|null;
  date_of_birth:string|null; status:"pending"|"rejected"; reason:string|null; documents:number};
type Step = "start"|"resume"|"profile"|"documents"|"review"|"status";

async function request(step:string,method:string,body?:FormData | object) {
  const files = body instanceof FormData;
  const response = await fetch("/api/application/"+step,{
    method,cache:"no-store",body:files ? body : JSON.stringify(body),
    headers:files || !body ? {} : {"Content-Type":"application/json"}
  });
  const json = await response.json();
  if (!response.ok) throw Object.assign(new Error(json.message || "Try again."),{status:response.status});
  return json.data as RecordView;
}

function next(data:RecordView):Step {
  if (data.status==="rejected" || data.documents) return "status";
  return data.phone && data.date_of_birth && data.vehicle_available!==null ? "documents" : "profile";
}

const titles = {start:"Become a partner",resume:"Resume application",profile:"Your details",
  documents:"Verification documents",review:"Check your application",status:"Application status"};

export default function Apply() {
  const [step,setStep]=useState<Step>("start");
  const [data,setData]=useState<RecordView|null>(null);
  const [busy,setBusy]=useState(true);
  const [message,setMessage]=useState("");
  const [files,setFiles]=useState<FormData|null>(null);
  const index=step==="status"?4:step==="documents"||step==="review"?3:step==="profile"?2:1;

  function accept(record:RecordView) {
    setData(record);setStep(next(record));setFiles(null);
  }

  useEffect(()=>{
    document.documentElement.dataset.theme=localStorage.getItem("partner-theme") || "system";
    request("me","GET").then(accept).catch(e=>{
      if (e.status!==401) setMessage(e.message);
    }).finally(()=>setBusy(false));
  },[]);

  async function exit() {
    setBusy(true);
    try {
      await request("exit","POST");
      window.location.assign("/");
    } catch {setMessage("Could not sign out. Check your connection.");setBusy(false);}
  }

  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || step==="status") return;
    const form=new FormData(event.currentTarget);
    setMessage("");
    if (step==="documents") {
      const licence=form.get("licence");
      if (licence instanceof File && !licence.name) form.delete("licence");
      for (const part of form.values()) {
        if (!(part instanceof File) || part.size===0 || part.size>5*1024*1024) {
          setMessage("Choose nonempty files up to 5 MB each.");return;
        }
      }
      setFiles(form);setStep("review");return;
    }
    setBusy(true);
    try {
      if (step==="review" && files) {
        accept(await request("documents","POST",files));
      } else if (step==="profile") {
        accept(await request("profile","PATCH",{
          phone:String(form.get("phone")).replace(/\s/g,""),date_of_birth:form.get("dob"),
          vehicle_available:form.get("vehicle")==="yes"
        }));
      } else if (step==="start" || step==="resume") {
        accept(await request(step,"POST",Object.fromEntries(form)));
      }
    } catch(e) {
      if (e instanceof Error) {
        setMessage(e.message);
        if ("status" in e && e.status===401 && data) {
          setFiles(null);setData(null);setStep("resume");
        }
      } else setMessage("Please check your connection.");
    } finally {setBusy(false);}
  }

  return <main className="onboarding">
    <header><div className="logo"><Bike/> Bitezy <small>Partner</small></div>
      {data ? <button disabled={busy} onClick={exit}>Sign out</button> :
        <a href="/"><ChevronLeft size={16}/> Sign in</a>}
    </header>
    <form key={step} onSubmit={submit}>
      <div className="row"><span className="badge">Partner application</span>
        <small>Step {index} of 4</small></div>
      <div className="progress" aria-hidden>{[1,2,3,4].map(i=><i key={i} className={i<=index?"filled":""}/>)}</div>
      <h1>{titles[step]}</h1>
      <p className="note">Learning demo · Use fictional details and sample documents only.</p>
      {message && <p role="alert">{message}</p>}
      <fieldset disabled={busy}>
        {(step==="start" || step==="resume") && <>
          {step==="start" && <label>Full name<input name="name" required maxLength={60} autoComplete="name"/></label>}
          <label>Email<input type="email" name="email" required autoComplete="email"/></label>
          <label>Password<input type="password" name="password" required minLength={10}
            placeholder="At least 10 characters" autoComplete={step==="start"?"new-password":"current-password"}/></label>
          <button className="primary">{step==="start"?"Create partner account":"Resume application"}</button>
          <button type="button" onClick={()=>{setMessage("");setStep(step==="start"?"resume":"start");}}>
            {step==="start"?"Already applied? Resume":"Start a new application"}</button>
        </>}
        {step==="profile" && data && <>
          <p>Signed in as {data.email}</p>
          <label>Mobile number<input type="tel" name="phone" required defaultValue={data.phone||""}
            placeholder="10 digits or +91 followed by 10 digits"/></label>
          <label>Date of birth<input type="date" name="dob" required defaultValue={data.date_of_birth||""}/></label>
          <label>Do you have a delivery vehicle?
            <select name="vehicle" required defaultValue={data.vehicle_available===null?"":data.vehicle_available?"yes":"no"}>
              <option value="">Select one</option><option value="yes">Yes</option><option value="no">No</option>
            </select>
          </label>
          <button className="primary">Save and continue</button>
        </>}
        {step==="documents" && <>
          <p className="saved"><CheckCircle2 size={18}/> Personal details saved</p>
          <p>Use sample PDFs, JPEGs or PNGs up to 5 MB each. Files are uploaded only after review.</p>
          <label>Government ID<input name="identity" type="file" required accept="image/jpeg,image/png,application/pdf"/></label>
          <label>Driving licence (if applicable)<input name="licence" type="file" accept="image/jpeg,image/png,application/pdf"/></label>
          <button className="primary">Review application</button>
          <button type="button" onClick={()=>setStep("profile")}>Edit personal details</button>
        </>}
        {step==="review" && files && data && <>
          <dl>
            <dt>Applicant</dt><dd>{data.name} · {data.email}</dd>
            <dt>Mobile number</dt><dd>{data.phone}</dd>
            <dt>Date of birth</dt><dd>{data.date_of_birth}</dd>
            <dt>Vehicle available</dt><dd>{data.vehicle_available?"Yes":"No"}</dd>
            <dt>Sample files</dt>{Array.from(files.entries()).map(([key,value])=>
              <dd key={key}>{key==="identity"?"ID":"Licence"} · {(value as File).name}</dd>)}
          </dl>
          <button className="primary"><FileCheck2/> Submit for review</button>
          <button type="button" onClick={()=>{setFiles(null);setStep("documents");}}>Choose files again</button>
        </>}
        {step==="status" && data && <>
          <p className="saved"><Clock3/>{data.status==="rejected"?"Application rejected":"Pending admin review"}</p>
          <p>{data.email} · {data.documents} document(s) on file</p>
          {data.reason && <p>Admin feedback — {data.reason}</p>}
          <p className="note">You can accept deliveries only after approval. Sign out and use the main sign-in page once approved.</p>
          <button type="button" onClick={()=>location.reload()}>Refresh status</button>
        </>}
      </fieldset>
      {busy && <p role="status">Please wait…</p>}
      {data && step!=="status" && <small>Resume with your email and password. Unsaved inputs and file selections are cleared on exit.</small>}
    </form>
  </main>;
}
