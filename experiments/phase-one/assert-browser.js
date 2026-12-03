async (page) => {
  const phase = '__PHASE__';
  const origin = '__ORIGIN__';
  const slug = 'local_whoami';
  const appName = 'HassFleet synthetic whoami';
  const timeout = 45000;
  const appPath = `/config/app/${slug}`;
  const info = page.locator('supervisor-app-info');
  const controls = info.locator('ha-card.controls');
  const role = (parent, kind, name) => parent.getByRole(kind, { name, exact: true });
  const button = (parent, name) => role(parent, 'button', name);
  const click = (locator) => locator.click({ timeout });
  const visible = (locator) => locator.waitFor({ state: 'visible', timeout });
  const goto = (path) => page.goto(new URL(path, origin).href, { waitUntil: 'domcontentloaded', timeout });
  const version = (value) => info.getByText(`Current version: ${value}`, { exact: true });
  const findAppInStore = async () => {
    await goto('/config/apps/available');
    const card = page.locator('supervisor-apps-repository ha-card').filter({
      has: page.getByText(appName, { exact: true }),
    });
    await click(card);
    await page.waitForURL((url) => url.pathname === `${appPath}/info`, { timeout });
  };

  if (!/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(origin)) {
    throw new Error('The browser acceptance requires the disposable loopback listener');
  }

  switch (phase) {
    case 'onboard': {
      const password = '__PASSWORD__';
      await click(button(page, 'Create my smart home'));
      await role(page, 'textbox', 'Name*').fill('HassFleet Phase 1 lab', { timeout });
      await role(page, 'textbox', 'Username*').fill('lifecycle-lab', { timeout });
      await role(page, 'textbox', 'Password*').fill(password, { timeout });
      await role(page, 'textbox', 'Confirm password*').fill(password, { timeout });
      await click(button(page, 'Create account'));
      for (const _step of [1, 2, 3]) {
        await click(button(page, 'Next'));
      }
      await click(button(page, 'Finish'));
      await page.waitForURL((url) => url.origin === origin && !url.pathname.startsWith('/onboarding'), {
        timeout,
      });
      break;
    }
    case 'install':
      await findAppInStore();
      await click(button(info, 'Install'));
      await visible(version('1.10.4'));
      await visible(button(controls, 'Start'));
      break;
    case 'start':
      await click(button(controls, 'Start'));
      await visible(button(controls, 'Stop'));
      break;
    case 'logs': {
      const follow = page.waitForResponse((response) => {
        const url = new URL(response.url());
        return url.origin === origin && url.pathname === `/api/hassio/addons/${slug}/logs/follow`;
      }, { timeout });
      const [, response] = await Promise.all([
        click(page.locator(`hass-tabs-subpage a[href="${appPath}/logs"]`)),
        follow,
      ]);
      if (!response.ok()) {
        throw new Error('The native app log request failed');
      }
      await visible(page.locator('supervisor-app-log-tab').getByText(/Starting up on port 80/).first());
      break;
    }
    case 'restart': {
      await click(page.locator(`hass-tabs-subpage a[href="${appPath}/info"]`));
      const restart = button(controls, 'Restart');
      await click(restart);
      await restart.click({ trial: true, timeout });
      await visible(version('1.10.4'));
      break;
    }
    case 'recovered': {
      await page.reload({ waitUntil: 'domcontentloaded', timeout });
      await visible(version('1.10.4'));
      const update = button(info, 'Update');
      await click(update);
      const dialog = page.locator('ha-more-info-dialog more-info-update');
      await visible(dialog.getByText('1.10.4', { exact: true }));
      await visible(dialog.getByText('1.11.0', { exact: true }));
      await button(dialog, 'Update').click({ trial: true, timeout });
      break;
    }
    case 'update': {
      const dialog = page.locator('ha-more-info-dialog more-info-update');
      const backup = dialog.locator('ha-more-info-update-backup ha-switch').getByRole('switch');
      await visible(backup);
      if (await backup.getAttribute('aria-checked') === 'true') {
        await click(backup);
      }
      await click(button(dialog, 'Update'));
      await visible(version('1.11.0'));
      break;
    }
    case 'stop':
      await goto(`${appPath}/info`);
      await click(button(controls, 'Stop'));
      await visible(button(controls, 'Start'));
      break;
    case 'remove': {
      await click(button(controls, 'Menu'));
      await click(controls.locator('ha-dropdown-item').filter({ hasText: 'Uninstall' }));
      const dialog = page.locator('dialog-box');
      await click(button(dialog, 'Uninstall'));
      await page.waitForURL((url) => !url.pathname.startsWith(appPath), { timeout });
      break;
    }
    case 'catalog-reset':
      await findAppInStore();
      await visible(button(info, 'Install'));
      break;
    default:
      throw new Error('Unknown browser acceptance phase');
  }
  return { phase, passed: true };
}
