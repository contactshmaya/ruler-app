// T-032 (D-198): one carpenter's day in a real browser (Chromium, tablet 1366 × 1024 landscape), Hebrew (RTL) and English,
// on the built app with the test login against the local invite-only engine (scripts/e2e.mjs: fake login, fake map
// and render providers, in-memory data, $0, the synthetic kitchen only). Each language is one login, its steps in order:
//  1 login → country → code → job list   2 new job → photo upload   3 map editor: drag one side (two corners), saved
//  4 colour preview (render)   5 pricing settings behind the code   6 quote: scale → price (code gate) → customer
//  estimate → print (window.print) → PDF of the print view   6b-6e (D-201) the customer signs; logout, expiry and
//  NOT_INVITED keep the quote whole; another login on the device sees none of it; the same account sees it again   7 delete account → login screen says it was deleted
import { join } from 'node:path';
import { expect, test, type BrowserContext, type Locator, type Page } from '@playwright/test';
import { pdfHas, readPdf } from './pdf';
import {
  BASE, CAP, corners, COUNTRY, cspGuard, DEVICE_TZ, emailLogin, engine, exact, firstLoginSetup, fitScale, fitToScreen, knownUser, LANGS,
  LOCALE, msg, openLogin, PHOTO, PIN, typePin, USERS, watchCsp, pinClock, WRONG_PIN, type MapJson,
} from './helpers';

const SHOTS = process.env.RULER_E2E_SHOTS ?? '';

for (const lang of LANGS) {
  test.describe(`carpenter day in a real browser (${lang})`, () => {
    test.describe.configure({ mode: 'serial' });
    const user = USERS[lang].carpenter;
    const email = `carpenter-${lang}@e2e.invalid`;
    const second = USERS[lang].second;                 // D-201: another login on the same device (steps 6c, 7)
    const emailB = `second-${lang}@e2e.invalid`;
    const jobName = lang === 'he' ? 'מטבח סינתטי' : 'Synthetic kitchen';
    let ctx: BrowserContext;
    let page: Page;
    let job = '';
    let photo = '';
    let csp: string[] = [];
    const t = (key: string, params?: Record<string, string | number>) => msg(lang, key, params);
    const btn = (key: string, params?: Record<string, string | number>) => page.getByRole('button', { name: exact(t(key, params)) });
    // T-043 owner's-eye shots of the scale panel (D-143): only when RULER_E2E_SHOTS names a folder; synthetic kitchen only (A9)
    // (T-044: `name` = the whole file name, after what the shot shows)
    const shot = async (state: string, name = `scale_${state}`) => {
      if (!SHOTS) return;
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());   // no open number picker in the shot
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => r(null))));
      await page.screenshot({ path: join(SHOTS, `${name}_${lang}.png`) });
    };
    /** Left edge of «≈» minus the left edge of the first digit inside `el` (> 0: ≈ right of the number, as Hebrew reads). */
    const approxSide = (el: Locator) => el.evaluate((root) => {
      const nodes: Text[] = [];
      const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) nodes.push(n as Text);
      const x = (re: RegExp) => {
        for (const n of nodes) { const i = n.data.search(re); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1); return r.getBoundingClientRect().left; } }
        throw new Error('not found');
      };
      return x(/≈/) - x(/\d/);
    });

    test.beforeAll(async ({ browser }) => {
      ctx = await browser.newContext({ baseURL: BASE, locale: LOCALE[lang], timezoneId: DEVICE_TZ[lang], viewport: { width: 1366, height: 1024 } });
      await watchCsp(ctx);                    // T-030 item 9: the app runs under the production CSP, no violation allowed
      await pinClock(ctx);                    // T-062: the run's pinned clock
      // the print sheet can't be driven in a test: window.print is counted instead (the PDF comes from page.pdf below)
      await ctx.addInitScript(() => { (window as unknown as { __prints: number }).__prints = 0; window.print = () => { (window as unknown as { __prints: number }).__prints++; }; });
      page = await ctx.newPage();
      csp = cspGuard(page);
    });
    test.afterEach(() => { expect(csp, 'CSP violations').toEqual([]); });
    test.afterAll(async () => { await ctx?.close(); });

    test('1. login (fake) → country → code set twice → an empty job list', async () => {
      await openLogin(page, lang);
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      await firstLoginSetup(page, lang, user);
      await expect(page.getByText(t('shell.jobs.empty'))).toBeVisible();
      const me = await engine(page.request, user, 'GET', '/me');
      expect(me.status).toBe(200);
      expect(me.body).toMatchObject({ country: COUNTRY[lang], limits: { maps_left_today: CAP } });
      expect((await engine(page.request, user, 'GET', '/projects')).body).toEqual([]);
    });

    test('2. new job → upload a synthetic photo → it is stored and shown', async () => {
      await btn('shell.jobs.new').click();
      await page.getByRole('textbox', { name: t('shell.newJob.name') }).fill(jobName);
      // T-123: one question per step – the name, then the door style and the colour (left as they are)
      await btn('setup.next').click();
      await btn('setup.next').click();
      await btn('shell.newJob.create').click();
      await expect(page).toHaveURL(/#\/jobs\/[A-Za-z0-9_-]+\/photos$/);
      job = page.url().match(/#\/jobs\/([A-Za-z0-9_-]+)\/photos$/)![1]!;
      await expect(page.getByRole('heading', { level: 1, name: exact(jobName) })).toBeVisible();
      await page.locator('input[type=file]').setInputFiles(PHOTO);
      await expect(page.locator('.photos .ph img')).toHaveCount(1);
      await expect(page.getByText(t('shell.photos.count', { n: 1, min: 5, max: 8 }), { exact: true })).toBeVisible();
      const p = await engine(page.request, user, 'GET', `/projects/${job}`);
      expect(p.status).toBe(200);
      expect(p.body).toMatchObject({ title: jobName });
      const photos = (p.body as unknown as { photos: { photo_id: string }[] }).photos;
      expect(photos).toHaveLength(1);
      photo = photos[0]!.photo_id;
    });

    test('3. map: the automatic map appears; one side dragged with the pointer moves two corners and is saved', async () => {
      await page.getByRole('navigation', { name: t('shell.steps.title') }).getByRole('button', { name: new RegExp(t('shell.steps.map')) }).click();
      // T-039 (D-209): nothing is sent until the one-tap provider notice is answered
      const notice = page.locator('[data-map-consent]');
      await expect(notice).toContainText(t('shell.mapConsent.text'));
      // D-214: the privacy paragraph opens inline under the notice (closed by default), by keyboard too
      const more = notice.getByRole('button', { name: t('shell.mapConsent.more') });
      await expect(more).toHaveAttribute('aria-expanded', 'false');
      await expect(notice).not.toContainText(t('privacy.autoMap.text'));
      expect((await more.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await more.focus();
      await page.keyboard.press('Enter');
      await expect(more).toHaveAttribute('aria-expanded', 'true');
      // T-047 r4 (owner's eye): the card already has the heading; the open details don't repeat it
      await expect(notice.getByText(t('shell.mapConsent.title'), { exact: true })).toHaveCount(1);
      await expect(notice.locator('#map-consent-privacy')).toContainText(t('privacy.autoMap.text'));
      // D-217: the 30-day deletion sentence is on screen (owner's-eye shot of the open notice)
      await expect(notice.locator('#map-consent-privacy')).toContainText(lang === 'en' ? 'Anthropic deletes it within 30 days' : 'Anthropic מוחקת אותה תוך 30 יום');
      await notice.scrollIntoViewIfNeeded();
      await shot('', 'consent_notice_privacy');
      await notice.getByRole('button', { name: t('shell.mapConsent.send') }).click();
      await expect(notice).toHaveCount(0);
      const card = page.locator('article.job');
      await expect(card).toHaveAttribute('data-stage', 'mapped', { timeout: 30_000 });
      await expect(card).toContainText(t('shell.stage.mapped'));
      const before = await engine(page.request, user, 'GET', `/photos/${photo}/map`);
      expect(before.status).toBe(200);
      expect(before.body).toMatchObject({ version: 1 });
      const m0 = (before.body as unknown as { map: MapJson }).map;
      expect(m0.fronts.length).toBeGreaterThanOrEqual(4);

      await card.getByRole('button', { name: new RegExp(t('shell.processing.openMap')) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/photo/${photo}/map$`));
      const canvas = page.locator('canvas.editor-canvas');
      await expect(canvas).toBeVisible();
      await expect(page.getByText(`${t('top.edits', { n: 0 })} · ${t('save.saved')}`)).toBeVisible();   // the map is open
      await expect(canvas).toHaveAttribute('data-view', 'fit');   // the work image is decoded and the fitted view drawn
      const box = (await canvas.boundingBox())!;
      // the first front's first side: pressed at its middle, dragged 24 screen px across it (pointer events)
      const f = m0.fronts[0]!;
      const side = m0.lines[f.sides[0]!]!;
      const mid: [number, number] = [(side[0][0] + side[1][0]) / 2, (side[0][1] + side[1][1]) / 2];
      const len = Math.hypot(side[1][0] - side[0][0], side[1][1] - side[0][1]);
      const n: [number, number] = [-(side[1][1] - side[0][1]) / len, (side[1][0] - side[0][0]) / len];
      const at = fitToScreen(box, mid);
      const DRAG = 24;
      await page.mouse.move(at[0], at[1]);
      await page.mouse.down();
      for (let i = 1; i <= 6; i++) await page.mouse.move(at[0] + (n[0] * DRAG * i) / 6, at[1] + (n[1] * DRAG * i) / 6);
      await page.mouse.up();
      // the top bar: one edit, saved (the save state is the store's own)
      await expect(page.getByText(`${t('top.edits_one', { n: 1 })} · ${t('save.saved')}`)).toBeVisible();   // T-111 r2: "1 edit" (plural by count)

      const after = await engine(page.request, user, 'GET', `/photos/${photo}/map`);
      expect(after.body).toMatchObject({ version: 2 });
      const m1 = (after.body as unknown as { map: MapJson }).map;
      const c0 = corners(m0, f.id), c1 = corners(m1, f.id);
      const moved = c0.map((p, i) => Math.hypot(c1[i]![0] - p[0], c1[i]![1] - p[1]));
      const want = DRAG / fitScale(box);                  // the drag in image px
      expect(moved.filter((d) => d < 0.5)).toHaveLength(2);                       // two corners stay
      const went = moved.filter((d) => d >= 0.5);
      expect(went).toHaveLength(2);                                               // the side's two corners moved
      for (const d of went) expect(Math.abs(d - want)).toBeLessThanOrEqual(want * 0.15 + 1);
      expect(m1.fronts.map((x) => x.id)).toEqual(m0.fronts.map((x) => x.id));     // nothing else changed shape
    });

    test('4. colour preview: the fake renderer paints it and the image is labelled preview', async () => {
      await btn('shell.steps.preview').click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/photo/${photo}/preview$`));
      await btn('shell.preview.make').click();
      const tag = page.locator('[data-label="preview"]');
      await expect(tag).toBeVisible({ timeout: 30_000 });
      await expect(tag).toHaveText(t('label.preview'));
      await expect(page.locator('.stage img')).toHaveAttribute('src', /^blob:/);
    });

    test('5. pricing settings open only with the code (a wrong code is refused); a material and the business name are saved', async () => {
      await btn('shell.back').click();          // preview → processing
      await btn('shell.back').click();          // processing → job list
      await expect(page.getByRole('heading', { level: 1, name: exact(t('shell.jobs.title')) })).toBeVisible();
      await btn('quote.settings.open').click();
      await expect(page.getByRole('heading', { name: exact(t('quote.gate.title')) })).toBeVisible();
      await expect(page.getByRole('heading', { level: 1, name: exact(t('quote.settings.title')) })).toHaveCount(0);
      await typePin(page, WRONG_PIN);
      await expect(page.locator('.pin-msg')).toHaveText(t('quote.gate.wrong'));
      await expect(page.getByRole('heading', { level: 1, name: exact(t('quote.settings.title')) })).toHaveCount(0);
      await typePin(page, PIN);
      await expect(page.getByRole('heading', { level: 1, name: exact(t('quote.settings.title')) })).toBeVisible();
      await btn('quote.setup.all').click();      // T-123: new settings open as steps; this test fills the full form
      await page.getByRole('textbox', { name: exact(t('quote.settings.business')) }).fill(BUSINESS[lang]);
      await page.getByRole('textbox', { name: exact(t('quote.settings.materialName', { n: 1 })) }).fill(MATERIAL[lang]);
      const unit = t(`quote.settings.perUnit.${lang === 'he' ? 'm2' : 'ft2'}`);
      await page.getByRole('textbox', { name: exact(t('quote.settings.rate', { unit, n: 1 })) }).fill(RATE[lang]);
      await expect(page.locator('[data-save="saved"]')).toBeVisible();
      await expect(page.locator('[data-save="invalid"], [data-save="failed"]')).toHaveCount(0);
      await page.evaluate(() => window.scrollTo(0, 0));
      await shot('settings', 'settings_segments');   // T-044 FIX a: the quote's segmented controls get their own look back
    });

    test('6. quote: scale → price behind the code → customer estimate → print → the PDF of the print view, labelled estimate', async () => {
      await btn('shell.back').click();
      await page.getByRole('button', { name: new RegExp(jobName) }).click();
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/photos$`));
      await page.getByRole('navigation', { name: t('shell.steps.title') }).getByRole('button', { name: new RegExp(t('shell.steps.quote')) }).click();
      // a calculated quote starts with the scale: one front and its real width
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/scale$`));
      await expect(page.getByText(t('quote.scale.none'))).toBeVisible();
      // T-040 item 2: plain step headings; the floor tile (step 2) is shut, with its reason, until a front is measured
      await expect(page.getByRole('heading', { name: exact(t('quote.scale.step1')) })).toBeVisible();
      // T-043 (A1): no how-to line under step 1 – the heading and the selection status only
      await expect(page.locator('[data-scale-step="1"] .muted')).toHaveCount(0);
      const step2 = page.locator('[data-scale-step="2"]');
      const markTile = page.getByRole('button', { name: exact(t('quote.scale.markTile')) });
      await expect(step2).toHaveAttribute('data-locked', 'true');
      await expect(step2.getByText(t('quote.scale.step2Locked'))).toBeVisible();
      await expect(markTile).toBeDisabled();
      await expect(step2.getByRole('textbox')).toBeDisabled();
      await shot('empty');
      await page.locator('svg.scale-svg polygon[data-front]').first().click({ force: true });
      await expect(page.getByText(t('quote.scale.none'))).toHaveCount(0);
      await expect(markTile).toBeDisabled();                               // a front chosen, no width yet: still shut
      const width = page.locator('aside [data-scale-step="1"] .field input').first();
      await width.fill(WIDTH[lang]);
      await width.press('Tab');
      await expect(step2).not.toHaveAttribute('data-locked', 'true');
      await expect(step2.getByText(t('quote.scale.step2Locked'))).toHaveCount(0);
      await expect(markTile).toBeEnabled();
      await expect(page.getByRole('heading', { name: new RegExp(t('quote.scale.step2')) })).toBeVisible();
      // one scale set: the summary shows the scale, the area and 1 / 1 photos (no '—' left)
      await expect(page.locator('[data-scale-count]')).toHaveText('1 / 1');
      await expect(page.locator('aside .res')).not.toContainText('—');
      // T-043 FIX 1: "Mark a tile" is a full touch target
      expect((await markTile.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      // T-043 FIX 2: each size box shows the unit it really takes – the inch box (US) in its label, the mm box in its unit box
      const widthBox = page.locator('aside [data-scale-step="1"] .field').first();
      const tileBox = page.locator('aside [data-scale-tile]');
      if (lang === 'he') {                                   // mm: the unit box
        for (const b of [widthBox, tileBox]) await expect(b.locator('.u')).toHaveText(t('quote.mm'));
      } else {                                               // inches: a bare number box, the unit in the label
        const inch = ` ${t('quote.withUnit', { label: '', unit: t('quote.inch') }).trim()}`;
        for (const b of [widthBox, tileBox]) {
          await expect(b.locator('.u')).toHaveCount(0);
          expect(await b.locator(':scope > span').first().innerText()).toMatch(new RegExp(`${inch.replace(/[()]/g, '\\$&')}$`));
        }
        await expect(tileBox.locator(':scope > span').first()).toHaveText(t('quote.withUnit', { label: t('quote.scale.tileSize'), unit: t('quote.inch') }));
      }
      // T-043 FIX 3: «≈» sits on the reading-start side of the area number (right of it in Hebrew, left in English)
      const side = await approxSide(page.locator('[data-scale-area]'));
      if (lang === 'he') expect(side).toBeGreaterThan(0); else expect(side).toBeLessThan(0);
      await shot('set');
      await btn('quote.scale.next').click();
      // the price screen is behind the code (default gate): a wrong code keeps it shut
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/price$`));
      await expect(page.getByRole('heading', { name: exact(t('quote.gate.title')) })).toBeVisible();
      await typePin(page, WRONG_PIN);
      await expect(page.locator('.pin-msg')).toHaveText(t('quote.gate.wrong'));
      await expect(btn('quote.price.showCustomer')).toHaveCount(0);
      await typePin(page, PIN);
      await expect(btn('quote.price.showCustomer')).toBeEnabled();
      // T-044: the material chips are full touch targets (≥ 44 px), and «≈ area unit» reads ≈ first in Hebrew too: ≈ right
      // of the number and the unit left of it (Hebrew), ≈ left of the number (English)
      // T-044 FIX a: the price-form control in the dark band shows every option: each label stands out from what is behind
      // it (its own fill, else the control's) by ≥ 4.5:1 (on 6c86eec the control was white, its white labels invisible)
      const form = page.getByRole('radiogroup', { name: exact(t('quote.price.form')) });
      await expect(form.getByRole('radio')).toHaveCount(3);
      const looks = await form.getByRole('radio').evaluateAll((bs) => bs.map((b) => {
        const rgb = (c: string) => (c.match(/[\d.]+/g) ?? []).map(Number);
        const own = getComputedStyle(b), box = getComputedStyle(b.parentElement!);
        const bg = rgb(own.backgroundColor)[3] === 0 ? box.backgroundColor : own.backgroundColor;
        return { text: rgb(own.color).slice(0, 3), bg: rgb(bg).slice(0, 3), label: b.textContent ?? '' };
      }));
      const lum = (c: number[]) => {
        const [r, g, b] = c.map((v) => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; });
        return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
      };
      for (const l of looks) {
        const [a, b] = [lum(l.text), lum(l.bg)];
        expect((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), `«${l.label}» on its fill`).toBeGreaterThanOrEqual(4.5);
      }
      const mats = page.getByRole('radiogroup', { name: exact(t('quote.price.material')) }).getByRole('radio');
      await expect(mats).toHaveCount(1);
      for (const m of await mats.all()) expect((await m.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      const area = page.locator('[data-price-area]');
      await expect(area).toContainText(t(`quote.unit.${lang === 'he' ? 'm2' : 'ft2'}`));
      const pSide = await approxSide(area);
      if (lang === 'he') expect(pSide).toBeGreaterThan(0); else expect(pSide).toBeLessThan(0);
      const unitSide = await area.evaluate((root) => {
        const r = document.createRange(); r.selectNodeContents(root);
        const t = root.textContent ?? ''; const d = t.search(/\d/), u = t.search(/[^\s≈\d.,]/);
        const at = (i: number) => { const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); let k = i;
          for (let n = w.nextNode() as Text | null; n; n = w.nextNode() as Text | null) { if (k < n.data.length) { r.setStart(n, k); r.setEnd(n, k + 1); return r.getBoundingClientRect().left; } k -= n.data.length; }
          throw new Error('not found'); };
        return at(u) - at(d);
      });
      if (lang === 'he') expect(unitSide).toBeLessThan(0); else expect(unitSide).toBeGreaterThan(0);
      await shot('price', 'price');
      await btn('quote.price.showCustomer').click();

      // the customer's estimate: labelled estimate, one total, final price after measuring
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/estimate$`));
      await expect(page.getByRole('heading', { level: 2, name: exact(t('quote.estimate.titleCalc')) })).toBeVisible();
      await expect(page.locator('.doc-h .chip-est')).toHaveText(t('quote.est'));
      const totalRow = page.locator('tr.total-row');
      await expect(totalRow.locator('td').first()).toHaveText(t('quote.estimate.total'));
      const total = (await totalRow.locator('td.v').innerText()).trim();
      expect(total).toMatch(/\d[\d,]*\.\d\d/);
      expect(Number(total.replace(/[^\d.]/g, ''))).toBeGreaterThan(0);
      await expect(page.getByText(t('quote.estimate.finalAfter'))).toBeVisible();

      // the PDF button opens the print sheet (window.print, counted here)
      await page.getByRole('button', { name: exact(t('quote.estimate.pdf')) }).click();
      expect(await page.evaluate(() => (window as unknown as { __prints: number }).__prints)).toBe(1);
      // the print view: the page itself, without the app's bars
      await page.emulateMedia({ media: 'print' });
      await expect(page.locator('.topbar')).toBeHidden();
      await expect(page.locator('.actionbar')).toBeHidden();
      await expect(totalRow).toBeVisible();
      // T-108: owner's-eye shot of the print view (only with RULER_E2E_SHOTS; synthetic kitchen only)
      if (SHOTS) await page.screenshot({ path: join(SHOTS, `print_quote_${lang}.png`), fullPage: true });
      // T-108: nothing printed uses tabular digits. Where system-ui is Inter (Linux), Chromium writes Inter's tabular
      // digit glyphs into the PDF as Private Use Area characters: the customer's figures could not be searched or copied
      const tnum = await page.evaluate(() => [...document.querySelectorAll('.shell *')]
        .filter((el) => el.getClientRects().length > 0 && getComputedStyle(el).fontVariantNumeric.includes('tabular-nums'))
        .map((el) => `${el.tagName.toLowerCase()}.${el.className}`));
      expect(tnum, 'printed elements with tabular-nums').toEqual([]);
      const pdf = readPdf(await page.pdf({ preferCSSPageSize: true, printBackground: true }));
      await page.emulateMedia({ media: 'screen' });
      // pages on the quote's paper: A4 for an Israeli quote, Letter for a US one (T-019)
      expect(pdf.pages.length).toBeGreaterThanOrEqual(1);
      const paper = lang === 'he' ? { width: 595, height: 842 } : { width: 612, height: 792 };
      for (const p of pdf.pages) {
        expect(Math.abs(p.width - paper.width)).toBeLessThan(1.5);
        expect(Math.abs(p.height - paper.height)).toBeLessThan(1.5);
      }
      // the quote's text and figures, labelled estimate (Chromium writes Hebrew runs in visual order: checked either way)
      // (T-103: text objects on one baseline are read as one line, so a font fallback can't cut a string apart)
      const has = (s: string) => pdfHas(pdf, s);
      const wanted = [t('quote.estimate.titleCalc'), t('quote.est'), t('quote.estimate.total'), t('quote.estimate.finalAfter'),
        total, BUSINESS[lang], MATERIAL[lang], jobName];
      // on a miss, the text objects as read (text, place, size) go to the e2e log, so another machine's PDF can be seen
      if (!wanted.every(has)) console.log(`[pdf ${lang}] text objects:`, JSON.stringify(pdf.pages.map((p) => p.objects)));
      for (const s of wanted) expect(has(s), `PDF text has «${s}»`).toBe(true);
      // only the page: no app bars, buttons or anything of the login
      for (const s of [t('feedback.button'), t('lang.other'), t('shell.steps.quote'), t('quote.estimate.back'), email, user]) {
        expect(has(s), `PDF text has no «${s}»`).toBe(false);
      }
    });

    // D-201: logout, expiry and an engine refusal keep the device quote whole (customer name + signature), tied to the
    // account: another login on this device never sees it, the same account sees it again
    const quoteKey = () => `ruler.quote.${user}.job.${job}`;
    const stored = () => page.evaluate((k) => localStorage.getItem(k), quoteKey());
    let signedCopy = '';
    async function backAsA() {
      await knownUser(page, email, user);
      await emailLogin(page, lang, email);
      // the same account: its code is still on the device (no code setup), the job list opens
      await expect(page.getByRole('heading', { level: 1, name: exact(t('shell.jobs.title')) })).toBeVisible();
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/estimate`; }, job);
      await expect(page.locator('.signer')).toHaveText(CUSTOMER);
      await expect(page.locator('svg.sig-done path')).toHaveAttribute('d', /^M/);
      expect(await stored()).toBe(signedCopy);
    }
    async function atLogin() {
      await expect(page.getByRole('heading', { name: exact(t('login.title')) })).toBeVisible();
      expect(await page.evaluate(() => localStorage.getItem('ruler.fake.current'))).toBeNull();
      expect(await stored()).toBe(signedCopy);                         // nothing stripped, nothing removed
    }

    test('6b. the customer signs the estimate: name + signature, kept on the device under this login', async () => {
      await expect(page).toHaveURL(new RegExp(`#/jobs/${job}/quote/estimate$`));
      // T-040 item 7 (owner: "he can sign but can't click the approval"): the button stays shut until the name, the
      // signature and the tick are all there – and the screen now says which of them is still missing
      const approve = btn('quote.estimate.signBtn');
      const missing = page.locator('#sign-missing');
      const need = (...k: string[]) => `${t('quote.estimate.missingTitle')} ${k.map((x) => t(`quote.estimate.missing${x[0]!.toUpperCase()}${x.slice(1)}`)).join(' · ')}`;
      await expect(approve).toBeDisabled();
      await expect(missing).toHaveText(need('name', 'signature', 'agree'));
      const pad = page.getByRole('img', { name: exact(t('quote.estimate.sigArea')) });
      const b = (await pad.boundingBox())!;
      await page.mouse.move(b.x + b.width * 0.2, b.y + b.height * 0.6);
      await page.mouse.down();
      for (let i = 1; i <= 6; i++) await page.mouse.move(b.x + b.width * (0.2 + i * 0.1), b.y + b.height * (0.6 - (i % 2) * 0.2));
      await page.mouse.up();
      await expect(approve).toBeDisabled();                               // signed only: the owner's case
      await expect(missing).toHaveText(need('name', 'agree'));
      await page.getByRole('textbox', { name: t('quote.estimate.fullName') }).fill(CUSTOMER);
      await expect(missing).toHaveText(need('agree'));
      await page.getByRole('checkbox', { name: t('quote.estimate.agree') }).check();
      await expect(missing).toHaveText('');
      await expect(approve).toBeEnabled();
      // nothing lies over the button after the pad's pointer capture: a real click at its centre reaches it
      await approve.scrollIntoViewIfNeeded();
      const ab = (await approve.boundingBox())!;
      expect(await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest('button')?.textContent ?? null,
        [ab.x + ab.width / 2, ab.y + ab.height / 2] as const)).toBe(t('quote.estimate.signBtn'));
      await approve.click();
      await expect(page.locator('.signer')).toHaveText(CUSTOMER);
      await expect(page.locator('svg.sig-done path')).toHaveAttribute('d', /^M/);
      await expect.poll(async () => (JSON.parse((await stored()) ?? '{}') as { signed?: { name?: string } }).signed?.name).toBe(CUSTOMER);
      signedCopy = (await stored())!;
      expect((JSON.parse(signedCopy) as { signed: { strokes: unknown[] } }).signed.strokes.length).toBeGreaterThan(0);
    });

    test('6c. logout keeps the quote whole; another login (B) on this device sees none of it', async () => {
      await page.evaluate(() => { location.hash = '#/jobs'; });
      await page.getByRole('button', { name: t('shell.signOut') }).click();
      await atLogin();
      // B: a fresh account on the same device
      await knownUser(page, emailB, second);
      await emailLogin(page, lang, emailB);
      await firstLoginSetup(page, lang, second);
      await expect(page.getByText(t('shell.jobs.empty'))).toBeVisible();
      await expect(page.getByText(CUSTOMER)).toHaveCount(0);
      // even A's job address: the engine refuses it to B, and nothing of A's quote is shown
      await page.evaluate((j) => { location.hash = `#/jobs/${j}/quote/estimate`; }, job);
      await expect(page.locator('[data-reason="NOT_FOUND"]')).toBeVisible();
      await expect(page.locator('.signer')).toHaveCount(0);
      await expect(page.getByText(CUSTOMER)).toHaveCount(0);
      const mine = await page.evaluate((u) => Object.keys(localStorage).filter((k) => k.startsWith(`ruler.quote.${u}.`))
        .map((k) => localStorage.getItem(k) ?? ''), second);
      expect(mine.length).toBeGreaterThan(0);                              // B's own code and settings
      for (const v of mine) expect(v).not.toContain(CUSTOMER);
      expect(await stored()).toBe(signedCopy);                             // A's copy untouched by B's visit
      await page.evaluate(() => { location.hash = '#/jobs'; });
      await page.getByRole('button', { name: t('shell.signOut') }).click();
      await atLogin();
    });

    test('6d. the same account (A) logs back in: the quote is whole, customer name and signature included', async () => {
      await backAsA();
    });

    test('6e. expiry (AUTH_EXPIRED) and an engine refusal (NOT_INVITED) end the login; A back in sees the quote whole', async () => {
      const ends = [
        { reason: 'AUTH_EXPIRED', status: 401, path: /\/cloud\/api\/v1\/projects$/, to: '#/jobs' },
        { reason: 'NOT_INVITED', status: 403, path: /\/cloud\/api\/v1\/me$/, to: '#/jobs' },
      ];
      for (const e of ends) {
        // the engine's answer for this one login, as the real engine sends it (reason code + message)
        const match = (u: URL) => e.path.test(u.pathname);
        await page.route(match, (r) => r.fulfill({ status: e.status, contentType: 'application/json',
          body: JSON.stringify({ reason: e.reason, message: e.reason, resets_at: null }) }));
        await page.evaluate((to) => { location.hash = to; }, e.to);
        await atLogin();
        if (e.reason === 'NOT_INVITED') await expect(page.getByRole('alert')).toHaveText(t('login.error.NOT_INVITED'));
        await page.unroute(match);
        await backAsA();
      }
    });

    test('7. delete account: code → settings → tick + red button → the login screen says everything was deleted', async () => {
      await page.evaluate(() => { location.hash = '#/settings/quote'; });
      await expect(page.getByRole('heading', { name: exact(t('quote.gate.title')) })).toBeVisible();
      await typePin(page, PIN);
      await page.locator('[data-account="delete"]').click();
      const dlg = page.locator('[data-confirm="account"]');
      await expect(dlg.getByRole('heading', { name: exact(t('account.confirmTitle')) })).toBeVisible();
      const yes = dlg.getByRole('button', { name: exact(t('account.yes')) });
      await expect(yes).toBeDisabled();
      await dlg.getByRole('checkbox', { name: t('account.understand') }).check();
      await expect(yes).toBeEnabled();
      await yes.click();
      await expect(page.getByRole('heading', { name: exact(t('login.title')) })).toBeVisible();
      await expect(page.locator('[data-login-note="deleted"]')).toHaveText(t('login.notice.deleted'));
      // the engine: the old login is refused (the account and its invite are gone); nothing of it stays on this device
      const me = await engine(page.request, user, 'GET', '/me');
      expect(me.status).toBe(401);
      expect(me.body).toMatchObject({ reason: 'AUTH_INVALID' });
      const keys = await page.evaluate(() => Object.keys(localStorage));
      expect(keys.filter((k) => k.includes(user) || k.startsWith('ruler.quote.none.'))).toEqual([]);
      // the only quote data left on the device is the other login's (B, step 6c): an account delete keeps it
      const left = keys.filter((k) => k.startsWith('ruler.quote.'));
      expect(left.length).toBeGreaterThan(0);
      expect(left.filter((k) => !k.startsWith(`ruler.quote.${second}.`))).toEqual([]);
    });
  });
}

const BUSINESS: Record<'he' | 'en', string> = { he: 'נגרייה סינתטית', en: 'Synthetic Carpentry' };   // T-044 B2, as MATERIAL
const CUSTOMER = 'Synthetic Customer';
// T-044 FIX b (owner's eye B2): a Hebrew run has a Hebrew material name, no English line on its screens
const MATERIAL: Record<'he' | 'en', string> = { he: 'לוח סינתטי', en: 'Synthetic board' };
const RATE: Record<'he' | 'en', string> = { he: '500', en: '50' };          // per m² (IL) / per sq ft (US)
const WIDTH: Record<'he' | 'en', string> = { he: '600', en: '24' };         // mm (IL) / inches (US)
