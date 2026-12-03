async (page) => {
  const origin = '__ORIGIN__';
  const ingressPath = '__INGRESS_PATH__';
  const corePassword = '__CORE_PASSWORD__';
  const dashboardPassword = '__DASHBOARD_PASSWORD__';
  const slug = 'a0d7b954_emqx';
  const appInfoPath = `/config/app/${slug}/info`;
  const timeout = 45000;
  const appInfo = page.locator('supervisor-app-info');
  const iframe = page.locator('ha-panel-app iframe');
  const dashboard = iframe.contentFrame();
  const overview = dashboard.locator('.overview .stats-grid-card');
  const sidebarItem = page.locator(`ha-sidebar #sidebar-panel-${slug}`);
  if (!/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(origin) ||
      !/^\/api\/hassio_ingress\/[A-Za-z0-9_-]{43}\/$/.test(ingressPath) ||
      !/^[A-Za-z0-9_-]{32}$/.test(corePassword)) {
    throw new Error('Expected the disposable Core listener and randomized owner credentials');
  }
  await page.route('**/*', (route) => {
    if (new URL(route.request().url()).origin !== origin) return route.abort();
    return route.continue();
  });
  const timeline = [];
  page.on('response', (response) => {
    const url = new URL(response.url());
    if (url.origin !== origin) return;
    const path = url.pathname.startsWith(ingressPath)
      ? '(ingress)/' + url.pathname.slice(ingressPath.length)
      : url.pathname.startsWith('/auth/') ? '(Core auth)' : url.pathname;
    if (path.startsWith('(ingress)/api/v5/') || path === '(ingress)/' || response.status() >= 400) {
      const queryKeys = Array.from(url.searchParams.keys()).join(',');
      timeline.push(`${response.request().method()} ${path} ${response.status()} ${queryKeys}`.trim());
    }
  });
  page.on('websocket', (socket) => {
    const requests = new Map();
    socket.on('framesent', ({ payload }) => {
      if (typeof payload !== 'string') return;
      const request = JSON.parse(payload);
      if (request.type === 'supervisor/api' && request.endpoint === `/addons/${slug}/options`) {
        requests.set(request.id, 'sidebar preference');
        timeline.push('Core WS sent sidebar preference');
      }
    });
    socket.on('framereceived', ({ payload }) => {
      if (typeof payload !== 'string') return;
      const response = JSON.parse(payload);
      if (requests.delete(response.id)) {
        timeline.push(`Core WS sidebar preference ${response.success === true ? 'accepted' : 'rejected'}`);
      }
    });
  });
  page.on('pageerror', (error) => {
    const message = error.message.split('\n', 1)[0]
      .replaceAll(ingressPath, '(ingress path)')
      .replaceAll(corePassword, '(password)')
      .replaceAll(dashboardPassword, '(password)');
    timeline.push(`${error.name}: ${message.slice(0, 160)}`);
  });
  const goto = (path) => page.goto(origin + path, { waitUntil: 'domcontentloaded', timeout });
  const cookies = () => page.context().cookies(origin + ingressPath);
  const ingressCookie = async () => (await cookies()).find((cookie) => cookie.name === 'ingress_session');
  const pathChange = (path) => page.waitForURL((url) => url.origin === origin && url.pathname === path, { timeout });
  const waitResponse = (path) => page.waitForResponse((response) => {
    const url = new URL(response.url());
    return response.ok() && url.origin === origin && url.pathname === path;
  }, { timeout });

  const openDashboard = async (control, path) => {
    if (await ingressCookie()) throw new Error('Expected no ingress cookie before the user action');
    await Promise.all([
      pathChange(path),
      waitResponse(ingressPath),
      control.click({ timeout }),
    ]);
    await iframe.waitFor({ state: 'visible', timeout });
    if (await iframe.getAttribute('src') !== ingressPath || !(await ingressCookie())) {
      throw new Error('Home Assistant did not open the native iframe with a new ingress session');
    }
  };

  const signIntoDashboard = async () => {
    const login = dashboard.locator('.local-login');
    await login.locator('input[autocomplete="username"]').fill('admin', { timeout });
    await login.locator('input[autocomplete="current-password"]').fill(dashboardPassword, { timeout });
    await Promise.all([
      waitResponse(ingressPath + 'api/v5/monitor_current'),
      overview.waitFor({ state: 'visible', timeout }),
      login.locator('button.btn-login').click({ timeout }),
    ]);
  };

  let step = 'Home Assistant sign-in';
  try {
    await goto(appInfoPath);
    const auth = page.locator('ha-auth-flow');
    await auth.locator('input[autocomplete="username"]').fill('ingress-lab', { timeout });
    await auth.locator('input[autocomplete="current-password"]').fill(corePassword, { timeout });
    await Promise.all([
      page.waitForURL((url) => url.origin === origin && !url.pathname.startsWith('/auth/'), { timeout }),
      auth.getByRole('button', { name: 'Log in', exact: true }).click({ timeout }),
    ]);
    await goto(appInfoPath);
    step = 'native Open Web UI';
    await openDashboard(appInfo.getByRole('button', { name: 'Open Web UI', exact: true }), `/app/${slug}`);
    step = 'embedded dashboard sign-in and Overview';
    await signIntoDashboard();
    console.log('PASS native Open Web UI opened EMQX Overview in the Home Assistant iframe');

    step = 'native Show in sidebar';
    await goto(appInfoPath);
    const row = appInfo.locator('ha-row-item').filter({ has: page.getByText('Show in sidebar', { exact: true }) });
    const toggle = row.locator('ha-switch');
    const checked = () => toggle.evaluate((element) => element.checked);
    step = 'native sidebar switch rendering';
    await toggle.waitFor({ state: 'visible', timeout });
    if (await checked() || await sidebarItem.isVisible()) {
      throw new Error('The native sidebar entry should be disabled initially');
    }
    step = 'native sidebar switch click';
    await toggle.click({ timeout });
    step = 'native sidebar registration';
    await sidebarItem.waitFor({ state: 'visible', timeout });
    await page.context().clearCookies({ name: 'ingress_session' });
    step = 'native EMQX sidebar link';
    await openDashboard(sidebarItem, `/${slug}`);
    const needsLogin = await Promise.race([
      dashboard.locator('.local-login').waitFor({ state: 'visible', timeout }).then(() => true),
      overview.waitFor({ state: 'visible', timeout }).then(() => false),
    ]);
    if (needsLogin) await signIntoDashboard();
    console.log('PASS native EMQX sidebar shortcut opened the dashboard with a fresh Core session');

    step = 'native sidebar removal';
    await goto(appInfoPath);
    await toggle.waitFor({ state: 'visible', timeout });
    if (!(await checked())) {
      throw new Error('The sidebar setting did not survive navigation');
    }
    await toggle.click({ timeout });
    await sidebarItem.waitFor({ state: 'hidden', timeout });
    await page.reload({ waitUntil: 'domcontentloaded', timeout });
    await toggle.waitFor({ state: 'visible', timeout });
    if (await checked() || await sidebarItem.isVisible()) {
      throw new Error('The sidebar setting or shortcut did not stay disabled');
    }
    console.log('PASS native sidebar toggle removed the EMQX shortcut after reload');
  } catch (error) {
    throw new Error(`${error.name} during ${step}\n${timeline.slice(-25).join('\n')}`);
  }
  return { phase: 'dashboard', passed: true };
}
