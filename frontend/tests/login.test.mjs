// End-to-end checks for the six login screens. Start the app first (npm run dev), then: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { chromium } from 'playwright';

const URL = process.env.APP_URL ?? 'http://127.0.0.1:3000/';
const sizes = [[1440, 900], [390, 844], [320, 680], [820, 900]];

async function open(t, width, height) {
  const browser = await chromium.launch({ channel: 'chrome' });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width, height }, reducedMotion: 'reduce' });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  t.after(() => assert.deepEqual(errors, []));
  await page.goto(URL, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.fonts.ready);
  const button = name => page.getByRole('button', { name, exact: true });
  const shot = async name => { if (process.env.SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.SCREENSHOT_DIR}/${name}-${width}.png` }); };
  // Reads the newest message from the demo inbox, then closes it.
  const inbox = async () => {
    await button('Demo inbox').click();
    const text = await page.locator('.messages li').first().innerText();
    return text;
  };
  return { page, button, shot, inbox };
}

for (const [width, height] of sizes) {
  test(`welcome and carousel at ${width}px`, async t => {
    const { page, button, shot } = await open(t, width, height);
    assert.equal(await page.locator('body').evaluate(el => el.scrollWidth), width, 'no sideways scroll');
    await page.getByText('Sign in, or explore meals as a guest.').waitFor();
    await page.getByText(/By continuing, you agree to our Terms and Privacy Policy/).waitFor();
    await shot('welcome');
    await button('Show Chicken Biryani').click();
    await page.getByText('Dum House, ₹299').waitFor();
    if (width <= 760) {
      const photo = await page.locator('.showcase').boundingBox();
      assert.ok(photo.height <= height * 0.4 + 1, 'photo at most 40% of the screen');
    }
    await button('How this demo works').click();
    await page.getByRole('dialog').waitFor();
    await page.keyboard.press('Escape');
    await button('Explore as guest').click();
    await page.getByRole('searchbox').fill('biryani');
    assert.equal(await page.locator('.meal').count(), 1);
  });

  test(`mobile sign-up with OTP at ${width}px`, async t => {
    const { page, button, shot, inbox } = await open(t, width, height);
    await button('Continue with mobile').click();
    const phone = page.getByLabel('Mobile number');
    await phone.fill('12345');
    await phone.blur();
    await page.getByText('Enter a valid 10-digit mobile number.').waitFor();
    assert.ok(await button('Send code').isDisabled());
    await phone.fill('91234 56789');
    await shot('phone');
    await button('Send code').click();
    await page.getByText('Sent to +91 91XXX XX789.').waitFor();
    await page.getByText(/Resend code in 0:(29|30)/).waitFor();
    const code = (await inbox()).match(/\b(\d{6})\b/)[1];
    await button('Close inbox').click();
    const wrong = code === '000000' ? '111111' : '000000';
    await page.getByLabel('6-digit code').fill(wrong);
    await page.getByText('Incorrect code. 4 attempts left.').waitFor();
    await shot('otp');
    await page.getByLabel('6-digit code').fill(code);
    await page.getByRole('heading', { name: 'Welcome to Bitezy!' }).waitFor();
    await page.getByLabel('Your name').fill('Rahul');
    await button('Create account').click();
    await page.getByText('Accept the Terms and Privacy Policy to create your account.').waitFor();
    await page.getByLabel(/I agree to the/).check();
    assert.equal(await page.getByLabel(/Send me offers/).isChecked(), false);
    await shot('profile');
    await button('Create account').click();
    await page.getByRole('heading', { name: 'Hi, Rahul' }).waitFor();
  });

  test(`OTP lock after 5 wrong codes at ${width}px`, async t => {
    const { page, button } = await open(t, width, height);
    await button('Continue with mobile').click();
    await page.getByLabel('Mobile number').fill('9988776655');
    await button('Send code').click();
    for (let i = 0; i < 5; i++) {
      await page.getByLabel('6-digit code').fill('999999'.slice(0, 5) + String(i)); // the real code is random; 1 in 200,000 chance of a hit
      await page.locator('.alert:not([hidden])').waitFor();
    }
    await page.getByText('Too many incorrect codes. Try again in 15 minutes, or sign in with email.').waitFor();
    await button('Sign in with email instead').click();
    await page.getByRole('heading', { name: 'Sign in with email' }).waitFor();
  });

  test(`email sign-in, forgot and reset at ${width}px`, async t => {
    const { page, button, shot, inbox } = await open(t, width, height);
    await button('Continue with email').click();
    await page.getByLabel('Email address').fill('riya@example.com');
    await page.getByLabel('Password', { exact: true }).fill('wrong-password');
    await button('Show password').click();
    assert.equal(await page.getByLabel('Password', { exact: true }).getAttribute('type'), 'text');
    await button('Sign in').click();
    await page.getByText('Email or password is incorrect.').waitFor();
    await shot('email');
    await button('Forgot password?').click();
    await page.getByLabel('Email address').fill('riya@example.com');
    await button('Send reset link').click();
    await page.getByText(/If an account exists for this email/).waitFor();
    await inbox();
    await button('Choose a new password').click();
    await page.getByLabel('New password').fill('password');
    await button('Save password').click();
    await page.getByText('This password is too common. Choose another.').waitFor();
    await page.getByLabel('New password').fill('masala-dosa-2026');
    await shot('reset');
    await button('Save password').click();
    await page.getByText('Password changed. Your other devices were signed out.').waitFor();
    await page.getByRole('heading', { name: 'Hi, Riya' }).waitFor();
  });

  test(`email create account and verify at ${width}px`, async t => {
    const { page, button, inbox } = await open(t, width, height);
    await button('Continue with email').click();
    await page.getByRole('tab', { name: 'Create account' }).click();
    await page.getByLabel('Your name').fill('Kanishk Kumar');
    await page.getByLabel('Email address').fill('kanishk@example.com');
    await page.getByLabel('Password', { exact: true }).fill('short');
    await page.getByLabel(/I agree to the/).check();
    await button('Create account').click();
    await page.getByText('Use at least 8 characters.').waitFor();
    await page.getByLabel('Password', { exact: true }).fill('paneer-tikka-99');
    await button('Create account').click();
    await page.getByRole('heading', { name: 'Check your inbox' }).waitFor();
    await inbox();
    await button('Verify email').click();
    await page.getByText('Email verified. Welcome to Bitezy!').waitFor();
    await page.getByRole('heading', { name: 'Hi, Kanishk' }).waitFor();
  });
}
