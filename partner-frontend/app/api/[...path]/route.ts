import { NextRequest, NextResponse } from "next/server";

const base = (process.env.BITEZY_API_URL || "http://127.0.0.1:8001/api/v1").replace(/\/$/, "");
const cookie = "bitezy_partner";
const allowed = new Set(["POST auth/login", "POST auth/logout", "GET partner/dashboard",
  "PATCH partner/status", "PATCH partner/location", "DELETE partner/location", "GET partner/orders/available"]);

async function forward(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const path = (await ctx.params).path.join("/");
  const key = req.method + " " + path;
  const error = (message: string, status: number) => NextResponse.json({ message }, { status });
  if (!allowed.has(key) && !/^POST partner\/orders\/[a-f0-9]{24}\/(accept|release)$/.test(key))
    return error("Unknown partner request.", 404);
  if (req.method !== "GET" && req.headers.get("origin") !== req.nextUrl.protocol + "//" + req.headers.get("host"))
    return error("Open this page directly to continue.", 403);

  // Browser cookies are shared between ports. Forward only the partner session.
  const login = path === "auth/login";
  const token = req.cookies.get(cookie)?.value;
  if (!login && !token) return error("Sign in to continue.", 401);
  const headers = new Headers({ "Content-Type": "application/json" });
  if (!login) headers.set("Cookie", "access_token=" + token);
  try {
    const remote = await fetch(base + "/" + path, {
      method: req.method, headers, cache: "no-store", redirect: "error",
      body: req.method === "GET" ? undefined : await req.text(), signal: AbortSignal.timeout(12000)
    });
    const result = await remote.json();
    if (login && remote.ok && result.data?.user?.role !== "partner")
      return error("Use an approved delivery partner account.", 403);
    const response = NextResponse.json(login && remote.ok ? { success: true } : result,
      { status: remote.status, headers: { "Cache-Control": "private, no-store" } });
    if (login && remote.ok) {
      const value = remote.headers.get("set-cookie")?.match(/(?:^|,\s*)access_token=([^;]+)/)?.[1];
      if (!value) return error("Session could not be started.", 502);
      response.cookies.set(cookie, value, { httpOnly: true, sameSite: "strict",
        secure: req.nextUrl.protocol === "https:", path: "/api" });
    } else if (path === "auth/logout" || remote.status === 401) {
      response.cookies.set(cookie, "", { maxAge: 0, path: "/api" });
    }
    return response;
  } catch {
    return error("Cannot reach the Bitezy API. Check your connection and refresh.", 503);
  }
}

export { forward as GET, forward as POST, forward as PATCH, forward as DELETE };
