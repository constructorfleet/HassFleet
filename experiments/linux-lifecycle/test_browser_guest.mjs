import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { test } from "node:test";
import { buildAssertion, captureOperations, authorizedHttpTrial } from "./browser_guest.mjs";

test("captures only the matched native Supervisor action and its submitted setting", () => {
  const page = new EventEmitter();
  const socket = new EventEmitter();
  const operations = captureOperations(page);
  page.emit("websocket", socket);
  socket.emit("framesent", { payload: JSON.stringify({
    id: 9, type: "supervisor/api", method: "post",
    endpoint: "/addons/core_mosquitto/options",
    data: { options: { require_certificate: true } },
  }) });
  socket.emit("framereceived", { payload: '{"id":8,"type":"result","success":true}' });
  assert.equal(operations.size, 0);
  socket.emit("framereceived", { payload: Buffer.from('[{"id":9,"type":"result","success":true}]') });
  assert.deepEqual(operations.get("/addons/core_mosquitto/options"), {
    success: true, data: { options: { require_certificate: true } },
  });
});

test("the reused native fixture can resolve its catalog path in the VM context", async () => {
  const fixture = `async (page) => ({
    phase: "__PHASE__",
    catalog: new URL("/config/apps/available", page.url()).pathname,
  })`;
  const result = await buildAssertion(fixture, "install", "unused")({
    url: () => "http://127.0.0.1:18123/",
  });
  assert.equal(result.phase, "install");
  assert.equal(result.catalog, "/config/apps/available");
});

test("confirms only the approved lab HTTP port and listener values", () => {
  assert.equal(authorizedHttpTrial(["18123", "127.0.0.1, 10.0.14.50"], "10.0.14.50"), true);
  assert.equal(authorizedHttpTrial(["18123", "0.0.0.0"], "10.0.14.50"), false);
  assert.equal(authorizedHttpTrial(["18123", "127.0.0.1, 10.0.14.50", "Yes"], "10.0.14.50"), false);
  assert.equal(authorizedHttpTrial(["80"], "10.0.14.50"), false);
});
