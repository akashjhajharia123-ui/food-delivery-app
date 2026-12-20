import {test} from "node:test";
import assert from "node:assert/strict";
import {chromium} from "playwright";

// Use only the disposable account and ready order prepared by the integration fixture.
test("approved partner can pause offers, claim one order and go offline", async t => {
  const url = "http://127.0.0.1:3002";
  const {PARTNER_TEST_EMAIL, PARTNER_TEST_PASSWORD, CHROMIUM_PATH} = process.env;
  assert.ok(PARTNER_TEST_EMAIL && PARTNER_TEST_PASSWORD, "Run the disposable test fixture first.");
  const browser = await chromium.launch({executablePath: CHROMIUM_PATH});
  t.after(()=>browser.close());
  const context = await browser.newContext({viewport:{width:360,height:780},
    permissions:["geolocation"], geolocation:{latitude:19.12,longitude:72.92}});
  const page = await context.newPage();
  page.setDefaultTimeout(6500);
  const button = name => page.getByRole("button",{name, exact:true});
  page.on("pageerror", e=>console.error(e.message));
  page.on("response", r=>{if (r.status()>=400) console.log(r.status(), r.url())});
  await page.goto(url);
  await page.getByLabel("Email").fill(PARTNER_TEST_EMAIL);
  await page.getByLabel("Password").fill(PARTNER_TEST_PASSWORD);
  await button("Sign in").click();
  await button("Go online").click();
  await button("Accept order").waitFor();
  assert.ok(!((await page.locator("body").innerText()).includes("SECRET")));
  await page.getByRole("switch").click();
  await page.getByText("Paused",{exact:true}).waitFor();
  assert.equal(await button("Accept order").count(),0);
  await page.getByRole("switch").click();
  await button("Accept order").click();
  await page.getByText("Reserved for pickup").waitFor();
  await button("Go offline").click();
  await button("Go online").waitFor();
  await page.getByText("Reserved for pickup").waitFor();
  await page.getByLabel("Theme").selectOption("dark");
  await page.reload();
  await page.getByText("Reserved for pickup").waitFor();
  assert.equal(await page.getByLabel("Theme").inputValue(),"dark");
  for (const width of [320,390,1024]) {
    await page.setViewportSize({width,height:800});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
  }
  await context.setOffline(true);
  await page.getByText(/No internet\. Showing/).waitFor();
  assert.ok(await button("Go online").isDisabled());
  await context.setOffline(false);
  await page.getByText("Release order",{exact:true}).click();
  await page.getByLabel("Reason for release").fill("Vehicle breakdown");
  await button("Confirm release").click();
  await page.getByText("Available orders",{exact:true}).waitFor();
  await button("Sign out").click();
  await button("Sign in").waitFor();
});
