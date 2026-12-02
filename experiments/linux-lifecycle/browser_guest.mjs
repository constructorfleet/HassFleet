import { access, readFile } from "node:fs/promises";
import { readFileSync } from "node:fs";
import { setTimeout as delay } from "node:timers/promises";
import { pathToFileURL } from "node:url";
import { Script } from "node:vm";

const ORIGIN = "http://127.0.0.1:18123";
const APP = "/addons/core_mosquitto";
const ACTIONS = new Map([
  ["install", APP + "/install"],
  ["configure", APP + "/options"],
  ["start", APP + "/start"],
  ["stop", APP + "/stop"],
  ["remove", APP + "/uninstall"],
]);

function messages(payload) {
  try {
    const parsed = JSON.parse(String(payload));
    return Array.isArray(parsed) ? parsed : [parsed];
  } catch {
    return [];
  }
}

export function captureOperations(page) {
  const endpoints = new Set(ACTIONS.values());
  const operations = new Map();
  page.on("websocket", (socket) => {
    const pending = new Map();
    socket.on("framesent", ({ payload }) => {
      for (const message of messages(payload)) {
        if (
          message?.type === "supervisor/api" &&
          message.method === "post" &&
          endpoints.has(message.endpoint)
        ) {
          pending.set(message.id, message);
        }
      }
    });
    socket.on("framereceived", ({ payload }) => {
      for (const message of messages(payload)) {
        const request = pending.get(message?.id);
        if (request && message.type === "result") {
          pending.delete(message.id);
          operations.set(request.endpoint, {
            success: message.success === true,
            data: request.data,
          });
        }
      }
    });
  });
  return operations;
}

async function waitFor(predicate, seconds) {
  const deadline = Date.now() + seconds * 1000;
  do {
    const outcome = await predicate();
    if (outcome) {
      return outcome;
    }
    await delay(200);
  } while (Date.now() < deadline);
  throw new Error("Timed out waiting for the verified guest or browser action");
}

async function awaitGate(path) {
  await waitFor(async () => {
    try {
      await access(path);
      return true;
    } catch (error) {
      if (error.code === "ENOENT") {
        return false;
      }
      throw error;
    }
  }, 360);
}

export function buildAssertion(template, phase, password) {
  const source = template.replace("__PHASE__", phase).replace("__PASSWORD__", password)
    .replace("    await page.getByText('Configuration', { exact: true }).first().click();\n", "")
    .replaceAll(
      "page.getByText('Mosquitto broker', { exact: true }).first()",
      "page.locator('supervisor-apps-repository ha-card').filter({ hasText: 'Mosquitto broker' })",
    );
  return new Script(`(${source})`).runInNewContext({ URL });
}

export function authorizedHttpTrial(values, managerIp) {
  const expected = new Set(["18123", `127.0.0.1, ${managerIp}`]);
  return values.includes("18123") && values.every((value) => expected.has(value));
}

async function confirmHttpTrial(page, managerIp) {
  const dialog = page.locator("dialog-http-pending-config");
  const confirm = dialog.getByRole("button", { name: "Confirm", exact: true });
  try {
    await confirm.waitFor({ state: "visible", timeout: 8000 });
  } catch (error) {
    if (error.name === "TimeoutError") {
      return;
    }
    throw error;
  }
  const values = (await dialog.locator("span.new").allTextContents()).map((value) => value.trim());
  if (!authorizedHttpTrial(values, managerIp)) {
    throw new Error("Unexpected changes in the stock HTTP configuration trial");
  }
  await confirm.click();
  await confirm.waitFor({ state: "hidden" });
  console.log("BROWSER PASS accepted the approved stock HTTP listener trial");
}

async function run() {
  const [runId, mode = "onboard", managerIp = "10.0.14.50"] = process.argv.slice(2);
  if (
    process.platform !== "linux" || process.getuid() === 0 ||
    !/^[0-9a-f]{8}$/.test(runId ?? "") || !["onboard", "login", "configure"].includes(mode)
  ) {
    throw new Error("Use the unprivileged account in the disposable Linux guest");
  }
  const root = `/var/tmp/hassfleet-browser-${runId}`;
  const packageDir = `${root}/package`;
  const manifest = JSON.parse(await readFile(`${packageDir}/package.json`, "utf8"));
  if (manifest.name !== "playwright-core" || manifest.version !== "1.62.0") {
    throw new Error("The pinned Playwright package is required");
  }
  const password = readFileSync(0, "utf8").trim();
  if (!/^[0-9a-f]{48}$/.test(password)) {
    throw new Error("Pipe the lab owner password through stdin");
  }
  const { chromium } = await import(pathToFileURL(`${packageDir}/index.mjs`));
  const template = await readFile(new URL("../lifecycle/assert-browser.js", import.meta.url), "utf8");
  const browser = await chromium.launch({
    executablePath: "/usr/bin/chromium",
    chromiumSandbox: true,
    headless: true,
  });
  let phase = "bootstrap";
  let page;
  try {
    page = await browser.newPage();
    const operations = captureOperations(page);
    await page.goto(ORIGIN, { waitUntil: "domcontentloaded" });
    const auth = mode === "onboard" ? "onboard" : "login";
    const install = mode === "configure" ? [] : ["install"];
    for (phase of [auth, ...install, "configure", "start", "logs", "stop", "remove", "catalog-reset"]) {
      const field = page.locator("supervisor-app-config ha-selector-boolean").getByRole("switch");
      if (phase === "configure") {
        await page.getByText("Configuration", { exact: true }).first().click();
        if (await field.getAttribute("aria-checked") !== "false") {
          throw new Error("The native certificate option did not start disabled");
        }
        console.log("BROWSER OPTION before require_certificate=false");
      }

      if (phase === "login") {
        await page.locator('ha-auth-flow input[name="username"]').fill("lifecycle-lab");
        await page.locator('ha-auth-flow input[type="password"]').fill(password);
        await page.getByRole("button", { name: "Log in", exact: true }).click();
      } else {
        const fn = buildAssertion(template, phase, password);
        const result = await fn(page);
        if (result?.phase !== phase || result.passed !== true) {
          throw new Error("Native browser assertion did not complete");
        }
      }

      if (phase === "onboard" || phase === "login") {
        await page.getByRole("link", { name: /Settings/ }).first().waitFor({
          state: "visible",
          timeout: 45000,
        });
        await confirmHttpTrial(page, managerIp);
        if (mode === "configure") {
          await page.goto(ORIGIN + "/config/app/core_mosquitto/info");
        }
      }
      if (ACTIONS.has(phase)) {
        const result = await waitFor(() => operations.get(ACTIONS.get(phase)), 35);
        if (!result.success) {
          throw new Error("Stock Core rejected the native lifecycle action");
        }
        if (phase === "configure") {
          if (await field.getAttribute("aria-checked") !== "true" || result.data?.options?.require_certificate !== true) {
            throw new Error("The submitted native certificate option was not true");
          }
          console.log("BROWSER OPTION saved require_certificate=true via accepted Core WebSocket");
        }
      }

      console.log(`BROWSER PASS ${phase}`);
      if (ACTIONS.has(phase)) {
        await awaitGate(`${root}/gates/${phase}`);
      }
    }
  } catch (error) {
    const path = page ? new URL(page.url()).pathname : "/";
    const lineLimit = ["onboard", "login"].includes(phase) ? 1 : 16;
    const summary = error.message.split("\n").slice(0, lineLimit).join("\n")
      .replaceAll(password, "[lab credential]");
    throw new Error(`Browser phase ${phase} at ${path}: ${summary}`);
  } finally {
    await browser.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  run().catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
