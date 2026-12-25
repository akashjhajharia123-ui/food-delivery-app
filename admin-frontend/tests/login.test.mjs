// Read-only browser smoke test (except normal login/logout auditing).
// Start the real API and admin frontend first, and use a local demo administrator.
import test from "node:test";
import assert from "node:assert/strict";
import { chromium } from "playwright";

test("admin sign-in, dashboard, settings, audit history and sign-out", { timeout: 90000 }, async () => {
  const email = process.env.BITEZY_ADMIN_TEST_EMAIL;
  const password = process.env.BITEZY_ADMIN_TEST_PASSWORD;
  assert.ok(email && password, "Set BITEZY_ADMIN_TEST_EMAIL and BITEZY_ADMIN_TEST_PASSWORD locally first.");
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.BITEZY_TEST_BROWSER ? { channel: process.env.BITEZY_TEST_BROWSER } : {}),
  });
  const context = await browser.newContext();
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  try {
    await page.goto(process.env.BITEZY_ADMIN_TEST_URL || "http://127.0.0.1:3001");
    await page.getByRole("heading", { name: "Admin sign in" }).waitFor();
    await page.getByLabel("Email address", { exact: true }).fill(email);
    await page.getByLabel("Password", { exact: true }).fill(password);
    const [signedIn] = await Promise.all([
      page.waitForResponse(res => new URL(res.url()).pathname.endsWith("/auth/login") && res.request().method() === "POST"),
      page.getByRole("button", { name: "Sign in", exact: true }).click(),
    ]);
    assert.equal(signedIn.status(), 200, "Admin login must succeed.");
    await page.getByRole("heading", { name: "Dashboard", exact: true }).waitFor();
    const [loadedSettings] = await Promise.all([
      page.waitForResponse(res => new URL(res.url()).pathname.endsWith("/admin/settings") && res.request().method() === "GET"),
      page.getByRole("button", { name: "Settings", exact: true }).click(),
    ]);
    assert.equal(loadedSettings.status(), 200);
    await page.getByRole("heading", { name: "Pickup location" }).waitFor();
    assert.ok(await page.getByRole("button", { name: "Save settings", exact: true }).isDisabled(),
      "No unchanged settings should be submitted.");
    const [loadedAudit] = await Promise.all([
      page.waitForResponse(res => new URL(res.url()).pathname.endsWith("/admin/portal/audit-history")),
      page.getByRole("button", { name: "Audit logs", exact: true }).click(),
    ]);
    assert.equal(loadedAudit.status(), 200);
    await page.getByRole("button", { name: "View changes", exact: true }).first().click();
    await page.getByRole("dialog").getByRole("heading", { name: "Before", exact: true }).waitFor();
    await page.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTitle("Sign out", { exact: true }).click();
    await page.getByRole("heading", { name: "Admin sign in" }).waitFor();
  } finally {
    await context.close();
    await browser.close();
  }
});
