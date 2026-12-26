import { test, expect } from '@playwright/test';

async function addGuestAddress(page: import('@playwright/test').Page, city = 'Bengaluru') {
  await expect(page.getByRole('heading', { name: 'Where should we deliver?' })).toBeVisible();
  await page.getByLabel('Full name').fill('Twiggy Test');
  await page.getByLabel('Mobile number').fill('9876543210');
  await page.getByLabel('House / flat').fill('12A');
  await page.getByLabel('Street / building').fill('Test Street');
  await page.getByLabel('Area / locality').fill('Indiranagar');
  if (city !== 'Bengaluru') await page.getByLabel('City').selectOption(city);
  await page.getByLabel('PIN code').fill('560038');
  await page.getByRole('button', { name: 'Save address and continue' }).click();
  await expect(page.locator('.address-overlay')).toBeHidden();
}

test('sign up, add a safe dish, update cart, place and cancel an order', async ({ page }) => {
  const email = `e2e-${Date.now()}@example.test`;
  await page.goto('/');
  const restaurantImage = page.locator('.restaurant-photo img').first();
  await addGuestAddress(page);
  await expect(restaurantImage).toHaveAttribute('src', /\/images\/restaurants\/bengaluru\//);
  await expect.poll(() => restaurantImage.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  await expect(page.locator('.restaurant-photo .record-id').first()).toContainText(/Restaurant ID R\d+/);
  await page.locator('.restaurant:not(:has(.closed))').first().click();
  await expect(page.locator('.menu-modal')).toBeVisible();
  const firstDishPhoto = page.locator('.menu-dish-photo img').first();
  await expect(firstDishPhoto).toHaveAttribute('src', /\/images\/(dishes|foods)\//);
  await expect.poll(() => firstDishPhoto.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  await expect(page.locator('.menu-dish-photo .record-id').first()).toContainText(/Dish ID D\d+/);
  const safeDishRow = page.locator('.dish-row').filter({ has: page.locator('.veg-dot[data-type="veg"]') }).first();
  await safeDishRow.locator('button[aria-label^="Add "]').click();
  await page.locator('.switch-auth button').click();
  await page.getByLabel('Your name').fill('Twiggy E2E');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill('Twiggy-test-123');
  await page.getByRole('button', { name: 'Create your account' }).click();
  await expect(page.locator('.auth-modal')).toBeHidden();
  const addResponse = page.waitForResponse(response => response.url().includes('/api/cart/items') && response.request().method() === 'POST');
  await safeDishRow.locator('button[aria-label^="Add "]').click();
  expect((await addResponse).status()).toBe(200);
  await page.locator('.menu-modal .close').click();
  await page.getByRole('button', { name: 'Open cart' }).click();
  await expect(page.locator('.bag-row')).toHaveCount(1);
  await page.getByRole('button', { name: 'Increase quantity' }).click();
  await expect(page.locator('.quantity-control span')).toHaveText('2');
  await page.getByRole('button', { name: /Review order/ }).click();
  await expect(page.locator('.checkout-modal')).toBeVisible();
  await page.getByRole('button', { name: 'Cash on Delivery' }).click();
  await page.getByRole('button', { name: 'Preview order' }).click();
  await expect(page.locator('.approval-card')).toContainText('Waiting for your approval');
  await page.getByRole('button', { name: 'Reject' }).click();
  await expect(page.locator('.checkout-modal')).toBeHidden();
  await expect(page.locator('.bag-row')).toHaveCount(1);
  await page.getByRole('button', { name: /Review order/ }).click();
  await page.getByRole('button', { name: 'Cash on Delivery' }).click();
  await page.getByRole('button', { name: 'Preview order' }).click();
  await page.getByRole('button', { name: 'Approve' }).click();
  await expect(page.getByText('PLACED', { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('.tracking-card')).toBeVisible();
  await expect(page.locator('.tracking-card')).toContainText('Demo delivery partner');
  await expect(page.locator('.tracking-card')).toContainText(/Approximate city-level ETA|Simulated ETA/);
  await expect(page.locator('.sim-marker[aria-label="Simulated delivery partner moving along route"]')).toBeVisible();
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

test('liked dishes sync to the signed-in wishlist and can be removed', async ({ page }) => {
  const email = `wishlist-${Date.now()}@example.test`;
  await page.goto('/');
  await addGuestAddress(page);
  await page.getByRole('button', { name: /^Sign in/ }).click();
  await page.locator('.switch-auth button').click();
  await page.getByLabel('Your name').fill('Twiggy Wishlist');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill('Wishlist-test-123');
  await page.getByRole('button', { name: 'Create your account' }).click();
  await expect(page.locator('.auth-modal')).toBeHidden();

  const card = page.locator('.dataset-dish-card').first();
  await expect(card).toBeVisible();
  const dishName = await card.locator('.dataset-dish-info b').textContent();
  const saveResponse = page.waitForResponse(response => response.url().includes('/api/wishlist/dishes/') && response.request().method() === 'PUT');
  await card.getByRole('button', { name: /Add .* to favourites/ }).click();
  expect((await saveResponse).status()).toBe(200);
  await page.getByRole('button', { name: 'Likes' }).click();
  const savedDish = page.locator('.wishlist-card').filter({ hasText: dishName || '' });
  await expect(savedDish).toBeVisible();
  const removeResponse = page.waitForResponse(response => response.url().includes('/api/wishlist/dishes/') && response.request().method() === 'DELETE');
  await savedDish.getByRole('button', { name: /Remove .* from wishlist/ }).click();
  expect((await removeResponse).status()).toBe(200);
  await expect(page.getByText('Your wishlist is empty.')).toBeVisible();
  const backButton = page.getByRole('button', { name: /Back to browsing/ });
  await expect(backButton).toBeVisible();
  await expect(backButton).toHaveCSS('color', 'rgb(23, 29, 24)');
  await expect(page.locator('#wishlist-title')).toHaveCSS('color', 'rgb(23, 29, 24)');
  await backButton.click();
  await expect(page.locator('.wishlist-overlay')).toBeHidden();
});

test('Genie approval card submits an explicit order decision in the same conversation', async ({ page }) => {
  const email = `genie-approval-${Date.now()}@example.test`;
  const requests: Array<{ message: string; conversation_id: string }> = [];
  const preview = {
    items: [{ id: 'D0001', name: 'Masala Dosa', quantity: 1, line_total: 120 }],
    subtotal: 120,
    delivery_fee: 30,
    tax: 6,
    total: 156,
    payment_method: 'COD',
  };
  await page.goto('/');
  await addGuestAddress(page);
  await page.getByRole('button', { name: /^Sign in/ }).click();
  await page.locator('.switch-auth button').click();
  await page.getByLabel('Your name').fill('Genie Approval');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill('Approval-test-123');
  await page.getByRole('button', { name: 'Create your account' }).click();
  await expect(page.locator('.auth-modal')).toBeHidden();

  await page.route('**/api/genie/chat/stream', async route => {
    const request = route.request().postDataJSON();
    requests.push({ message: request.message, conversation_id: request.conversation_id });
    const approval = requests.length === 1
      ? { status: 'WAITING_FOR_APPROVAL', payment_method: 'COD', preview }
      : { status: 'ORDER_CONFIRMED', payment_method: 'COD', preview, order_id: 'O-E2E-APPROVED' };
    const body = [
      `event: conversation\ndata: ${JSON.stringify({ conversation_id: 'genie-approval-conversation' })}`,
      `event: token\ndata: ${JSON.stringify({ text: requests.length === 1 ? 'Review ' : 'Order ' })}`,
      `event: token\ndata: ${JSON.stringify({ text: requests.length === 1 ? 'this verified ' : 'placed.' })}`,
      `event: token\ndata: ${JSON.stringify({ text: requests.length === 1 ? 'total.' : '' })}`,
      `event: done\ndata: ${JSON.stringify({ conversation_id: 'genie-approval-conversation', response: requests.length === 1 ? 'Review this verified total.' : 'Order placed.', approval })}`,
      '',
    ].join('\n\n');
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body });
  });
  await page.getByRole('button', { name: /Ask Genie/ }).click();
  await page.getByLabel('Message Genie').fill('Review my order');
  await page.getByRole('button', { name: 'Send message' }).click();
  await expect(page.locator('.approval-card')).toContainText('₹156');
  await page.locator('.approval-card').getByRole('button', { name: 'Approve' }).click();
  await expect(page.locator('.approval-card')).toContainText('Order confirmed');
  expect(requests.map(request => request.message)).toEqual(['Review my order', 'Yes, place the order.']);
  expect(requests[1].conversation_id).toBe('genie-approval-conversation');
});

test('a saved invalid token is cleared so public dish browsing recovers', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('tg_token', 'stale-token');
    localStorage.setItem('tg_user', JSON.stringify({
      id: 'stale-user', email: 'stale@example.test', name: 'Stale User',
      city: 'Bengaluru', diet: 'veg', allergens: [], budget: null,
    }));
  });
  const responses: Array<{ path: string; status: number }> = [];
  page.on('response', response => {
    if (response.url().includes('/api/')) {
      responses.push({ path: new URL(response.url()).pathname, status: response.status() });
    }
  });
  await page.goto('/');
  await expect(page.getByRole('button', { name: /^Sign in/ })).toBeVisible();
  await expect.poll(() => page.locator('.dataset-dish-card').count()).toBeGreaterThan(0);
  await expect.poll(() => page.evaluate(() => localStorage.getItem('tg_token'))).toBeNull();
  await expect.poll(() => responses.some(response => response.path === '/api/cart' && response.status === 401)).toBe(true);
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

test('city-specific dish image paths are returned and served by the frontend', async ({ page }) => {
  await page.goto('/');
  await addGuestAddress(page);
  const dishResponse = await page.request.get('/api/dishes/D0011');
  expect(dishResponse.ok()).toBe(true);
  const dish = await dishResponse.json();
  expect(dish.image_path).toBe('/images/dishes/bengaluru/D0011_Idli_Sambar_Combo.png');
  const imageResponse = await page.request.get(dish.image_path);
  expect(imageResponse.ok()).toBe(true);
  expect(imageResponse.headers()['content-type']).toContain('image/png');
  await page.locator('[data-restaurant-id="R001"]').click();
  const dishImage = page.locator('.menu-dish-photo[data-dish-id="D0011"] img');
  await expect(dishImage).toHaveAttribute('src', dish.image_path);
  await expect.poll(() => dishImage.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
});

test('restaurant covers use verified city and restaurant ID mappings', async ({ page }) => {
  const examples = [
    ['Bengaluru', 'R001', '/images/restaurants/bengaluru/R001_Chaat_Hub_1.png'],
    ['Mumbai', 'R002', '/images/restaurants/mumbai/R002_Dosa_Express_2.png'],
    ['Chennai', 'R006', '/images/restaurants/chennai/R006_Sweet_House_6.png'],
  ];
  for (const [city, restaurantId, expectedImage] of examples) {
    await page.goto('/');
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    await addGuestAddress(page, city);
    const cover = page.locator(`.restaurant-photo[data-restaurant-id="${restaurantId}"]`);
    const restaurant = await (await page.request.get(`/api/restaurants/${restaurantId}`)).json();
    expect(restaurant.city).toBe(city);
    const image = cover.locator('img');
    await expect(image).toHaveAttribute('src', expectedImage);
    await expect.poll(() => image.evaluate((element: HTMLImageElement) => element.naturalWidth)).toBeGreaterThan(0);
  }
});

test('supplemental Mumbai archive fills the previously missing restaurant image', async ({ page }) => {
  await page.goto('/');
  await addGuestAddress(page, 'Mumbai');
  const restaurant = page.locator('.restaurant-photo[data-restaurant-id="R014"]');
  await expect(restaurant).toBeVisible();
  const image = restaurant.locator('img');
  await expect(image).toHaveAttribute('src', '/images/restaurants/mumbai/R014_Urban_Kitchen_14.jpg');
  await expect.poll(() => image.evaluate((element: HTMLImageElement) => element.naturalWidth)).toBeGreaterThan(0);
});

test('category selection filters dishes and restaurants and survives a delivery-city change', async ({ page }) => {
  await page.goto('/');
  await addGuestAddress(page);

  const restaurantResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === '/api/restaurants' &&
      url.searchParams.get('city') === 'Bengaluru' &&
      url.searchParams.get('category') === 'Chinese';
  });
  const dishResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === '/api/dishes' &&
      url.searchParams.get('city') === 'Bengaluru' &&
      url.searchParams.get('category') === 'Chinese';
  });
  await page.getByRole('button', { name: 'Chinese', exact: true }).click();
  const [restaurantsReply, dishesReply] = await Promise.all([restaurantResponse, dishResponse]);
  const restaurants = await restaurantsReply.json();
  const dishes = await dishesReply.json();
  expect(restaurants.length).toBeGreaterThan(0);
  expect(restaurants.every((restaurant: { city: string }) => restaurant.city === 'Bengaluru')).toBe(true);
  expect(dishes.total).toBeGreaterThan(0);
  expect(dishes.items.every((dish: { city: string }) => dish.city === 'Bengaluru')).toBe(true);
  await expect(page.locator('.restaurant-result-count')).toContainText('Chinese restaurants in Bengaluru');
  await expect(page.locator('.dataset-dish-card')).toHaveCount(dishes.items.length);

  await page.getByRole('button', { name: 'Change delivery address' }).click();
  await page.locator('.address-edit').click();
  await page.getByLabel('City').selectOption('Chennai');
  const chennaiRestaurants = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === '/api/restaurants' &&
      url.searchParams.get('city') === 'Chennai' &&
      url.searchParams.get('category') === 'Chinese';
  });
  const chennaiDishes = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === '/api/dishes' &&
      url.searchParams.get('city') === 'Chennai' &&
      url.searchParams.get('category') === 'Chinese';
  });
  await page.getByRole('button', { name: 'Save address and continue' }).click();
  const [chennaiRestaurantsReply, chennaiDishesReply] = await Promise.all([chennaiRestaurants, chennaiDishes]);
  const chennaiRestaurantRows = await chennaiRestaurantsReply.json();
  const chennaiDishRows = await chennaiDishesReply.json();
  expect(chennaiRestaurantRows.length).toBeGreaterThan(0);
  expect(chennaiRestaurantRows.every((restaurant: { city: string }) => restaurant.city === 'Chennai')).toBe(true);
  expect(chennaiDishRows.total).toBeGreaterThan(0);
  expect(chennaiDishRows.items.every((dish: { city: string }) => dish.city === 'Chennai')).toBe(true);
  await expect(page.locator('.address-location')).toContainText('Chennai');
  await expect(page.locator('.chip.selected')).toHaveText('Chinese');
  await expect(page.locator('.restaurant-result-count')).toContainText('Chinese restaurants in Chennai');
});

test('Genie fallback recommends an official dish that adds to the shared cart', async ({ page }) => {
  const email = `genie-category-e2e-${Date.now()}@example.test`;
  await page.goto('/');
  await addGuestAddress(page, 'Chennai');
  await page.getByRole('button', { name: /^Sign in/ }).click();
  await page.locator('.switch-auth button').click();
  await page.getByLabel('Your name').fill('Twiggy Genie E2E');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill('Twiggy-genie-123');
  await page.getByRole('button', { name: 'Create your account' }).click();
  await expect(page.locator('.auth-modal')).toBeHidden();

  await page.getByRole('button', { name: /Ask Genie/ }).click();
  await page.getByLabel('Message Genie').fill('Find vegetarian Chinese food under ₹300');
  await page.getByRole('button', { name: 'Send message' }).click();
  const recommendation = page.locator('.genie-recommendation').first();
  await expect(recommendation).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('.bubble.assistant').last()).toContainText(/verified menu/i);
  const dishId = await recommendation.locator('[data-dish-id]').getAttribute('data-dish-id');
  expect(dishId).toMatch(/^D\d+$/);
  const dish = await (await page.request.get(`/api/dishes/${dishId}`)).json();
  await expect(recommendation).toContainText(dish.name);
  await expect(recommendation).toContainText(`₹${dish.price}`);
  const categoryRows = await (await page.request.get('/api/dishes?city=Chennai&category=Chinese&limit=60')).json();
  expect(categoryRows.items.some((row: { id: string }) => row.id === dishId)).toBe(true);
  await expect(page.locator('.chip.selected')).toHaveText('Chinese');
  await expect(page.locator('.restaurant-result-count')).toContainText('Chinese restaurants in Chennai');

  await recommendation.locator('.dataset-dish-add').click();
  await page.getByRole('button', { name: /^Open cart/ }).click();
  await expect(page.locator('.bag-row')).toContainText(dish.name);
  await expect(page.locator('.bag-row')).toContainText(`₹${dish.price} each`);
});

