import { test, expect } from '@playwright/test';

test('voice transcript uses the Genie stream once and spoken replies can be stopped', async ({ page }) => {
  const requests: Array<{ message: string; language: string }> = [];
  await page.addInitScript(() => {
    class MockRecognition {
      lang = '';
      interimResults = false;
      continuous = false;
      onresult: ((event: any) => void) | null = null;
      onerror: ((event: any) => void) | null = null;
      onend: (() => void) | null = null;
      start() { (window as any).__recognition = this; }
      stop() { this.onend?.(); }
    }
    (window as any).SpeechRecognition = MockRecognition;
    (window as any).__spoken = [];
    (window as any).SpeechSynthesisUtterance = class {
      text: string; lang = ''; voice: any; onend: (() => void) | null = null; onerror: (() => void) | null = null;
      constructor(text: string) { this.text = text; }
    };
    Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: {
      getVoices: () => [],
      speak: (utterance: any) => { (window as any).__spoken.push(utterance); },
      cancel: () => {},
    } });
  });

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Where should we deliver?' })).toBeVisible();
  await page.getByLabel('Full name').fill('Genie Voice QA');
  await page.getByLabel('Mobile number').fill('9876543210');
  await page.getByLabel('House / flat').fill('12A');
  await page.getByLabel('Street / building').fill('Test Street');
  await page.getByLabel('Area / locality').fill('Indiranagar');
  await page.getByLabel('PIN code').fill('560038');
  await page.getByRole('button', { name: 'Save address and continue' }).click();
  const auth = await page.request.post('/api/auth/signup', { data: {
    name: 'Genie Voice QA', email: `genie-voice-${Date.now()}@example.test`, password: 'Voice-test-123',
    city: 'Bengaluru', diet: 'veg', allergens: [], budget: null,
  } });
  expect(auth.ok()).toBeTruthy();
  const account = await auth.json();
  await page.evaluate(({ token, user }) => {
    localStorage.setItem('tg_token', token);
    localStorage.setItem('tg_user', JSON.stringify(user));
    localStorage.setItem('tg_language', 'hi-Latn-IN');
  }, account);
  await page.reload();

  await page.route('**/api/genie/chat/stream', async route => {
    requests.push(route.request().postDataJSON());
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body:
      'event: conversation\ndata: {"conversation_id":"voice-conversation"}\n\n' +
      'event: done\ndata: {"response":"Theek hai, do chicken biryani add kar diye."}\n\n' });
  });

  await page.getByRole('button', { name: /Ask Genie/ }).click();
  await page.getByRole('button', { name: 'Enable Genie voice replies' }).click();
  await page.getByRole('button', { name: 'Start voice input' }).click();
  await expect.poll(() => page.evaluate(() => Boolean((window as any).__recognition))).toBeTruthy();
  await page.evaluate(() => {
    const recognition = (window as any).__recognition;
    const results: any = [{ 0: { transcript: 'Bhai mujhe ek chicken biryani chahiye' }, isFinal: true }];
    results.item = (index: number) => results[index];
    const event = { resultIndex: 0, results };
    recognition.onresult(event);
    recognition.onresult(event);
    recognition.onend?.();
  });

  await expect.poll(() => requests.length).toBe(1);
  expect(requests[0].message).toBe('Bhai mujhe ek chicken biryani chahiye');
  expect(requests[0].language).toBe('hi-Latn-IN');
  await expect(page.getByText('Theek hai, do chicken biryani add kar diye.')).toBeVisible();
  await expect.poll(() => page.evaluate(() => (window as any).__spoken.length)).toBe(1);
  await expect(page.getByText('Genie is speaking…')).toBeVisible();
  await page.getByRole('button', { name: 'Stop speech playback' }).click();
  await expect(page.getByText('Genie is speaking…')).toBeHidden();
});
