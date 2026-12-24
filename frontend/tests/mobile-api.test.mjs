// Run against a disposable database only. These checks create two test customers.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { randomInt } from 'node:crypto';

for (const skip of [false, true]) {
  test(skip ? 'skip and restore session' : 'save name and restore session', async t => {
    const url = process.env.MOBILE_TEST_URL;
    assert.equal(new URL(url).hostname, '127.0.0.1');
    const browser = await chromium.launch({ channel: 'chrome' });
    t.after(() => browser.close());
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    page.setDefaultTimeout(7000);
    const button = name => page.getByRole('button', { name, exact: true });
    await page.goto(url);
    await page.getByLabel('Mobile number').fill(String(randomInt(7000000000, 8000000000)));
    await page.getByLabel(/I agree to the/).check();
    const request = page.waitForResponse(r => r.url().endsWith('/auth/otp/request') && r.request().method() === 'POST');
    await button('Continue').click();
    assert.equal((await request).status(), 200);
    await page.getByLabel('6-digit code').waitFor();
    await button('Demo inbox').click();
    const code = (await page.locator('.messages li').first().innerText()).match(/\b\d{6}\b/)[0];
    await button('Close inbox').click();
    const other = await browser.newPage();
    await other.goto(url);
    await other.getByRole('button', { name: 'Demo inbox' }).click();
    await other.getByText(/No messages yet/).waitFor({ timeout: 5000 });
    await other.close();
    await page.getByLabel('6-digit code').fill(code);
    if (skip) await button('Skip for now').click();
    else {
      await page.getByLabel('Your name').fill('Demo User');
      await button('Save name').click();
    }
    await button('Sign out').waitFor();
    await page.reload();
    await page.getByRole('heading', { name: skip ? 'You’re in!' : 'Hi, Demo' }).waitFor();
    await button('Sign out').click();
    await page.getByLabel('Mobile number').waitFor();
    await page.reload({ waitUntil: 'networkidle' });
    await page.getByLabel('Mobile number').waitFor();
  });
}
