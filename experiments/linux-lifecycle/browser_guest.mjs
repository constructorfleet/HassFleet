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
  const source = template.replace("__PHASE__", phase).replace("__PASSWORD__", password);
  return new Script(`(${source})`).runInNewContext({ URL });
}

async function run() {
  const [runId] = process.argv.slice(2);
  if (process.platform !== "linux" || process.getuid() === 0 || !/^[0-9a-f]{8}$/.test(runId ?? "")) {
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
  try {
    const page = await browser.newPage();
    const operations = captureOperations(page);
    await page.goto(ORIGIN, { waitUntil: "domcontentloaded" });
    for (phase of ["onboard", "install", "configure", "start", "logs", "stop", "remove", "catalog-reset"]) {
      const field = page.locator("supervisor-app-config ha-selector-boolean").getByRole("switch");
      if (phase === "configure") {
        await page.getByText("Configuration", { exact: true }).first().click();
        if (await field.getAttribute("aria-checked") !== "false") {
          throw new Error("The native certificate option did not start disabled");
        }
        console.log("BROWSER OPTION before require_certificate=false");
      }

      const fn = buildAssertion(template, phase, password);
      const result = await fn(page);
      if (result?.phase !== phase || result.passed !== true) {
        throw new Error("Native browser assertion did not complete");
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
    const summary = error.message.split("\n", 1)[0].replaceAll(password, "[lab credential]");
    throw new Error(`Browser phase ${phase}: ${summary}`);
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
