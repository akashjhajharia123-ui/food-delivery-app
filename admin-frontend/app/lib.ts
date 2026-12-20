export const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8002/api/v1";
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}
export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await fetch(BASE + path, {
    method, credentials: "include", cache: "no-store",
    ...(body === undefined ? {} : { headers: {"Content-Type":"application/json"}, body: JSON.stringify(body) }),
  });
  const json = await res.json().catch(() => null);
  if (!res.ok || !json?.success) throw new ApiError(res.status, json?.message || "Request failed.");
  return json.data as T;
}
export const rupees = (paise?: number) => new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",maximumFractionDigits:2}).format((paise ?? 0)/100);
export const date = (value?: string) => value ? new Date(value).toLocaleString("en-IN",{dateStyle:"medium",timeStyle:"short"}) : "—";
export const label = (value?: string) => (value || "unknown").replaceAll("_"," ");
export type User = {id:string; name:string; email?:string; role:string; status?:string};
