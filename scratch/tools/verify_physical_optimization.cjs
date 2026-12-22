// 用实际 Edge 渲染正式组件夹具；不访问模型或业务写端点。
const path = require('node:path');
const fs = require('node:fs');
let playwright;
for (const entry of process.env.PATH.split(path.delimiter)) {
  try { playwright = require(path.resolve(entry, '..', 'playwright')); break; } catch (error) { if (error.code !== 'MODULE_NOT_FOUND') throw error; }
}
if (!playwright) throw new Error('Playwright is unavailable');
const assert = (condition, message) => { if (!condition) throw new Error(message); };
(async () => {
  const browser = await playwright.chromium.launch({ channel: 'msedge', headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 844 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto('http://127.0.0.1:5174/optimization-check.html');
    await page.getByText('Plan v1', { exact: true }).waitFor();
    const cases = [];
    for (const width of [1280, 820, 390]) {
      await page.setViewportSize({ width, height: 844 });
      await page.screenshot({ animations: 'disabled', path: `.qoder/physical-agent-fixture-${width}.png` });
      const geometry = await page.evaluate(() => {
        const panel = document.querySelector('.physical-optimization-workspace').getBoundingClientRect();
        return { width: innerWidth, scrollWidth: document.documentElement.scrollWidth, panel: { left: panel.left, right: panel.right, width: panel.width }, composerVisible: document.querySelector('.physical-agent-composer').getBoundingClientRect().bottom <= innerHeight };
      });
      assert(geometry.width === width && geometry.scrollWidth <= width, `Overflow: ${JSON.stringify(geometry)}`);
      assert(geometry.panel.left >= 0 && geometry.panel.right <= width + 1 && geometry.composerVisible, `Panel or composer out of viewport: ${JSON.stringify(geometry)}`);
      await page.getByRole('button', { name: 'Expand review', exact: true }).click();
      await page.getByRole('button', { name: 'Dock', exact: true }).click();
      await page.getByRole('button', { name: 'Classic experiments', exact: true }).click();
      await page.getByRole('button', { name: 'New experiment', exact: true }).waitFor();
      await page.getByRole('button', { name: 'Agent', exact: true }).click();
      await page.getByText('Plan v1', { exact: true }).waitFor();
      cases.push(geometry);
    }
    assert(!errors.length, errors.join('; '));
    const report = { fixtureOnly: true, cases, errors, checked: ['actual viewport', 'no overflow', 'composer visible', 'expand/dock', 'classic retained', 'plan restored'] };
    fs.writeFileSync('.qoder/physical-agent-ui-verification.json', JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
