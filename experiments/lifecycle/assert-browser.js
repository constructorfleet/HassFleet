async (page) => {
  const role = (kind, name) => page.getByRole(kind, { name, exact: true });
  const wait = (locator) => locator.waitFor({ state: 'visible', timeout: 30000 });
  const phase = '__PHASE__';
  if (phase === 'onboard') {
    await role('button', 'Create my smart home').click();
    await role('textbox', 'Name*').fill('HassFleet lifecycle lab');
    await role('textbox', 'Username*').fill('lifecycle-lab');
    const password = '__PASSWORD__';
    await role('textbox', 'Password*').fill(password);
    await role('textbox', 'Confirm password*').fill(password);
    await role('button', 'Create account').click();
    for (const _step of [1, 2, 3]) {
      await role('button', 'Next').click({ timeout: 30000 });
    }
    await role('button', 'Finish').click();
  }
  if (phase === 'install') {
    await page.goto(new URL('/config/apps/available', page.url()).href);
    await page.getByText('Mosquitto broker', { exact: true }).first().click();
    await role('button', 'Install').click();
    await wait(role('button', 'Start'));
  }
  if (phase === 'configure') {
    await page.getByText('Configuration', { exact: true }).first().click();
    const label = page.getByText('Require client TLS certificate', { exact: true });
    await wait(label);
    await page.locator('supervisor-app-config ha-selector-boolean').getByRole('switch').press('Space');
    await role('button', 'Save').click();
  }
  if (phase === 'start') {
    await page.getByText('Info', { exact: true }).first().click();
    await role('button', 'Start').click();
    await wait(role('button', 'Stop'));
  }
  if (phase === 'logs') {
    await page.getByText('Log', { exact: true }).first().click();
    await wait(page.getByText(/Starting mosquitto MQTT broker/).first());
  }
  if (phase === 'stop') {
    await page.getByText('Info', { exact: true }).first().click();
    await role('button', 'Stop').click();
    await wait(role('button', 'Start'));
  }
  if (phase === 'remove') {
    const controls = page.locator('supervisor-app-info ha-card.controls');
    await controls.getByRole('button', { name: 'Menu', exact: true }).click();
    await controls.locator('ha-dropdown-item').filter({ hasText: 'Uninstall' }).click();
    const dialog = page.locator('dialog-box');
    await dialog.getByRole('button', { name: 'Uninstall', exact: true }).click();
    await dialog.waitFor({ state: 'hidden', timeout: 30000 });
  }
  if (phase === 'catalog-reset') {
    await page.goto(new URL('/config/apps/available', page.url()).href);
    await page.getByText('Mosquitto broker', { exact: true }).first().click();
    await wait(role('button', 'Install'));
  }
  return { phase, passed: true };
}
