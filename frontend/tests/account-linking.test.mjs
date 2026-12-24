// One account, both sign-in methods. An email customer must verify a mobile at checkout;
// a mobile customer adds an email and then signs in with it. Uses the demo inboxes only.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { randomInt, randomUUID } from 'node:crypto';
import { chromium } from 'playwright';

test('email customer verifies a mobile at checkout; mobile customer adds an email', async t => {
  const url = process.env.APP_URL || 'http://127.0.0.1:3000/';
  assert.equal(new URL(url).hostname, '127.0.0.1');
  const browser = await chromium.launch({ channel: 'chrome' });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 390, height: 860 } });
  page.setDefaultTimeout(8000);
  const button = name => page.getByRole('button', { name, exact: true });
  const phone = () => String(randomInt(7000000000, 8000000000));

  // 1. Email customer: sign up, add a meal, checkout asks for a verified mobile.
  const email = randomUUID() + '@example.com';
  await page.goto(url);
  await button('Use email instead').click();
  await page.getByRole('tab', { name: 'Create account' }).click();
  await page.getByLabel('Your name', { exact: true }).fill('Email Person');
  await page.getByLabel('Email address', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(randomUUID());
  await page.getByLabel(/I agree to the/).check();
  await button('Create account').click();
  await page.getByRole('heading', { name: 'Check your inbox' }).waitFor();
  await button('Demo inbox').click();
  await button('Verify email').click();
  await page.getByText('Email verified. Welcome to Bitezy!').waitFor();
  await button('Add Paneer Tikka Pizza').click();
  await button('Cart 1').click();
  await button('Checkout').click();
  await page.getByLabel('House, building and street').fill('Flat 2, Lake Homes, Powai');
  await button('Save address').click();
  await page.getByRole('heading', { name: 'Verify your mobile number' }).waitFor();
  assert.ok(await page.getByRole('button', { name: /^Place order/ }).isDisabled());
  await page.getByLabel('Mobile number').fill(phone());
  await button('Send code').click();
  await page.getByRole('button', { name: 'Demo inbox' }).click();
  const code = (await page.locator('.demo-msg p').first().innerText()).match(/\b\d{6}\b/)[0];
  await page.getByLabel(/Code sent to/).fill(code);
  await button('Verify').click();
  await page.getByRole('heading', { name: 'Verify your mobile number' }).waitFor({ state: 'detached' });
  await page.getByRole('button', { name: /^Place order/ }).click();
  await page.getByRole('heading', { name: /^BZ-/ }).waitFor();
  await button('Sign out').click();

  // 2. Mobile customer: add an email with a password, confirm it, then sign in with email.
  const second = randomUUID() + '@example.com';
  await page.getByLabel('Mobile number').fill(phone());
  await page.getByLabel(/I agree to the/).check();
  await button('Continue').click();
  await page.getByLabel('6-digit code').waitFor();
  await button('Demo inbox').click();
  const login = (await page.locator('.messages li').first().innerText()).match(/\b\d{6}\b/)[0];
  await button('Close inbox').click();
  await page.getByLabel('6-digit code').fill(login);
  await page.getByLabel('Your name').fill('Mobile Person');
  await button('Save name').click();
  await page.getByRole('button', { name: 'Account' }).click();
  await page.getByLabel('Email', { exact: true }).fill(second);
  await page.getByLabel('Password for email sign-in').fill('a-strong-passphrase');
  await button('Send link').click();
  await button('Open demo inbox').click();
  await button('Confirm email').click();
  await page.getByText('Email added. You can now sign in with it too.').waitFor();
  await button('Sign out').click();
  await button('Use email instead').click();
  await page.getByLabel('Email address', { exact: true }).fill(second);
  await page.getByLabel('Password', { exact: true }).fill('a-strong-passphrase');
  await button('Sign in').click();
  await page.getByRole('heading', { name: 'Hi, Mobile' }).waitFor();
});
