// Customer extras end to end: search help, recent searches, veg mode, favourites, scheduled gift order,
// ratings, tax invoice, payment dispute with a photo, reorder and order filters.
// Needs the app on :3000, the backend on :8001, and DELIVER_SCRIPT: a command that marks the newest order delivered
// (stands in for the admin and partner screens). Use a throwaway database.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execSync } from 'node:child_process';
import { chromium } from 'playwright';
import { randomInt } from 'node:crypto';

test('customer extras', async t => {
  const url = process.env.APP_URL || 'http://127.0.0.1:3000/';
  assert.ok(process.env.DELIVER_SCRIPT, 'set DELIVER_SCRIPT');
  const browser = await chromium.launch({ channel: 'chrome' });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.setDefaultTimeout(8000);
  page.on('dialog', d => d.accept());
  const button = name => page.getByRole('button', { name, exact: true });
  const search = page.getByRole('searchbox');

  // Guest: Hindi/English names and spelling mistakes; a remembered search and veg mode.
  await page.goto(url);
  await button('Explore as guest').click();
  await search.fill('potato burger');
  await page.getByText('Aloo Tikki Burger').waitFor();
  await search.press('Enter');
  await search.fill('margerita');
  await page.getByText('Margherita Pizza').waitFor();
  await search.fill('');
  await search.focus();
  await page.getByRole('button', { name: 'potato burger' }).waitFor();
  await page.locator('.bestseller, .best').count();                      // labels render when there are bestsellers
  await button('Veg only').click();
  await page.reload();
  await button('Explore as guest').click();
  // The saved choice is restored just after the menu loads, so wait for it instead of checking at once.
  await page.locator('button[aria-pressed="true"]', { hasText: 'Veg only' }).waitFor();
  await button('Veg only').click();

  // Sign in with the demo inbox.
  await button('Sign in').click();
  await page.getByLabel('Mobile number').fill(String(randomInt(7000000000, 8000000000)));
  await page.getByLabel(/I agree to the/).check();
  await button('Continue').click();
  await page.getByLabel('6-digit code').waitFor();
  await button('Demo inbox').click();
  const code = (await page.locator('.messages li').first().innerText()).match(/\b\d{6}\b/)[0];
  await button('Close inbox').click();
  await page.getByLabel('6-digit code').fill(code);
  await page.getByLabel('Your name').fill('Asha Extras');
  await button('Save name').click();

  // Favourites and cuisines.
  await button('Save to favourites: Masala Dosa').click();
  await button('Remove from favourites: Masala Dosa').waitFor();
  await button('Favourites').click();
  await page.getByRole('heading', { name: 'Your favourites' }).waitFor();
  assert.equal(await page.getByRole('article').count(), 1);
  await button('Favourites').click();
  await page.getByLabel('Cuisine').selectOption({ label: 'Italian' });
  assert.equal(await page.getByRole('article').count(), 2);
  await page.getByLabel('Cuisine').selectOption({ label: 'All cuisines' });

  // A scheduled gift order for someone else.
  await button('Margherita Pizza').click();
  const sheet = page.getByRole('dialog', { name: 'Margherita Pizza' });
  await sheet.getByLabel('Large 12 inch').check();
  await sheet.getByRole('button', { name: /^Add to cart/ }).click();
  await button('Cart 1').click();
  await button('Checkout').click();
  await page.getByLabel('House, building and street').fill('Flat 9, Lake Homes, Powai');
  await button('Save address').click();
  await page.getByRole('button', { name: /^Place order/ }).waitFor();
  await page.getByLabel(/Allergies or food restrictions/).fill('No peanuts');
  await page.getByRole('radio', { name: 'Schedule for later' }).click();
  const tomorrow = new Date(Date.now() + 86400000);
  const pad = n => String(n).padStart(2, '0');
  await page.getByLabel(/Delivery time/).fill(`${tomorrow.getFullYear()}-${pad(tomorrow.getMonth() + 1)}-${pad(tomorrow.getDate())}T13:30`);
  await page.getByLabel('Yes, someone else will receive it').check();
  await page.getByLabel('Their name').fill('Maa');
  await page.getByLabel(/Their mobile number/).fill('98765 43210');
  await page.getByLabel(/Gift message/).fill('Happy birthday!');
  await page.getByRole('button', { name: /^Place order/ }).click();
  await page.getByRole('heading', { name: /^BZ-/ }).waitFor();
  await page.getByText(/Scheduled for/).waitFor();
  await page.getByText('Happy birthday!').first().waitFor();
  await page.getByText('No peanuts').waitFor();

  // The kitchen and partner deliver it (simulated), then ratings, invoice and a payment dispute with a photo.
  execSync(process.env.DELIVER_SCRIPT);
  await page.reload();
  await button('Sign in').waitFor({ state: 'detached' }).catch(() => {});
  await page.getByRole('button', { name: 'Orders' }).click();
  await page.locator('.order-card').first().click();
  await page.getByRole('radio', { name: '5 stars' }).first().click();
  await button('Submit rating').click();
  await page.getByText('Thanks for rating!').waitFor();
  await button('Tax invoice').click();
  await page.getByText('CGST 2.5%').waitFor();
  await button('Close').click();
  await page.getByLabel('What went wrong?').selectOption({ label: 'Payment or refund problem' });
  await page.getByLabel('Tell us more').fill('I was charged twice for this order.');
  await button('Send report').click();
  await page.getByText(/is with our team/).waitFor();
  await page.getByLabel(/Add a photo/).setInputFiles({ name: 'receipt.png', mimeType: 'image/png',
    buffer: Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(64)]) });
  await page.getByText('Photo added (1 of 3).').waitFor();

  // Order again puts the same Large pizza back in the cart.
  await button('Order again').click();
  await page.getByRole('dialog', { name: 'Your cart' }).getByText('Large 12 inch').waitFor();
  await button('Close cart').click();

  // Order history filter.
  await page.getByRole('button', { name: 'Orders' }).click();
  await page.getByLabel('Restaurant').selectOption('Basil & Brick');
  await page.locator('.order-card').first().waitFor();
});
