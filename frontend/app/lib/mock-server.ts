// STAND-IN BACKEND FOR THE DEMO. It runs in the browser.
// Only the mobile greeting survives a refresh. It follows the same rules as the planned FastAPI endpoints
// so the screens can be built and tested now. It is never used when NEXT_PUBLIC_USE_MOCK_API=false.
import type { ApiResult, InboxMessage, User } from './api';

const MIN = 60_000;
const OTP_TTL = 5 * MIN, RESEND_GAP = 30_000, BLOCK = 15 * MIN, RESET_TTL = 15 * MIN;

type Account = User & { password?: string; emailVerified: boolean; failedLogins: number; lockedUntil: number; tokenVersion: number };
type OtpState = { code?: string; expiresAt: number; attempts: number; blockedUntil: number; lastSentAt: number };

const accounts: Account[] = [
  // Sample customer for trying the "returning customer" paths.
  { id: 'u1', name: 'Riya Sharma', phone: '9876543210', email: 'riya@example.com', role: 'customer',
    password: 'bitezy-demo-pass', emailVerified: true, failedLogins: 0, lockedUntil: 0, tokenVersion: 0 },
];
const otps = new Map<string, OtpState>();
const sends: { phone: string; device: string; at: number }[] = [];
const tokens = new Map<string, { kind: 'reset' | 'verify'; accountId: string; expiresAt: number; used: boolean }>();
let inbox: InboxMessage[] = [];
let session: Account | null = null;

const now = () => Date.now();
const secs = (ms: number) => Math.max(1, Math.ceil(ms / 1000));
const id = () => crypto.randomUUID();
const ok = <T,>(data: T, message = 'OK'): ApiResult<T> => ({ ok: true, message, data });
const fail = (error_code: string, message: string, extra: { retry_after?: number; attempts_left?: number } = {}): ApiResult<never> =>
  ({ ok: false, error_code, message, ...extra });
const publicUser = (a: Account): User => ({ id: a.id, name: a.name, phone: a.phone ? '+91' + a.phone : null, email: a.email, role: 'customer' });
// Display-only demo state. Never persist a phone, code, password or login credential.
const demoKey = 'bitezy.mobilePreview';
function rememberDemo(a: Account) {
  try {
    localStorage.setItem(demoKey, JSON.stringify({ name: a.name, until: now() + 7 * 86400000 }));
  } catch { /* Storage may be disabled. */ }
}
const signIn = (a: Account) => { session = a;
  if (a.phone) rememberDemo(a);
 return publicUser(a); };
const send = (msg: Omit<InboxMessage, 'id' | 'at'>) => { inbox = [{ ...msg, id: id(), at: now() }, ...inbox].slice(0, 30); };
const token = (kind: 'reset' | 'verify', accountId: string, ttl: number) => {
  const value = crypto.randomUUID().replaceAll('-', '');
  tokens.set(value, { kind, accountId, expiresAt: now() + ttl, used: false });
  return value;
};
const minutes = (s: number) => (s >= 60 ? `${Math.ceil(s / 60)} minutes` : `${s} seconds`);

function normalisePhone(raw: unknown): string | null {
  const digits = String(raw ?? '').replace(/[\s-]/g, '').replace(/^\+?91(?=\d{10}$)/, '');
  return /^[6-9]\d{9}$/.test(digits) ? digits : null;
}

const routes: Record<string, (body: any) => ApiResult<any>> = {
  'POST /auth/otp/request': ({ phone, device_id }) => {
    if (!/^[0-9a-f-]{36}$/i.test(String(device_id ?? ''))) return fail('INVALID_DEVICE', 'Refresh the page and try again.');
    const digits = normalisePhone(phone);
    if (!digits) return fail('INVALID_PHONE', 'Enter a valid 10-digit mobile number.');
    const state = otps.get(digits) ?? { expiresAt: 0, attempts: 0, blockedUntil: 0, lastSentAt: 0 };
    const t = now();
    if (state.blockedUntil > t) {
      const wait = secs(state.blockedUntil - t);
      return fail('OTP_VERIFY_BLOCKED', `Too many incorrect codes. Try again in ${minutes(wait)}, or sign in with email.`, { retry_after: wait });
    }
    const waits: number[] = [];
    if (t - state.lastSentAt < RESEND_GAP) waits.push(RESEND_GAP - (t - state.lastSentAt));
    const hour = sends.filter(s => t - s.at < 60 * MIN);
    const byNumber = hour.filter(s => s.phone === digits);
    const byPair = byNumber.filter(s => s.device === device_id);
    if (byPair.length >= 5) waits.push(60 * MIN - (t - byPair[0].at));
    if (byNumber.length >= 10) waits.push(60 * MIN - (t - byNumber[0].at));
    if (waits.length) {
      const wait = secs(Math.max(...waits)); // the longest restriction decides
      return fail(wait <= 30 ? 'OTP_COOLDOWN' : 'OTP_RATE_LIMITED', `Please wait ${minutes(wait)} before requesting another code.`, { retry_after: wait });
    }
    const code = String(crypto.getRandomValues(new Uint32Array(1))[0] % 1_000_000).padStart(6, '0');
    otps.set(digits, { ...state, code, expiresAt: t + OTP_TTL, lastSentAt: t }); // resending keeps the attempt count
    sends.push({ phone: digits, device: device_id, at: t });
    send({ channel: 'sms', to: '+91 ' + digits, body: `${code} is your Bitezy code. It expires in 5 minutes. Never share it with anyone, including Bitezy staff.` });
    return ok({ expires_in: 300, resend_after: 30 }, 'OTP sent successfully');
  },

  'POST /auth/otp/verify': ({ phone, code }) => {
    const digits = normalisePhone(phone);
    const state = digits ? otps.get(digits) : undefined;
    const t = now();
    if (!digits || !state) return fail('OTP_EXPIRED', 'Request a new code to continue.');
    if (state.blockedUntil > t) {
      const wait = secs(state.blockedUntil - t);
      return fail('OTP_VERIFY_BLOCKED', `Too many incorrect codes. Try again in ${minutes(wait)}, or sign in with email.`, { retry_after: wait });
    }
    if (!state.code || state.expiresAt <= t) return fail('OTP_EXPIRED', 'This code has expired. Request a new one.');
    if (String(code) !== state.code) {
      state.attempts += 1;
      if (state.attempts >= 5) {
        Object.assign(state, { code: undefined, attempts: 0, blockedUntil: t + BLOCK });
        return fail('OTP_VERIFY_BLOCKED', 'Too many incorrect codes. Try again in 15 minutes, or sign in with email.', { retry_after: 900 });
      }
      const left = 5 - state.attempts;
      return fail('OTP_INCORRECT', `Incorrect code. ${left} ${left === 1 ? 'attempt' : 'attempts'} left.`, { attempts_left: left });
    }
    Object.assign(state, { code: undefined, attempts: 0 }); // a code works only once
    const existing = accounts.find(a => a.phone === digits);
    if (existing) return ok({ result: 'signed_in', user: signIn(existing) }, 'Signed in');
    const account: Account = { id: id(), name: null, phone: digits, email: null, role: 'customer',
      emailVerified: false, failedLogins: 0, lockedUntil: 0, tokenVersion: 0 };
    accounts.push(account);
    return ok({ result: 'created', user: signIn(account) }, 'Account created');
  },

  'PATCH /customer/profile': ({ name }) => {
    if (!session) return fail('SIGN_IN_REQUIRED', 'Sign in again.');
    if (!/^[\p{L}][\p{L} .'-]{0,59}$/u.test(String(name ?? '').trim())) return fail('INVALID_NAME', 'Enter your name using letters only.');
    session.name = String(name).trim();
    rememberDemo(session);
    return ok({ user: publicUser(session) }, 'Name saved');
  },

  'POST /auth/login': ({ email, password }) => {
    const address = String(email ?? '').trim().toLowerCase();
    const account = accounts.find(a => a.email === address);
    const t = now();
    if (account && account.lockedUntil > t) {
      const wait = secs(account.lockedUntil - t);
      return fail('ACCOUNT_LOCKED', `Too many attempts. Try again in ${minutes(wait)} or reset your password.`, { retry_after: wait });
    }
    if (!account || account.password !== password) {
      if (account && ++account.failedLogins >= 5) {
        Object.assign(account, { failedLogins: 0, lockedUntil: t + BLOCK });
        return fail('ACCOUNT_LOCKED', 'Too many attempts. Try again in 15 minutes or reset your password.', { retry_after: 900 });
      }
      return fail('INVALID_CREDENTIALS', 'Email or password is incorrect.');
    }
    if (!account.emailVerified) {
      send({ channel: 'email', to: address, subject: 'Verify your email', body: 'Open the link to verify your email and sign in.',
        link: { label: 'Verify email', action: 'verify', token: token('verify', account.id, 24 * 60 * MIN) } });
      return fail('EMAIL_NOT_VERIFIED', 'Verify your email first. We sent a new link to your inbox.');
    }
    account.failedLogins = 0;
    return ok({ user: signIn(account) }, 'Signed in');
  },

  'POST /auth/register': ({ name, email, password, accept_terms }) => {
    const address = String(email ?? '').trim().toLowerCase();
    if (!/^[\p{L}][\p{L} .'-]{0,59}$/u.test(String(name ?? '').trim())) return fail('INVALID_NAME', 'Enter your name using letters only.');
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(address)) return fail('INVALID_EMAIL', 'Enter a valid email address.');
    const pw = String(password ?? '');
    if (pw.length < 8 || pw.length > 128) return fail('WEAK_PASSWORD', 'Use between 8 and 128 characters.');
    if (accept_terms !== true) return fail('TERMS_REQUIRED', 'Accept the Terms and Privacy Policy to create your account.');
    const existing = accounts.find(a => a.email === address);
    if (existing) {
      // Same reply as a new sign-up, so this form can't reveal who has an account.
      send({ channel: 'email', to: address, subject: 'You already have a Bitezy account',
        body: 'Someone tried to sign up with this email. If it was you, sign in or reset your password.' });
    } else {
      const account: Account = { id: id(), name: String(name).trim(), phone: null, email: address, role: 'customer', password: pw,
        emailVerified: false, failedLogins: 0, lockedUntil: 0, tokenVersion: 0 };
      accounts.push(account);
      send({ channel: 'email', to: address, subject: 'Verify your email', body: 'Welcome to Bitezy. Open the link to verify your email and sign in.',
        link: { label: 'Verify email', action: 'verify', token: token('verify', account.id, 24 * 60 * MIN) } });
    }
    return ok({ email: address }, 'Check your inbox');
  },

  'POST /auth/email/verify': ({ token: value }) => {
    const entry = tokens.get(String(value ?? ''));
    const account = entry && accounts.find(a => a.id === entry.accountId);
    if (!entry || entry.kind !== 'verify' || entry.used || entry.expiresAt <= now() || !account)
      return fail('LINK_INVALID', 'This link has expired or was already used.');
    entry.used = true;
    account.emailVerified = true;
    return ok({ user: signIn(account) }, 'Email verified');
  },

  'POST /auth/password/forgot': ({ email }) => {
    const address = String(email ?? '').trim().toLowerCase();
    const account = accounts.find(a => a.email === address);
    if (account) send({ channel: 'email', to: address, subject: 'Reset your password',
      body: 'Open the link within 15 minutes to choose a new password. If you didn’t ask for this, ignore this email.',
      link: { label: 'Choose a new password', action: 'reset', token: token('reset', account.id, RESET_TTL) } });
    return ok(null, 'If an account exists for this email, we’ve sent a reset link.');
  },

  'POST /auth/password/reset': ({ token: value, password }) => {
    const entry = tokens.get(String(value ?? ''));
    const account = entry && accounts.find(a => a.id === entry.accountId);
    if (!entry || entry.kind !== 'reset' || entry.used || entry.expiresAt <= now() || !account)
      return fail('LINK_INVALID', 'This reset link has expired or was already used. Request a new one.');
    const pw = String(password ?? '');
    if (pw.length < 8 || pw.length > 128) return fail('WEAK_PASSWORD', 'Use between 8 and 128 characters.');
    entry.used = true;
    Object.assign(account, { password: pw, failedLogins: 0, lockedUntil: 0, emailVerified: true });
    account.tokenVersion += 1; // signs out every other device
    send({ channel: 'email', to: account.email!, subject: 'Your password was changed',
      body: 'Your Bitezy password was just changed and other devices were signed out. If this wasn’t you, reset it again now.' });
    return ok({ user: signIn(account) }, 'Password changed');
  },

  'POST /auth/logout': () => { session = null; try { localStorage.removeItem(demoKey); } catch {} return ok(null, 'Signed out'); },
  'GET /demo/inbox': () => ok(inbox),
};

export const mockServer = {
  async handle<T>(method: string, path: string, body: unknown): Promise<ApiResult<T>> {
    await new Promise(resolve => setTimeout(resolve, 350)); // feel of a real network call
    const route = routes[`${method} ${path}`];
    return route ? route(body ?? {}) : fail('NOT_FOUND', 'Not Found');
  },
  restoreDemo(): User | null {
    try {
      const saved = JSON.parse(localStorage.getItem(demoKey) ?? 'null');
      if (saved?.until > now() && (saved.name === null || typeof saved.name === 'string'))
        return { id: 'preview', role: 'customer', name: saved.name, phone: null, email: null };
    } catch { /* Missing or invalid demo state. */ }
    return null;
  },
  currentUser: () => (session ? publicUser(session) : null),
};
