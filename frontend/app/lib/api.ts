// Connected mode uses FastAPI for both mobile and email login.
import { mockServer } from './mock-server';

export type ApiOk<T> = { ok: true; message: string; data: T };
export type ApiFail = { ok: false; error_code: string; message: string; retry_after?: number; attempts_left?: number };
export type ApiResult<T> = ApiOk<T> | ApiFail;

export type User = { id: string; name: string | null; phone: string | null; email: string | null; role: 'customer' };
export type InboxMessage = { id: string; channel: 'sms' | 'email'; to: string; subject?: string; body: string; link?: { label: string; token: string; action: 'verify' | 'reset' }; at: number };

export const liveMobile = process.env.NEXT_PUBLIC_MOBILE_API === 'true';
const BASE = process.env.NEXT_PUBLIC_API_URL ?? 'http://127.0.0.1:8001/api/v1';

async function call<T>(method: string, path: string, body?: unknown, idempotencyKey?: string): Promise<ApiResult<T>> {
  if (!liveMobile) return mockServer.handle<T>(method, path, body);
  try {
    const response = await fetch(BASE + path, {
      method,
      credentials: 'include', // sends our httpOnly login cookie
      headers: { 'Content-Type': 'application/json', ...(idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const json = await response.json();
    return json.success ? { ok: true, message: json.message, data: json.data } : { ok: false, ...json };
  } catch {
    return { ok: false, error_code: 'NETWORK_ERROR', message: 'Check your internet connection and try again.' };
  }
}

// A random ID for this browser, required by the OTP rules. It identifies the browser, not the person.
export function deviceId(): string {
  try {
    let id = localStorage.getItem('bitezy_device_id');
    if (!id) { id = crypto.randomUUID(); localStorage.setItem('bitezy_device_id', id); }
    return id;
  } catch {
    return crypto.randomUUID();
  }
}

let challenge: { phone: string; id: string } | undefined;
let retry: { phone: string; key: string } | undefined;

export const api = {
  async requestOtp(phone: string) {
    const key = retry?.phone === phone ? retry.key : crypto.randomUUID();
    const res = await call<{ expires_in: number; resend_after: number; verification_id: string }>(
      'POST', '/auth/otp/request', { phone, device_id: deviceId() }, key);
    retry = !res.ok && res.error_code === 'NETWORK_ERROR' ? { phone, key } : undefined;
    if (res.ok && liveMobile) challenge = { phone, id: res.data.verification_id };
    return res;
  },
  verifyOtp: (phone: string, code: string) =>
    call<{ result: 'signed_in' | 'created'; user: User }>('POST', '/auth/otp/verify',
      liveMobile ? { verification_id: challenge?.phone === phone ? challenge.id : undefined, code } : { phone, code }),
  saveMobileName: (name: string) =>
    call<{ user: User }>('PATCH', '/customer/profile', { name }),
  async restore() {
    if (!liveMobile) return mockServer.restoreDemo();
    const res = await call<{ user: User | null }>('GET', '/auth/customer-session');
    return res.ok ? res.data.user : null;
  },
  emailSignIn: (email: string, password: string) =>
    call<{ user: User }>('POST', '/auth/login', { email, password, customer_only: true }),
  emailRegister: (name: string, email: string, password: string, acceptTerms: boolean, marketingOptIn: boolean) =>
    call<{ email: string }>('POST', '/auth/register', { role: 'customer', name, email, password, accept_terms: acceptTerms, marketing_opt_in: marketingOptIn }),
  forgotPassword: (email: string) => call<null>('POST', '/auth/password/forgot', { email }),
  resetPassword: (token: string, password: string) => call<{ user: User }>('POST', '/auth/password/reset', { token, password }),
  verifyEmail: (token: string) => call<{ user: User }>('POST', '/auth/email/verify', { token }),
  async signOut() {
    challenge = undefined;
    return call<null>('POST', '/auth/logout');
  },
  demoInbox: () => call<InboxMessage[]>('GET', '/demo/inbox'),
};

// Same rules as the backend. The screen checks them for quick feedback; the server checks again.
export const rules = {
  phoneDigits: (value: string) => value.replace(/\D/g, '').replace(/^91(?=\d{10}$)/, '').slice(0, 10),
  isValidPhone: (digits: string) => /^[6-9]\d{9}$/.test(digits),
  formatPhone: (digits: string) => (digits.length > 5 ? digits.slice(0, 5) + ' ' + digits.slice(5) : digits),
  maskPhone: (digits: string) => `+91 ${digits.slice(0, 2)}XXX XX${digits.slice(7)}`,
  isValidName: (name: string) => /^[\p{L}][\p{L} .'-]{0,59}$/u.test(name.trim()),
  isValidEmail: (email: string) => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.trim()),
  passwordProblem: (password: string): string | null => {
    if (password.length < 8) return 'Use at least 8 characters.';
    if (password.length > 128) return 'Use 128 characters or fewer.';
    if (new TextEncoder().encode(password).length > 72) return 'Use at most 72 bytes for your password.';
    if (COMMON_PASSWORDS.has(password.toLowerCase())) return 'This password is too common. Choose another.';
    return null;
  },
};

// A short sample of the most-used passwords. The backend checks a longer list.
export const COMMON_PASSWORDS = new Set([
  '12345678', '123456789', '1234567890', 'password', 'password1', 'password123', 'qwerty123', 'iloveyou',
  '11111111', '00000000', 'abcd1234', 'india123', 'welcome1', 'admin123', 'qwertyuiop', '87654321',
]);

export type Extra = { name: string; extra_paise: number };
export type OptionGroup = { name: string; required: boolean; choices: Extra[] };
export type Dish = {
  _id: string; name: string; restaurant_name: string; price_paise: number;
  food_type: 'veg' | 'egg' | 'non_veg'; category_ids: string[]; in_stock: boolean;
  description?: string; item_type?: 'meal' | 'combo'; option_groups?: OptionGroup[]; add_ons?: Extra[];
  combo_meals?: { _id: string; name: string; food_type: Dish['food_type'] }[];
};
export type CartLine = { menu_item_id: string; qty: number; choices?: Record<string, string>; add_ons?: string[]; note?: string };
type Items = { items: Dish[] };
type Cart = { items: CartLine[] };

// Shown to the customer only. The server works out the real price when the meal is added.
export function unitPrice(dish: Dish, choices: Record<string, string> = {}, addOns: string[] = []) {
  let paise = dish.price_paise;
  for (const group of dish.option_groups ?? []) paise += group.choices.find(c => c.name === choices[group.name])?.extra_paise ?? 0;
  for (const extra of dish.add_ons ?? []) if (addOns.includes(extra.name)) paise += extra.extra_paise;
  return paise;
}

export const catalogue = {
  home: () => call<Items & { categories: { _id: string; name: string }[] }>('GET', '/customer/home'),
  search: (q: string) => call<Items>('GET', '/customer/search?q=' + encodeURIComponent(q)),
  meal: (id: string) => call<Dish>('GET', '/customer/meals/' + encodeURIComponent(id)),
  cart: () => call<Cart>('GET', '/customer/cart/current'),
  add: (line: CartLine) => call<Cart>('POST', '/customer/cart/items', line),
  edit: (index: number, menu_item_id: string, qty: number) => call<Cart>('PATCH', '/customer/cart/items/' + index, { menu_item_id, qty }),
  clear: () => call('DELETE', '/customer/cart'),
};
