import assert from 'node:assert/strict';
import { test } from 'node:test';
import { chromium } from 'playwright';

for (const [width, height] of [[1440, 900], [390, 844], [320, 680], [820, 900]]) {
  test('welcome flow at ' + width + 'px', async t => {
    const browser = await chromium.launch({ channel: 'chrome' });
    t.after(() => browser.close());
    const page = await browser.newPage({ viewport: { width, height }, reducedMotion: 'reduce' });
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('response', res => { if (!res.ok() && res.status() >= 400) errors.push(res.url()); });
    const button = name => page.getByRole('button', { name, exact: true });
    const back = () => button('Back to welcome').click();
    await page.goto('http://127.0.0.1:3000/', { waitUntil: 'networkidle' });
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await page.locator('body').evaluate(el => el.scrollWidth), width);
    if (process.env.SCREENSHOT_DIR) {
      await page.screenshot({ path: process.env.SCREENSHOT_DIR + '/welcome-' + width + '.png', fullPage: true });
    }
    await button('Next meal').click();
    await page.getByRole('heading', {name: 'Chicken Biryani'}).waitFor();
    await button('Previous meal').click();
    await button('How this demo works').click();
    await page.getByRole('dialog').waitFor();
    await page.keyboard.press('Escape');
    await button('Continue as guest').click();
    const search = page.getByRole('searchbox');
    await search.fill('burger');
    await page.getByRole('button', {name: /Classic Cheeseburger.*Bun/}).click();
    await page.getByRole('heading', {name: 'Classic Cheeseburger'}).waitFor();
    await search.fill('nothing');
    await button('Clear search').click();
    assert.equal(await search.inputValue(), '');
    await back();
    await button('Continue with email').click();
    await button('Continue with demo account').click();
    await page.getByText('Demo account · Riya').waitFor();
    await back();
    await button('Continue with mobile').click();
    await button('Send demo code').click();
    await button('Open demo inbox').click();
    const code = await page.locator('.receipt strong').innerText();
    assert.match(code, /^[1-9][0-9]{5}$/);
    await page.getByLabel('One-time code').fill('000000');
    await button('Verify demo code').click();
    await page.getByText('Check the six digits in your demo inbox.').waitFor();
    await page.getByLabel('One-time code').fill(code);
    await button('Verify demo code').click();
    await page.getByText('Demo account · Riya').waitFor();
    await back();
    assert.equal(await button('Continue as guest').isVisible(), true);
    assert.deepEqual(errors, []);
  });
}
