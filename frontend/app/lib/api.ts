// Every call from the screens to the backend goes through this file.
// Today it uses a stand-in ("mock") backend that follows the planned API contract
// (docs/request-otp.md and docs/HANDOVER.md). When the FastAPI endpoints are ready,
// set NEXT_PUBLIC_USE_MOCK_API=false and the same functions call the real server.
import { mockServer } from './mock-server';

export type ApiOk<T> = { ok: true; message: string; data: T };
export type ApiFail = { ok: false; error_code: string; message: string; retry_after?: number; attempts_left?: number };
export type ApiResult<T> = ApiOk<T> | ApiFail;

export type User = { id: string; name: string; phone: string | null; email: string | null; role: 'customer' };
export type InboxMessage = { id: string; channel: 'sms' | 'email'; to: string; subject?: string; body: string; link?: { label: string; token: string; action: 'verify' | 'reset' }; at: number };

const USE_MOCK = process.env.NEXT_PUBLIC_USE_MOCK_API !== 'false';
const BASE = process.env.NEXT_PUBLIC_API_URL ?? 'http://127.0.0.1:8001/api/v1';

async function call<T>(method: string, path: string, body?: unknown, idempotencyKey?: string): Promise<ApiResult<T>> {
  if (USE_MOCK) return mockServer.handle<T>(method, path, body);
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

export const api = {
  requestOtp: (phone: string) =>
    call<{ expires_in: number; resend_after: number }>('POST', '/auth/otp/request', { phone, device_id: deviceId() }, crypto.randomUUID()),
  verifyOtp: (phone: string, code: string) =>
    call<{ result: 'signed_in'; user: User } | { result: 'registration_required'; ticket_expires_in: number }>('POST', '/auth/otp/verify', { phone, code }),
  registerMobile: (name: string, acceptTerms: boolean, marketingOptIn: boolean) =>
    call<{ user: User }>('POST', '/auth/register/mobile', { name, accept_terms: acceptTerms, marketing_opt_in: marketingOptIn }),
  emailSignIn: (email: string, password: string) =>
    call<{ user: User }>('POST', '/auth/login', { email, password }),
  emailRegister: (name: string, email: string, password: string, acceptTerms: boolean, marketingOptIn: boolean) =>
    call<{ email: string }>('POST', '/auth/register', { name, email, password, accept_terms: acceptTerms, marketing_opt_in: marketingOptIn }),
  forgotPassword: (email: string) => call<null>('POST', '/auth/password/forgot', { email }),
  resetPassword: (token: string, password: string) => call<{ user: User }>('POST', '/auth/password/reset', { token, password }),
  verifyEmail: (token: string) => call<{ user: User }>('POST', '/auth/email/verify', { token }),
  signOut: () => call<null>('POST', '/auth/logout'),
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
    if (COMMON_PASSWORDS.has(password.toLowerCase())) return 'This password is too common. Choose another.';
    return null;
  },
};

// A short sample of the most-used passwords. The backend checks a longer list.
export const COMMON_PASSWORDS = new Set([
  '12345678', '123456789', '1234567890', 'password', 'password1', 'password123', 'qwerty123', 'iloveyou',
  '11111111', '00000000', 'abcd1234', 'india123', 'welcome1', 'admin123', 'qwertyuiop', '87654321',
]);
