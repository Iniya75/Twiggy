import { test, expect } from '@playwright/test';

async function addGuestAddress(page: import('@playwright/test').Page) {
  await expect(page.getByRole('heading', { name: 'Where should we deliver?' })).toBeVisible();
  await page.getByLabel('Full name').fill('Twiggy Test');
  await page.getByLabel('Mobile number').fill('9876543210');
  await page.getByLabel('House / flat').fill('12A');
  await page.getByLabel('Street / building').fill('Test Street');
  await page.getByLabel('Area / locality').fill('Indiranagar');
  await page.getByLabel('PIN code').fill('560038');
  await page.getByRole('button', { name: 'Save address and continue' }).click();
  await expect(page.locator('.address-overlay')).toBeHidden();
}

test('sign up, add a safe dish, update cart, place and cancel an order', async ({ page }) => {
  const email = `e2e-${Date.now()}@example.test`;
  await page.goto('/');
  const restaurantImage = page.locator('.restaurant-photo img').first();
  await addGuestAddress(page);
  await expect(restaurantImage).toHaveAttribute('src', /\/images\/foods\//);
  await expect.poll(() => restaurantImage.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
  await page.locator('.restaurant').first().click();
  await expect(page.locator('.menu-modal')).toBeVisible();
  await expect(page.locator('.menu-dish-photo img').first()).toHaveAttribute('src', /\/images\/foods\//);
  await page.locator('.dish-row .add').first().click();
  await page.locator('.switch-auth button').click();
  await page.getByLabel('Your name').fill('Twiggy E2E');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill('Twiggy-test-123');
  await page.getByRole('button', { name: 'Create your account' }).click();
  await expect(page.locator('.auth-modal')).toBeHidden();
  await page.locator('.dish-row .add').first().click();
  await page.locator('.menu-modal .close').click();
  await page.getByRole('button', { name: 'Open cart' }).click();
  await expect(page.locator('.bag-row')).toHaveCount(1);
  await page.getByRole('button', { name: 'Increase quantity' }).click();
  await expect(page.locator('.quantity-control span')).toHaveText('2');
  await page.getByRole('button', { name: /Review order/ }).click();
  await expect(page.locator('.checkout-modal')).toBeVisible();
  await page.getByRole('button', { name: 'Cash on Delivery' }).click();
  await page.getByRole('button', { name: 'Preview order' }).click();
  await page.getByRole('button', { name: 'Confirm order' }).click();
  await expect(page.getByText('PLACED', { exact: true })).toBeVisible({ timeout: 15_000 });
  await page.getByRole('button', { name: 'Cancel order' }).click();
  await page.getByRole('button', { name: 'Yes, cancel' }).click();
  await expect(page.getByText('Cancelled', { exact: true })).toBeVisible({ timeout: 10_000 });
});

test('a new account can sign out and sign back in', async ({ page }) => {
  const email = `signin-${Date.now()}@example.test`;
  const password = 'Twiggy-test-456';
  await page.goto('/');
  await addGuestAddress(page);
  await page.getByRole('button', { name: /^Sign in/ }).click();
  await page.locator('.switch-auth button').click();
  await page.getByLabel('Your name').fill('Twiggy Sign In');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Create your account' }).click();
  await expect(page.locator('.auth-modal')).toBeHidden();
  await page.locator('.top-actions .avatar').click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.getByRole('button', { name: /^Sign in/ }).click();
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.locator('.auth-modal button.primary').click();
  await expect(page.locator('.auth-modal')).toBeHidden();
});

test('home, restaurant, menu, orders, cart, offers and profile controls navigate', async ({ page }) => {
  await page.goto('/');
  await addGuestAddress(page);
  await page.getByRole('button', { name: 'Restaurants', exact: true }).click();
  await expect(page.locator('#restaurants-section')).toBeVisible();
  await page.getByRole('button', { name: 'Menu', exact: true }).click();
  await expect(page.locator('#featured-dishes')).toBeVisible();
  await page.getByRole('button', { name: 'Offers', exact: true }).click();
  await expect(page.getByRole('heading', { name: /^Offers for/ })).toBeVisible();
  await page.getByRole('button', { name: 'Orders', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Your orders' })).toBeVisible();
  await page.getByRole('button', { name: /^Open cart/ }).click();
  await expect(page.getByRole('heading', { name: 'Your cart' })).toBeVisible();
  await page.getByRole('button', { name: 'Home', exact: true }).click();
  await expect(page.getByRole('heading', { name: /Good Food/ })).toBeVisible();
  await page.getByRole('button', { name: /^Sign in/ }).click();
  await expect(page.locator('.auth-modal')).toBeVisible();
  await page.locator('.auth-close').click();
  await expect(page.locator('.auth-modal')).toBeHidden();
});

