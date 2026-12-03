async (page) => {
  const origin = '__ORIGIN__';
  const ingressPath = '__INGRESS_PATH__';
  const session = '__INGRESS_SESSION__';
  const password = '__DASHBOARD_PASSWORD__';
  const timeout = 45000;
  if (!/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(origin) ||
      !/^\/api\/hassio_ingress\/[A-Za-z0-9_-]{43}\/$/.test(ingressPath) ||
      !/^[A-Za-z0-9_-]{43}$/.test(session)) {
    throw new Error('Expected the disposable Core listener and a Core ingress session');
  }
  await page.route("**/*", (route) => {
    if (new URL(route.request().url()).origin !== origin) return route.abort();
    return route.continue();
  });
  await page.context().addCookies([{
    name: 'ingress_session',
    value: session,
    url: origin,
    sameSite: 'Strict',
  }]);
  const timeline = [];
  page.on('response', (response) => {
    const url = new URL(response.url());
    if (url.origin !== origin) return;
    const path = url.pathname.startsWith(ingressPath)
      ? url.pathname.slice(ingressPath.length)
      : '(outside dashboard prefix)';
    if (path.startsWith('api/v5/') || response.status() >= 400) {
      timeline.push(`${response.request().method()} ${path} ${response.status()}`);
    }
  });
  page.on('pageerror', (error) => {
    const message = error.message.split('\n', 1)[0]
      .replaceAll(ingressPath, '(ingress path)')
      .replaceAll(session, '(session)')
      .replaceAll(password, '(password)');
    timeline.push(`${error.name}: ${message.slice(0, 160)}`);
  });
  try {
    await page.goto(origin + ingressPath, { waitUntil: 'domcontentloaded', timeout });
    const login = page.locator('.local-login');
    await login.locator('input[autocomplete="username"]').fill('admin', { timeout });
    await login.locator('input[autocomplete="current-password"]').fill(password, { timeout });
    await Promise.all([
      page.waitForResponse((response) => {
        const url = new URL(response.url());
        return response.ok() && url.origin === origin &&
          url.pathname === ingressPath + 'api/v5/monitor_current';
      }, { timeout }),
      page.locator('.overview .stats-grid-card').waitFor({ state: 'visible', timeout }),
      login.locator('button.btn-login').click({ timeout }),
    ]);
  } catch (error) {
    throw new Error(`${error.name} during dashboard rendering\n${timeline.slice(-25).join('\n')}`);
  }
  return { phase: 'dashboard', passed: true };
}
