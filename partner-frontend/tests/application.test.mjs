import {test} from "node:test";
import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import {chromium} from "playwright";

test("apply, resume and submit sample ID without delivery access", async t => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  t.after(()=>browser.close());
  const page = await browser.newPage({viewport:{width:360,height:800}});
  page.setDefaultTimeout(7000);
  const email = randomUUID()+"@example.com";
  const password = randomUUID();
  const button = name=>page.getByRole("button",{name,exact:true});
  const credentials = async()=>{
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
  };
  page.on("pageerror",err=>console.error(err.message));
  await page.goto("http://127.0.0.1:3002");
  await page.getByText("Apply or resume registration").click();
  await page.getByLabel("Full name").fill("Sample Rider");
  await credentials();
  await button("Create partner account").click();
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByLabel("Date of birth").fill("2000-03-01");
  await page.getByLabel(/delivery vehicle/).selectOption("yes");
  await button("Save and continue").click();
  await page.getByLabel("Government ID").waitFor();
  await page.reload();
  await page.getByLabel("Government ID").waitFor();
  await button("Sign out").click();
  await page.getByText("Apply or resume registration").click();
  await button("Already applied? Resume").click();
  await credentials();
  await button("Resume application").click();
  await page.getByLabel("Government ID").setInputFiles({name:"fictional.pdf",
    mimeType:"application/pdf",buffer:Buffer.from("%PDF-1.4\nSample only\n%%EOF")});
  await button("Review application").click();
  await page.getByText("+919876543210").waitFor();
  await button("Submit for review").click();
  await page.getByText("Pending admin review").waitFor();
  await page.reload();
  await page.getByText("Pending admin review").waitFor();
  assert.equal(await button("Go online").count(),0);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),360);
  assert.equal(await page.evaluate(()=>localStorage.length),0);
  await button("Sign out").click();
  await button("Sign in").waitFor();
});
