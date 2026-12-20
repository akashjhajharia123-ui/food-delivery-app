export type Overview = {
  name: string; online: boolean; sharing: boolean; cash: number; completed: number; earned: number;
  active: null | { id: string; order_no: string; status: "ready" | "picked_up" };
};
export type Offer = { id: string; number: string; pickup: string; items: number;
  method: "cod" | "wallet"; cash: number; quote: number | null };

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const reply = await fetch("/api/" + path, { method, cache: "no-store",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const result = await reply.json();
  if (!reply.ok || !result.success) throw new ApiError(reply.status, result.message || "Please retry.");
  return result.data;
}

export function locate(): Promise<{latitude: number; longitude: number}> {
  return new Promise((resolve, reject) => {
    const failed = () => reject(new Error("Location unavailable. Allow location access and try again."));
    if (!navigator.geolocation) return failed();
    navigator.geolocation.getCurrentPosition(({coords}) => resolve({
      latitude: coords.latitude, longitude: coords.longitude
    }), failed, {enableHighAccuracy: true, timeout: 10000, maximumAge: 0});
  });
}
