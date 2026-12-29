// Shared pieces of the browser tests (T-032): message texts from web/messages (never typed here), the fake login,
// the engine API as the test's own eye (the login's fake token, read-only checks), and the map geometry the drag needs.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, type APIRequestContext, type BrowserContext, type Page } from '@playwright/test';

export type Lang = 'he' | 'en';
export const LANGS: readonly Lang[] = ['he', 'en'];
export const LOCALE: Record<Lang, string> = { he: 'he-IL', en: 'en-US' };   // the browser's language → the guessed country
export const COUNTRY: Record<Lang, 'IL' | 'US'> = { he: 'IL', en: 'US' };
export const PIN = '2580';
export const WRONG_PIN = '1111';
export const PHOTO = process.env.RULER_E2E_PHOTO!;
export const SMALL_PHOTO = process.env.RULER_E2E_SMALL!;   // the same kitchen at 1000 px (under the 1600 px rule)
/** T-094 r2: the same kitchen at 1700 px; the e2e engine's fake provider maps it as unfinished (deadline). */
export const UNFINISHED_PHOTO = process.env.RULER_E2E_UNFINISHED!;
/** T-095: the same kitchen at 1650 px; the e2e engine holds its automatic map while the file HOLD_FILE exists. */
export const SLOW_PHOTO = process.env.RULER_E2E_SLOW!;
export const HOLD_FILE = process.env.RULER_E2E_HOLD!;
/** The device's own time zone per language (the profile's zone stays the engine's default, Asia/Jerusalem): English
 * runs on a US clock, so its reset times must name the account's zone (T-030 item 10). */
export const DEVICE_TZ: Record<'he' | 'en', string> = { he: 'Asia/Jerusalem', en: 'America/New_York' };
export const PHOTO_W = 1800;                  // the synthetic kitchen (scripts/e2e.mjs checks its size)
export const PHOTO_H = 1200;
export const CAP = Number(process.env.RULER_E2E_CAP ?? '5');
export const USERS = JSON.parse(process.env.RULER_E2E_USERS ?? '{}') as Record<Lang, { carpenter: string; noUpload: string; second: string; multi: string; kitchen: string; openings: string; phone: string; feedback: string; hint: string; scale: string; session: string; offline: string; zoom: string; unfinished: string; waiting: string; paper: string; tapflash: string; summary: string; setup: string; sidepanels: string; notquoted: string; t137: string; t145: string; t152: string; t155: string; t160: string; t164: string }>;
export const BASE = process.env.RULER_E2E_URL!;
/** T-062: the run's pinned clock (scripts/e2e.mjs): it started at CLOCK_PIN (12:00 Israel time) at the real moment
 * CLOCK_REAL and runs on from there, for the engine (scripts/e2e_engine.py) and every browser (pinClock), so a run never
 * crosses midnight in Israel (the daily map limit's day). */
const CLOCK_PIN = Date.parse(process.env.RULER_E2E_CLOCK_PIN ?? '');
const CLOCK_REAL = Number(process.env.RULER_E2E_CLOCK_REAL ?? '');
if (!Number.isFinite(CLOCK_PIN) || !Number.isFinite(CLOCK_REAL)) throw new Error('e2e: no pinned clock (run through npm run e2e)');
/** The run's time now, on the pinned clock. */
export const runNow = () => CLOCK_PIN + (Date.now() - CLOCK_REAL);
/** The Israel date (YYYY-MM-DD) of a time. */
export const israelDay = (ms: number) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Jerusalem' }).format(ms);
/** Before a context's first page: its browser clock = the run's pinned clock (Playwright's clock, running on from there). */
export async function pinClock(target: Page | BrowserContext) { await target.clock.install({ time: runNow() }); }
export const API = `${BASE}/cloud/api/v1`;

const msgDir = join(dirname(fileURLToPath(import.meta.url)), '..', 'messages');
const MESSAGES: Record<Lang, Record<string, unknown>> = {
  he: JSON.parse(readFileSync(join(msgDir, 'he.json'), 'utf8')),
  en: JSON.parse(readFileSync(join(msgDir, 'en.json'), 'utf8')),
};

/** The text of a message key (dotted path) with its {{params}} filled in, as the app shows it. Throws on a missing key. */
export function msg(lang: Lang, key: string, params: Record<string, string | number> = {}): string {
  const v = key.split('.').reduce<unknown>((o, k) => (o && typeof o === 'object' ? (o as Record<string, unknown>)[k] : undefined), MESSAGES[lang]);
  if (typeof v !== 'string' || !v) throw new Error(`no message ${lang}:${key}`);
  return v.replace(/\{\{\s*(\w+)\s*\}\}/g, (_, k: string) => {
    if (!(k in params)) throw new Error(`message ${lang}:${key} needs {{${k}}}`);
    return String(params[k]);
  });
}

/** An exact, whole-string matcher for a message (role names, button labels). */
export const exact = (s: string) => new RegExp(`^\\s*${s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*$`);

/** The engine as the test sees it: the login's own fake token (`Bearer fake:<uuid>`), through the app's /cloud proxy. */
export async function engine(req: APIRequestContext, user: string, method: string, path: string) {
  const r = await req.fetch(`${API}${path}`, { method, headers: { Authorization: `Bearer fake:${user}` }, failOnStatusCode: false });
  const text = await r.text();
  let body: unknown = null;
  try { body = text ? JSON.parse(text) : null; } catch { body = text; }
  return { status: r.status(), body: body as Record<string, unknown> & unknown[] };
}

/** Before the first login: the fake login maps this email to a known user id (the engine's invite list holds it). */
export async function knownUser(page: Page, email: string, user: string) {
  await page.evaluate(([e, u]) => localStorage.setItem('ruler.fake.users', JSON.stringify({ [e]: u })), [email, user] as const);
}

/** Open the app at the login screen in `lang` (Hebrew is the default; English through the top bar's language button). */
export async function openLogin(page: Page, lang: Lang) {
  await page.goto('/app');
  await expect(page.getByRole('heading', { name: exact(msg('he', 'login.title')) })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
  await expect(page.locator('html')).toHaveAttribute('lang', 'he');
  if (lang === 'en') await page.getByRole('button', { name: exact(msg('he', 'lang.other')) }).click();
  await expect(page.getByRole('heading', { name: exact(msg(lang, 'login.title')) })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('dir', lang === 'he' ? 'rtl' : 'ltr');
  await expect(page.locator('html')).toHaveAttribute('lang', lang);
  // T-040 item 1: why a code, under the email field, before it is sent
  await expect(page.getByTestId('login-why')).toHaveText(msg(lang, 'login.why'));
}

/** Email + any 6 digits (the fake login of local builds). */
export async function emailLogin(page: Page, lang: Lang, email: string) {
  await page.getByRole('textbox', { name: msg(lang, 'login.email') }).fill(email);
  await page.getByRole('button', { name: exact(msg(lang, 'login.send')) }).click();
  await page.getByRole('textbox', { name: msg(lang, 'login.code') }).fill('123456');
  await page.getByRole('button', { name: exact(msg(lang, 'login.verify')) }).click();
}

/** The PIN pad: one digit button per tap. */
export async function typePin(page: Page, pin: string) {
  const pad = page.getByRole('group', { name: msg('he', 'quote.gate.pad') }).or(page.getByRole('group', { name: msg('en', 'quote.gate.pad') }));
  for (const d of pin) await pad.getByRole('button', { name: exact(d) }).click();
}

/** First login of a new account: the country (the browser's guess, confirmed), the code set twice, the daily-limit notice
 * (D-149) with the real reset time on the account's clock (T-030 item 10: the engine's maps_reset_at in the profile's
 * zone, the zone named when it is not the device's). */
export async function firstLoginSetup(page: Page, lang: Lang, user: string) {
  await expect(page.getByRole('heading', { name: exact(msg(lang, 'shell.country.title')) })).toBeVisible();
  const guessed = page.getByRole('radio', { checked: true });
  await expect(guessed).toHaveAttribute('data-country', COUNTRY[lang]);
  await page.getByRole('button', { name: exact(msg(lang, 'shell.country.confirm')) }).click();
  await expect(page.getByRole('heading', { name: exact(msg(lang, 'quote.gate.newTitle')) })).toBeVisible();
  await typePin(page, PIN);
  await expect(page.getByRole('heading', { name: exact(msg(lang, 'quote.gate.again')) })).toBeVisible();
  await typePin(page, PIN);
  // D-149: CAP maps left today, told once
  const notice = page.locator('[data-notice="limit-warn"]');
  // the engine's reset = the next midnight in the profile's zone (the engine default, Asia/Jerusalem; winter = GMT+2)
  const me = await engine(page.request, user, 'GET', '/me');
  const { tz, limits } = me.body as unknown as { tz: string; limits: { maps_reset_at: string } };
  expect(tz).toBe('Asia/Jerusalem');
  expect(new Date(limits.maps_reset_at).toLocaleTimeString('en-GB', { timeZone: tz })).toBe('00:00:00');
  // T-062: engine and browser run on the pinned clock: the limit resets at the midnight after the pinned Israel day,
  // and the browser is on that day
  const pinDay = israelDay(CLOCK_PIN);
  expect(israelDay(Date.parse(limits.maps_reset_at) - 1)).toBe(pinDay);
  expect(israelDay(await page.evaluate(() => Date.now()))).toBe(pinDay);
  const offset = new Intl.DateTimeFormat('en-US', { timeZone: tz, timeZoneName: 'short' }).formatToParts(new Date(limits.maps_reset_at))
    .find((p) => p.type === 'timeZoneName')!.value;                    // GMT+2 (winter) / GMT+3 (summer)
  // Hebrew on an Israeli device: 00:00; English on a New York device: midnight Israel time, the zone named
  const time = lang === 'he' ? '00:00' : `12:00\u00a0AM ${offset}`;
  await expect(notice.locator('#limit-warn-text')).toHaveText(msg(lang, 'shell.limitWarn.text', { n: CAP, time }));
  await notice.getByRole('button', { name: exact(msg(lang, 'shell.limitWarn.ok')) }).click();
  await expect(notice).toHaveCount(0);
  await expect(page.getByRole('heading', { name: exact(msg(lang, 'shell.jobs.title')) })).toBeVisible();
}

// ---------------------------------------------------------------- map geometry (image px), for the drag check only
export type Pt = [number, number];
export type Line = [Pt, Pt];
export interface MapJson { lines: Record<string, Line>; fronts: { id: string; sides: string[] }[] }

function cross(a: Line, b: Line): Pt {
  const [[x1, y1], [x2, y2]] = a, [[x3, y3], [x4, y4]] = b;
  const d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4);
  if (Math.abs(d) < 1e-9) throw new Error('parallel sides');
  const p = x1 * y2 - y1 * x2, q = x3 * y4 - y3 * x4;
  return [(p * (x3 - x4) - (x1 - x2) * q) / d, (p * (y3 - y4) - (y1 - y2) * q) / d];
}

/** A front's corners: where its neighbouring sides meet (sides go round the front). */
export function corners(m: MapJson, id: string): Pt[] {
  const f = m.fronts.find((x) => x.id === id);
  if (!f) throw new Error(`no front ${id}`);
  const ls = f.sides.map((s) => m.lines[s]!);
  return ls.map((l, i) => cross(l, ls[(i + 1) % ls.length]!));
}

/** Where the editor canvas draws an image point (core/view.ts fitView, margin 8). */
export function fitToScreen(box: { x: number; y: number; width: number; height: number }, p: Pt): Pt {
  const scale = Math.min((box.width - 16) / PHOTO_W, (box.height - 16) / PHOTO_H);
  const tx = (box.width - PHOTO_W * scale) / 2, ty = (box.height - PHOTO_H * scale) / 2;
  return [box.x + p[0] * scale + tx, box.y + p[1] * scale + ty];
}
export const fitScale = (box: { width: number; height: number }) => Math.min((box.width - 16) / PHOTO_W, (box.height - 16) / PHOTO_H);

// ---------------------------------------------------------------- CSP (T-030 item 9)
/** Runs first in every page: each CSP violation is written to the console, where cspGuard collects it. */
export const CSP_INIT = () => {
  document.addEventListener('securitypolicyviolation', (e) => {
    console.error(`CSP violation: ${e.effectiveDirective} blocked ${e.blockedURI || '(inline)'}`);
  });
};
/** Every CSP violation of `page` (our event line and Chromium's own "Refused to …" line); a test expects none. */
export function cspGuard(page: Page): string[] {
  const seen: string[] = [];
  page.on('console', (m) => { const s = m.text(); if (/CSP violation|Content Security Policy|Refused to/i.test(s)) seen.push(s); });
  return seen;
}
export async function watchCsp(target: Page | BrowserContext) { await target.addInitScript(CSP_INIT); }