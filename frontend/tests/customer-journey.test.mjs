// Full customer journey against a disposable database: guest cart → mobile sign-in → checkout → track → cancel → account.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { randomInt } from 'node:crypto';

for (const width of [390, 1280]) test('customer journey at ' + width, async t => {
  const url = process.env.APP_URL || 'http://127.0.0.1:3000/';
  assert.equal(new URL(url).hostname, '127.0.0.1');
  const browser = await chromium.launch({ channel: 'chrome' });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width, height: 860 }, acceptDownloads: true });
  page.setDefaultTimeout(8000);
  page.on('dialog', d => d.accept());   // the "are you sure?" confirmations
  const button = name => page.getByRole('button', { name, exact: true });

  // 1. A guest builds a cart.
  await page.goto(url);
  await button('Explore as guest').click();
  await button('Margherita Pizza').click();
  const sheet = page.getByRole('dialog', { name: 'Margherita Pizza' });
  await sheet.getByLabel('Medium 10 inch').check();
  await sheet.getByRole('button', { name: /^Add to cart/ }).click();
  await button('Cart 1').click();
  await button('Sign in to order').click();

  // 2. Mobile sign-in with the demo inbox; the guest cart comes along.
  await page.getByLabel('Mobile number').fill(String(randomInt(7000000000, 8000000000)));
  await page.getByLabel(/I agree to the/).check();
  await button('Continue').click();
  await page.getByLabel('6-digit code').waitFor();
  await button('Demo inbox').click();
  const code = (await page.locator('.messages li').first().innerText()).match(/\b\d{6}\b/)[0];
  await button('Close inbox').click();
  await page.getByLabel('6-digit code').fill(code);
  await page.getByLabel('Your name').fill('Asha Test');
  await button('Save name').click();
  await button('Cart 1').click();
  await page.getByText('1 × Margherita Pizza').waitFor();

  // 3. Checkout: first address, then place a cash order.
  await button('Checkout').click();
  await page.getByLabel('House, building and street').fill('Flat 4, Lake Homes, Powai');
  await button('Save address').click();
  const place = page.getByRole('button', { name: /^Place order · ₹/ });
  await place.waitFor();
  await page.getByRole('radio', { name: '₹20' }).click();
  await page.getByText('Tip', { exact: true }).waitFor();
  await page.getByLabel('No cutlery, please').check();
  assert.equal(await page.evaluate(() => document.body.scrollWidth), width);
  await place.click();

  // 4. Order page: timeline, then cancel before the kitchen accepts.
  await page.getByRole('heading', { name: /^BZ-/ }).waitFor();
  await page.locator('.timeline li.done', { hasText: 'Order placed' }).waitFor();
  await button('Cart 0').waitFor();
  await button('Cancel order').click();
  await page.getByText('Order cancelled.').waitFor();
  await page.getByText(/Cancelled\./).waitFor();

  // 5. Orders list and account.
  await button('Your orders').click();
  await page.getByRole('heading', { name: 'Past orders' }).waitFor();
  await page.locator('.pill.cancelled').first().waitFor();
  await page.getByRole('button', { name: 'Account' }).click();
  await page.getByText('Flat 4, Lake Homes, Powai').waitFor();
  await page.getByText('Order placed').first().waitFor();          // in Updates
  const download = page.waitForEvent('download');
  await button('Download my data').click();
  assert.equal((await download).suggestedFilename(), 'bitezy-my-data.json');
  await button('Delete my account').click();
  await page.getByText(/Deletion requested/).first().waitFor();
});
