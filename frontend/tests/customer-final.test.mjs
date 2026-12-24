// Last customer pieces in the browser: nutrition filters, delivery time, deliver-to switcher, help during an order,
// and the gift recipient's tracking page. Needs TRACK_TOKEN_SCRIPT (prints the newest tracking token) and a throwaway database.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { chromium } from 'playwright';

test('customer finishing touches', async t => {
  const url = process.env.APP_URL || 'http://127.0.0.1:3000/';
  assert.ok(process.env.TRACK_TOKEN_SCRIPT, 'set TRACK_TOKEN_SCRIPT');
  const browser = await chromium.launch({ channel: 'chrome' });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.setDefaultTimeout(8000);
  const button = name => page.getByRole('button', { name, exact: true });

  await page.goto(url);
  await page.getByLabel('Mobile number').fill(String(randomInt(7000000000, 8000000000)));
  await page.getByLabel(/I agree to the/).check();
  await button('Continue').click();
  await page.getByLabel('6-digit code').waitFor();
  await button('Demo inbox').click();
  const code = (await page.locator('.messages li').first().innerText()).match(/\b\d{6}\b/)[0];
  await button('Close inbox').click();
  await page.getByLabel('6-digit code').fill(code);
  await page.getByLabel('Your name').fill('Final Test');
  await button('Save name').click();
  await page.getByText('Add a delivery address at checkout').waitFor();

  // Nutrition filters.
  await button('Under 500 kcal').click();
  await page.getByText('Masala Dosa').waitFor();
  assert.equal(await page.getByText('Paneer Tikka Pizza').count(), 0);
  await button('Under 500 kcal').click();
  await button('Masala Dosa').click();
  await page.getByText(/About 390 kcal/).waitFor();
  await page.getByRole('button', { name: 'Close meal details' }).click();

  // Gift order with hidden prices; arrival estimate at checkout and on the order page; help while it's on its way.
  await button('Add Paneer Tikka Pizza').click();
  await button('Cart 1').click();
  await button('Checkout').click();
  await page.getByLabel('House, building and street').fill('Flat 7, Lake Homes, Powai');
  await button('Save address').click();
  await page.getByText(/Arrives in about \d+–\d+ minutes/).waitFor();
  await page.getByLabel('Yes, someone else will receive it').check();
  await page.getByLabel('Their name').fill('Dadi');
  await page.getByLabel(/Their mobile number/).fill('98765 12345');
  await page.getByLabel('Hide prices from them').check();
  await page.getByRole('button', { name: /^Place order/ }).click();
  await page.getByRole('heading', { name: /^BZ-/ }).waitFor();
  await page.getByText(/^Expected /).waitFor();
  await page.getByLabel('What went wrong?').selectOption({ label: 'Very late' });
  await page.getByLabel('Tell us more').fill('Please check where my order is.');
  await button('Send report').click();
  await page.getByText(/is with our team/).waitFor();

  // Deliver-to bar with the time estimate.
  await button('Your orders').click();
  await button('Back to menu').click();
  await page.getByLabel('Deliver to').waitFor();
  await page.locator('.eta').getByText(/\d+–\d+ min/).waitFor();

  // The recipient opens their tracking link: no sign-in, no prices.
  const token = execSync(process.env.TRACK_TOKEN_SCRIPT).toString().trim();
  const guest = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await guest.goto(new URL('/track/' + token, url).toString());
  await guest.getByRole('heading', { name: /Food for Dadi/ }).waitFor();
  await guest.getByText("It's a gift, so prices aren't shown.").waitFor();
  assert.equal(await guest.getByText(/₹/).count(), 0);
});
