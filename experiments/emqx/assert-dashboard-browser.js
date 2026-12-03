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
  await page.goto(origin + ingressPath, { waitUntil: 'domcontentloaded', timeout });
  const login = page.locator('.local-login');
  await login.locator('input[autocomplete="username"]').fill('admin', { timeout });
  await login.locator('input[autocomplete="current-password"]').fill(password, { timeout });
  const overview = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return response.ok() && url.origin === origin &&
      url.pathname === ingressPath + 'api/v5/monitor_current';
  }, { timeout });
  await login.locator('button.btn-login').click({ timeout });
  await Promise.all([
    overview,
    page.locator('.overview .stats-grid-card').waitFor({ state: 'visible', timeout }),
  ]);
  return { phase: 'dashboard', passed: true };
}
