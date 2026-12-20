import {test} from 'node:test';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';

// Needs the frontend on :3000 and the backend with seeded sample meals.
for(const width of [390,1280]) test('meal details sheet at '+width,async t=>{
  const browser=await chromium.launch({channel:'chrome'});
  t.after(()=>browser.close());
  const p=await browser.newPage({viewport:{width,height:850}});
  p.setDefaultTimeout(5000);
  const button=name=>p.getByRole('button',{name,exact:true});
  await p.goto(process.env.APP_URL || 'http://127.0.0.1:3000/');
  await button('Explore as guest').click();
  await button('Margherita Pizza').click();
  const sheet=p.getByRole('dialog',{name:'Margherita Pizza'});
  await sheet.getByText('Tomato sauce').waitFor();
  assert.ok(await sheet.getByRole('button',{name:'Choose Size'}).isDisabled());
  await sheet.getByLabel('Medium 10 inch').check();
  await sheet.getByLabel('Cheese burst').check();
  await sheet.getByLabel('Olives').check();
  await sheet.getByLabel('Cooking instructions').fill('less oregano');
  await sheet.getByRole('button',{name:'One more'}).click();
  // (249 + 120 + 99 + 30) × 2 = ₹996
  await sheet.getByRole('button',{name:'Add to cart · ₹996'}).click();
  await button('Cart 2').waitFor();
  assert.equal(await p.evaluate(()=>document.body.scrollWidth),width);
  await button('Cart 2').click();
  const cart=p.getByRole('dialog',{name:'Your cart'});
  await cart.getByText('2 × Margherita Pizza').waitFor();
  await cart.getByText('Cheese burst, Medium 10 inch, Olives').waitFor();
  await cart.getByText('“less oregano”').waitFor();
  await cart.getByRole('button',{name:'One less'}).click();
  await cart.getByText('1 × Margherita Pizza').waitFor();
  await cart.getByRole('button',{name:'Remove'}).click();
  await cart.getByText('Your cart is empty.').waitFor();
  await button('Close cart').click();
  await p.getByRole('searchbox').fill('jamun');
  await button('Gulab Jamun (2 pcs)').click();
  const sold=p.getByRole('dialog',{name:'Gulab Jamun (2 pcs)'});
  assert.ok(await sold.getByRole('button',{name:'Sold out',exact:true}).isDisabled());
});
