// Connected mode uses FastAPI for both mobile and email login.
import { mockServer } from './mock-server';

export type ApiOk<T> = { ok: true; message: string; data: T };
export type ApiFail = { ok: false; error_code: string; message: string; retry_after?: number; attempts_left?: number };
export type ApiResult<T> = ApiOk<T> | ApiFail;

export type User = { id: string; name: string | null; phone: string | null; email: string | null; role: 'customer' };
export type InboxMessage = { id: string; channel: 'sms' | 'email'; to: string; subject?: string; body: string; link?: { label: string; token: string; action: 'verify' | 'reset' }; at: number };

export const liveMobile = process.env.NEXT_PUBLIC_MOBILE_API === 'true';
const BASE = process.env.NEXT_PUBLIC_API_URL ?? 'http://127.0.0.1:8001/api/v1';
export const API_BASE = BASE;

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
  cuisine_id?: string; photo_file_id?: string; bestseller?: boolean; nutrition?: { calories: number; protein_g: number };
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
  home: () => call<Items & { categories: { _id: string; name: string }[]; cuisines: { _id: string; name: string }[] }>('GET', '/customer/home'),
  search: (q: string) => call<Items>('GET', '/customer/search?q=' + encodeURIComponent(q)),
  meal: (id: string) => call<Dish>('GET', '/customer/meals/' + encodeURIComponent(id)),
  cart: () => call<Cart>('GET', '/customer/cart/current'),
  add: (line: CartLine) => call<Cart>('POST', '/customer/cart/items', line),
  edit: (index: number, menu_item_id: string, qty: number) => call<Cart>('PATCH', '/customer/cart/items/' + index, { menu_item_id, qty }),
  clear: () => call('DELETE', '/customer/cart'),
};

// ---------- signed-in customer ----------
export type Address = { _id: string; label: string; line: string; landmark?: string; is_default: boolean;
  location: { type: 'Point'; coordinates: [number, number] } };
export type AddressInput = { label: string; line: string; landmark: string; latitude: number; longitude: number; make_default?: boolean };
export type Bill = { items_paise: number; packaging_paise: number; delivery_fee_paise: number; platform_fee_paise: number; gst_paise: number; total_paise: number };
export type OrderLine = CartLine & { name: string; price_paise: number; line_total_paise: number; food_type: Dish['food_type'] };
export type Checkout = { items: OrderLine[]; bill: Bill; tip_paise: number; payable_paise: number; distance_km: number;
  wallet_balance_paise: number; wallet_enough: boolean; address: Address; mobile_verified: boolean; eta_min: [number, number] };
export type Recipient = { name: string; phone: string };
export type Estimate = { address_id: string; label: string; line: string; distance_km: number; eta_min: [number, number]; delivery_fee_paise: number };
export type Tracking = { order_no: string; status: OrderStatus; recipient_name: string | null; gift_message: string; scheduled_for: string | null;
  timeline: { status: OrderStatus; at: string }[]; items: { name: string; qty: number; price_paise?: number }[];
  prices_hidden: boolean; total_paise?: number; to_collect_paise?: number };
export type ContactStatus = { phone: string | null; phone_verified: boolean; email: string | null; has_password: boolean;
  pending_phone: string | null; pending_email: string | null };
export type CheckoutChoice = { address_id: string; payment_method: 'cod' | 'wallet'; tip_paise: number; instructions: string; no_cutlery: boolean;
  allergy_note?: string; scheduled_for?: string | null; recipient?: Recipient | null; save_recipient?: boolean;
  gift_message?: string; hide_prices?: boolean; leave_at_door?: boolean };
export type OrderStatus = 'placed' | 'accepted' | 'preparing' | 'ready' | 'picked_up' | 'delivered' | 'cancelled';
export type OrderSummary = { _id: string; order_no: string; status: OrderStatus; created_at: string; total_paise: number; items: string[]; payment_method: 'cod' | 'wallet' };
export type Complaint = { _id: string; ticket_no: string; type: string; status: 'open' | 'solved' | 'rejected'; description?: string;
  created_at?: string; decision?: { action: string; refund_paise?: number; note?: string } };
export type Order = { _id: string; order_no: string; status: OrderStatus; created_at: string; items: OrderLine[]; bill: Bill; tip_paise: number;
  payment: { method: 'cod' | 'wallet'; wallet_used_paise: number; to_collect_paise: number; status: string };
  address: Omit<Address, '_id' | 'is_default'>; instructions: string; no_cutlery: boolean; prep_time_min?: number;
  status_history: { status: OrderStatus; at: string; event?: string }[]; cancel_reason?: string; refund_paise?: number;
  can_cancel: boolean; complaint_open_until: string | null; partner?: { name: string | null; phone: string | null };
  delivery_message?: string; complaints: (Complaint & { photo_file_ids?: string[] })[];
  allergy_note?: string; scheduled_for?: string | null; recipient?: Recipient | null; gift_message?: string; hide_prices?: boolean;
  leave_at_door?: boolean; can_review_food: boolean; can_review_partner: boolean; dispute_open_until: string | null;
  food_review?: Review; partner_review?: Review; arrive_between?: [string, string] };
export type Review = { stars: number; text?: string; hidden?: boolean };
export type Invoice = { invoice_no: string; order_no: string; date: string; note: string; payment_method: 'cod' | 'wallet';
  seller: { name: string; address: string; gstin: string; fssai: string };
  customer: { name: string | null; phone: string | null; email: string | null }; deliver_to: { label: string; line: string; landmark?: string };
  items: { name: string; qty: number; unit_price_paise: number; amount_paise: number; extras: string[] }[];
  bill: Bill; cgst_paise: number; sgst_paise: number; tip_paise: number };
export type WalletEntry = { _id: string; type: 'credit' | 'debit'; amount_paise: number; reason: string; balance_after_paise: number; created_at: string; note?: string };
export type Notice = { _id: string; title: string; body: string; read: boolean; created_at: string; order_id?: string };
export type DeletionRequest = { status: 'pending' | 'in_review' | 'completed' | 'rejected'; due_at: string; created_at: string } | null;

export const account = {
  addresses: () => call<Address[]>('GET', '/customer/addresses'),
  addAddress: (a: AddressInput) => call<Address[]>('POST', '/customer/addresses', a),
  editAddress: (id: string, a: AddressInput) => call<Address[]>('PATCH', '/customer/addresses/' + id, a),
  makeDefault: (id: string) => call<Address[]>('POST', '/customer/addresses/' + id + '/default'),
  deleteAddress: (id: string) => call<Address[]>('DELETE', '/customer/addresses/' + id),
  preview: (c: CheckoutChoice) => call<Checkout>('POST', '/customer/checkout/preview', c),
  placeOrder: (c: CheckoutChoice, expected_total_paise: number, key: string) =>
    call<{ order: Order; replayed: boolean }>('POST', '/customer/orders', { ...c, expected_total_paise }, key),
  orders: (filters: { restaurant?: string; from?: string; to?: string } = {}) =>
    call<{ active: OrderSummary[]; past: OrderSummary[]; restaurants: string[] }>('GET', '/customer/orders?' +
      new URLSearchParams(Object.entries(filters).filter(([, v]) => v) as [string, string][]).toString()),
  reorder: (id: string) => call<{ added: string[]; skipped: string[]; items: CartLine[] }>('POST', '/customer/orders/' + id + '/reorder'),
  invoice: (id: string) => call<Invoice>('GET', '/customer/orders/' + id + '/invoice'),
  review: (order_id: string, kind: 'food' | 'partner', stars: number, text: string) =>
    call<Review>('POST', '/customer/reviews', { order_id, kind, stars, text }),
  preferences: () => call<{ veg_mode: boolean }>('GET', '/customer/preferences'),
  setVegMode: (veg_mode: boolean) => call<{ veg_mode: boolean }>('PATCH', '/customer/preferences', { veg_mode }),
  searches: () => call<string[]>('GET', '/customer/searches'),
  saveSearch: (q: string) => call<string[]>('POST', '/customer/searches', { q }),
  clearSearches: () => call<string[]>('DELETE', '/customer/searches'),
  favourites: () => call<Dish[]>('GET', '/customer/favourites'),
  favourite: (id: string, on: boolean) => call<string[]>(on ? 'PUT' : 'DELETE', '/customer/favourites/' + id),
  recipients: () => call<Recipient[]>('GET', '/customer/recipients'),
  contactStatus: () => call<ContactStatus>('GET', '/customer/account/contact-status'),
  estimate: () => call<Estimate | null>('GET', '/customer/delivery-estimate'),
  changePassword: (current_password: string, new_password: string) =>
    call<{ user: User }>('POST', '/auth/change-password', { current_password, new_password }),
  track: (token: string) => call<Tracking>('GET', '/track/' + encodeURIComponent(token)),
  addPhone: (phone: string, current_password?: string) =>
    call<{ phone: string; resend_after: number }>('POST', '/customer/account/phone', { phone, current_password: current_password || null }),
  verifyPhone: (code: string) => call<{ user: User }>('POST', '/customer/account/phone/verify', { code }),
  addEmail: (email: string, password?: string, current_password?: string) =>
    call<{ email: string }>('POST', '/customer/account/email', { email, password: password || null, current_password: current_password || null }),
  verifyEmail: (token: string) => call<{ user: User }>('POST', '/customer/account/email/verify', { token }),
  contactInbox: () => call<{ channel: 'sms' | 'email'; to: string; body: string; token?: string }[]>('GET', '/customer/account/demo-inbox'),
  forgetRecipient: (phone: string) => call<Recipient[]>('DELETE', '/customer/recipients/' + encodeURIComponent(phone)),
  order: (id: string) => call<Order>('GET', '/customer/orders/' + id),
  cancel: (id: string, reason: string) => call<{ status: string; refund_paise: number }>('POST', '/customer/orders/' + id + '/cancel', { reason }),
  complain: (order_id: string, type: string, description: string) => call<Complaint>('POST', '/customer/complaints', { order_id, type, description }),
  wallet: () => call<{ balance_paise: number; transactions: WalletEntry[] }>('GET', '/customer/wallet'),
  notices: () => call<{ unread: number; items: Notice[] }>('GET', '/customer/notifications'),
  readNotices: () => call<{ unread: number }>('POST', '/customer/notifications/read'),
  saveName: (name: string) => call<{ user: User }>('PATCH', '/customer/profile', { name }),
  exportData: () => call<Record<string, unknown>>('GET', '/customer/account/export'),
  deletion: () => call<DeletionRequest>('GET', '/customer/account/deletion'),
  requestDeletion: () => call<DeletionRequest>('POST', '/customer/account/deletion'),
};

// Demo delivery areas around the Powai kitchen. Picking an area gives the map point; there is no map pin in this demo.
export const AREAS = [
  { name: 'Powai – Hiranandani Gardens', lat: 19.1197, lng: 72.9052 },
  { name: 'Powai – IIT Bombay', lat: 19.1334, lng: 72.9133 },
  { name: 'Chandivali', lat: 19.1105, lng: 72.8977 },
  { name: 'Saki Naka', lat: 19.1030, lng: 72.8880 },
  { name: 'Kanjurmarg', lat: 19.1290, lng: 72.9310 },
  { name: 'Vikhroli', lat: 19.1110, lng: 72.9280 },
  { name: 'Ghatkopar', lat: 19.0860, lng: 72.9081 },
  { name: 'Andheri East', lat: 19.1136, lng: 72.8697 },
  { name: 'Bhandup', lat: 19.1440, lng: 72.9370 },
  { name: 'Mulund', lat: 19.1726, lng: 72.9425 },
];
export const money = (paise: number) => '₹' + (paise / 100).toLocaleString('en-IN', paise % 100 ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : {});
// The server stores times in UTC but sends them without a time zone; read them as UTC.
export const showTime = (iso: string) => new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + 'Z')
  .toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
export const parseTime = (iso: string) => new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + 'Z');

export const mealPhoto = (dish: Dish) => dish.photo_file_id ? `${BASE}/customer/meals/${dish._id}/photo` : null;

// Photos go as a file upload, not JSON.
export async function uploadComplaintPhoto(complaintId: string, file: File): Promise<ApiResult<{ photos: number }>> {
  try {
    const form = new FormData();
    form.append('file', file);
    const response = await fetch(`${BASE}/customer/complaints/${complaintId}/photos`, { method: 'POST', credentials: 'include', body: form });
    const json = await response.json();
    return json.success ? { ok: true, message: json.message, data: json.data } : { ok: false, ...json };
  } catch {
    return { ok: false, error_code: 'NETWORK_ERROR', message: 'Check your internet connection and try again.' };
  }
}

// Guests keep their recent searches and veg choice in this browser only.
export const guestStore = {
  get<T>(key: string, fallback: T): T { try { return JSON.parse(localStorage.getItem('bitezy:' + key) ?? '') as T; } catch { return fallback; } },
  set(key: string, value: unknown) { try { localStorage.setItem('bitezy:' + key, JSON.stringify(value)); } catch { /* private mode */ } },
  clear() { try { ['searches', 'veg'].forEach(k => localStorage.removeItem('bitezy:' + k)); } catch { /* ignore */ } },
};
