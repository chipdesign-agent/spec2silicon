// 独立浏览器只读验证：真实部署登录态与本地响应夹具分别记账。
const path = require('node:path');
const fs = require('node:fs');
let playwright;
for (const entry of process.env.PATH.split(path.delimiter)) {
  try { playwright = require(path.resolve(entry, '..', 'playwright')); break; } catch (error) {
    if (error.code !== 'MODULE_NOT_FOUND') throw error;
  }
}
if (!playwright) throw new Error('Playwright package is not on the executable path');
const { chromium } = playwright;
const output = path.resolve('.qoder');
const assert = (ok, message) => { if (!ok) throw new Error(message); };
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const real = await browser.newContext({ viewport: { width: 1280, height: 844 } });
    const live = await real.newPage();
    await live.goto('http://127.0.0.1:8100/settings');
    await live.waitForTimeout(1200);
    const liveStatus = { url: live.url(), loginRequired: await live.getByLabel('Username').count() > 0 };
    await live.screenshot({ path: path.join(output, 'settings-live-entry.png') });
    await real.close();
    const context = await browser.newContext({ viewport: { width: 1280, height: 844 }, locale: 'en-US' });
    // 只在浏览器拦截响应，不签发凭据、不创建账号、不写部署数据。
    await context.route('**/api/**', async route => {
      if (route.request().method() !== 'GET') return route.abort();
      const pathname = new URL(route.request().url()).pathname;
      const body = pathname === '/api/v3/auth/session' ? {
        subject: 'ui-fixture', display_name: 'Preview User', kind: 'user', issuer: 'ui-fixture',
        via: 'session', expires_at: null, csrf_token: null, roles: [], spaces: [],
      } : pathname === '/api/v3/health' ? {
        version: 'ui-fixture', auth: 'local_token', oidc_configured: false, local_login_available: true,
        storage_backend: 'mysql', session_ttl_s: 28800, legacy_api: false,
      } : { error: { code: 'NOT_FOUND', message: 'Read-only UI fixture; business endpoints are not simulated.' } };
      await route.fulfill({ status: pathname.endsWith('/auth/session') || pathname.endsWith('/health') ? 200 : 404,
        contentType: 'application/json', body: JSON.stringify(body) });
    });
    const page = await context.newPage();
    const pageErrors = [];
    page.on('pageerror', error => pageErrors.push(error.message));
    await page.goto('http://127.0.0.1:8100/settings');
    await page.getByRole('heading', { name: 'General', exact: true }).waitFor();
    assert(await page.locator('.sidebar-foot .user-menu-name').textContent() === 'Preview User', 'Footer account missing');
    assert(await page.locator('.product-topbar .user-menu, .product-topbar .theme-toggle, .product-topbar .language-switcher, .product-topbar .workbench-toggle').count() === 0, 'Topbar still contains moved controls');
    const nav = page.getByRole('navigation', { name: 'Settings sections' });
    for (const name of ['General', 'Planning & tasks', 'AI Models', 'Security', 'My access', 'Simulators', 'EDA Tools', 'Login / SSO', 'Members', 'Service tokens']) {
      assert(await nav.getByRole('link', { name, exact: true }).count() === 1, `Missing ${name}`);
    }
    assert(await nav.getByRole('link', { name: 'Users', exact: true }).count() === 0, 'Unexpected admin entry');
    await page.getByRole('combobox', { name: 'Theme', exact: true }).selectOption('dark');
    assert(await page.evaluate(() => document.documentElement.dataset.theme) === 'dark', 'Theme did not apply');
    await page.getByRole('combobox', { name: 'Language', exact: true }).selectOption('zh');
    await page.getByRole('heading', { name: '通用', exact: true }).waitFor();
    await page.getByRole('combobox', { name: '语言', exact: true }).selectOption('en');
    await page.getByRole('combobox', { name: 'Theme', exact: true }).selectOption('light');
    const cases = [];
    for (const width of [1280, 820, 390]) {
      await page.setViewportSize({ width, height: 844 });
      await page.screenshot({ animations: 'disabled', path: path.join(output, `settings-fixture-${width}.png`) });
      const geometry = await page.evaluate(() => {
        const foot = document.querySelector('.sidebar-foot').getBoundingClientRect();
        return { width: innerWidth, scrollWidth: document.documentElement.scrollWidth, foot: { left: foot.left, bottom: foot.bottom } };
      });
      assert(geometry.width === width && geometry.scrollWidth <= width, `Horizontal overflow at ${width}: ${JSON.stringify(geometry)}`);
      assert(geometry.foot.left < 30 && geometry.foot.bottom <= 844 && geometry.foot.bottom >= 780, 'Account is not bottom left');
      await page.locator('.sidebar-account > summary').click();
      for (const name of ['Security', 'My access', 'Model & account']) {
        assert(await page.locator('.sidebar-account').getByRole('link', { name, exact: true }).isVisible(), `Missing account action ${name}`);
      }
      assert(await page.locator('.sidebar-account').getByRole('button', { name: 'Sign out', exact: true }).isVisible(), 'Sign out missing');
      const menu = await page.locator('.sidebar-account .user-menu-panel').boundingBox();
      assert(menu && menu.x >= 0 && menu.x + menu.width <= width && menu.y >= 0 && menu.y + menu.height <= 844, 'Account menu out of viewport');
      await page.screenshot({ animations: 'disabled', path: path.join(output, `settings-fixture-menu-${width}.png`) });
      await page.keyboard.press('Escape');
      assert(await page.locator('.sidebar-account').getAttribute('open') === null, 'Escape did not close account');
      cases.push({ ...geometry, menu });
    }
    await page.setViewportSize({ width: 1280, height: 844 });
    await nav.getByRole('link', { name: 'Planning & tasks', exact: true }).click();
    await page.getByRole('button', { name: 'Task overview', exact: true }).click();
    await page.getByRole('region', { name: 'Task overview', exact: true }).waitFor();
    await page.keyboard.press('Escape');
    assert(await page.getByRole('region', { name: 'Task overview', exact: true }).count() === 0, 'Planning drawer did not close');
    await nav.getByRole('link', { name: 'General', exact: true }).click();
    await page.getByRole('combobox', { name: 'Theme', exact: true }).selectOption('system');
    assert(await page.evaluate(() => document.documentElement.hasAttribute('data-theme')) === false, 'System theme did not restore');
    assert(pageErrors.length === 0, `Page errors: ${pageErrors.join('; ')}`);
    const report = { live: liveStatus, fixtureOnly: true, cases, pageErrors,
      checked: ['settings navigation', 'theme', 'language', 'planning drawer', 'bottom account', 'account actions', 'menu bounds', 'no writes'] };
    fs.writeFileSync(path.join(output, 'settings-fixture-verification.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report));
    await context.close();
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
