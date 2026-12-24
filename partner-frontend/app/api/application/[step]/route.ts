import { NextRequest, NextResponse } from "next/server";

const base = (process.env.BITEZY_API_URL || "http://127.0.0.1:8001/api/v1").replace(/\/$/, "");
const cookie = "bitezy_application";
const scope = "/api/application";
const actions = new Set(["POST start", "POST resume", "GET me", "PATCH profile", "POST documents", "POST exit"]);

async function forward(req: NextRequest, context: { params: Promise<{step:string}> }) {
  const {step} = await context.params;
  const reply = (body: unknown, status: number) => NextResponse.json(body, {
    status, headers: {"Cache-Control":"private, no-store"}
  });
  if (!actions.has(req.method+" "+step)) return reply({message:"Unknown action."},404);
  if (req.method !== "GET" && req.headers.get("origin") !== req.nextUrl.protocol+"//"+req.headers.get("host"))
    return reply({message:"Use the application page."},403);
  if (step === "exit") {
    const result = reply({success:true},200);
    result.cookies.set(cookie,"",{path:scope,maxAge:0});
    return result;
  }
  const open = step === "start" || step === "resume";
  const current = req.cookies.get(cookie)?.value;
  if (!open && !current) return reply({message:"Sign in to resume your application."},401);
  const headers = new Headers();
  if (!open) headers.set("Cookie","application_token="+current);
  if (req.method !== "GET") {
    const type = req.headers.get("content-type") || "";
    if (!type.startsWith(step === "documents" ? "multipart/form-data;" : "application/json"))
      return reply({message:"Unsupported form format."},415);
    headers.set("Content-Type",type);
    const size = Number(req.headers.get("content-length") || 0);
    if (size > (step === "documents" ? 11*1024*1024 : 8192))
      return reply({message:"Request too large. Each file must be at most 5 MB."},413);
  }
  try {
    const response = await fetch(base+"/partner/application/"+step, {
      method:req.method, headers, cache:"no-store", redirect:"error",
      body:req.method==="GET" ? undefined : await req.arrayBuffer(), signal:AbortSignal.timeout(30000)
    });
    const result = reply(await response.json(),response.status);
    if (open && response.ok) {
      const token = response.headers.get("set-cookie")?.match(/application_token=([^;]+)/)?.[1];
      if (!token) return reply({message:"Account saved. Resume to continue."},502);
      result.cookies.set(cookie,token,{httpOnly:true,path:scope,sameSite:"strict",
        secure:req.nextUrl.protocol==="https:",maxAge:1800});
    }
    return result;
  } catch {
    return reply({message:"Could not reach Bitezy. Check your connection and resume to verify progress."},503);
  }
}

export {forward as GET, forward as POST, forward as PATCH};
