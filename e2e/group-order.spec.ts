import { test, expect } from '@playwright/test';

test('restaurant menu can create and share a group order that friends can join', async ({ page, browser }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Where should we deliver?' })).toBeVisible();
  await page.getByLabel('Full name').fill('Group QA');
  await page.getByLabel('Mobile number').fill('9876543210');
  await page.getByLabel('House / flat').fill('12A');
  await page.getByLabel('Street / building').fill('Test Street');
  await page.getByLabel('Area / locality').fill('Indiranagar');
  await page.getByLabel('PIN code').fill('560038');
  await page.getByRole('button', { name: 'Save address and continue' }).click();
  const registered = await page.request.post('/api/auth/signup', { data: {
    name: 'Group QA', email: `group-ui-${Date.now()}@example.test`, password: 'Group-test-123',
    city: 'Bengaluru', diet: 'veg', allergens: [], budget: null,
  } });
  const account = await registered.json();
  await page.evaluate(({ token, user }) => {
    localStorage.setItem('tg_token', token);
    localStorage.setItem('tg_user', JSON.stringify(user));
  }, account);
  await page.reload();
  await page.locator('.restaurant:not(.closed)').first().click();
  await expect(page.locator('.menu-modal')).toBeVisible();
  const createResponse = page.waitForResponse(response => response.url().includes('/api/groups') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Start Group Order' }).click();
  const created = await (await createResponse).json();
  await expect(page.getByRole('region', { name: 'Shared group order' })).toContainText('1 participant');
  await expect(page.getByRole('button', { name: 'Copy invite' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'WhatsApp' })).toBeVisible();
  const firstSafeDish = page.locator('.dish-row').filter({ has: page.locator('.veg-dot[data-type="veg"]') }).first();
  await firstSafeDish.getByRole('button', { name: /Add .* to cart/ }).click();
  await expect(page.locator('.group-items')).toContainText('Group QA');

  const friendContext = await browser.newContext();
  const friend = await friendContext.newPage();
  await friend.goto('/');
  await expect(friend.getByRole('heading', { name: 'Where should we deliver?' })).toBeVisible();
  await friend.getByLabel('Full name').fill('Group Friend');
  await friend.getByLabel('Mobile number').fill('9876543211');
  await friend.getByLabel('House / flat').fill('13B');
  await friend.getByLabel('Street / building').fill('Friend Street');
  await friend.getByLabel('Area / locality').fill('Indiranagar');
  await friend.getByLabel('PIN code').fill('560038');
  await friend.getByRole('button', { name: 'Save address and continue' }).click();
  const friendSignup = await friend.request.post('/api/auth/signup', { data: {
    name: 'Group Friend', email: `group-friend-${Date.now()}@example.test`, password: 'Group-test-456',
    city: 'Bengaluru', diet: 'veg', allergens: [], budget: null,
  } });
  const friendAccount = await friendSignup.json();
  await friend.evaluate(({ token, user }) => { localStorage.setItem('tg_token', token); localStorage.setItem('tg_user', JSON.stringify(user)); }, friendAccount);
  await friend.goto(`/?group=${encodeURIComponent(created.invite_token)}`);
  await expect(friend.getByRole('region', { name: 'Shared group order' })).toContainText('2 participants', { timeout: 10_000 });
  await friendContext.close();
});
