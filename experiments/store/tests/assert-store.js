async (page) => {
  await page.goto(new URL('/config/apps/available', page.url()).href);
  await page.getByText('Mosquitto broker', { exact: true }).first().waitFor({ timeout: 15_000 });
  const visible = await page.getByText('Mosquitto broker', { exact: true }).first().isVisible();
  if (!visible) throw new Error('The native app store never rendered the broker card');
  return { url: page.url(), mosquittoCardVisible: visible };
}
