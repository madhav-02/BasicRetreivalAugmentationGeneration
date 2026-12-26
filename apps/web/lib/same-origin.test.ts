import assert from "node:assert/strict";
import { test } from "node:test";
import { isSameOrigin } from "./same-origin.ts";

const HOST = "localhost:3000";

const allowed: [string, Record<string, string>][] = [
  ["this app's page", { host: HOST, origin: `http://${HOST}`, "sec-fetch-site": "same-origin" }],
  ["a page load typed by the user", { host: HOST, "sec-fetch-site": "none" }],
  ["a command-line tool", { host: "127.0.0.1:3000" }],
  ["an IPv6 address", { host: "[::1]:3000", origin: "http://[::1]:3000" }],
];

const refused: [string, Record<string, string>][] = [
  ["another website", { host: HOST, origin: "https://evil.example" }],
  ["another local app", { host: HOST, origin: "http://localhost:5000" }],
  ["a sandboxed frame", { host: HOST, origin: "null" }],
  ["another site, without an origin", { host: HOST, "sec-fetch-site": "cross-site" }],
  ["a different local port, without an origin", { host: HOST, "sec-fetch-site": "same-site" }],
  ["a name pointed at this computer", { host: "evil.example:3000", origin: "http://evil.example:3000" }],
  ["a lookalike name", { host: "localhost.evil.example" }],
  ["no host", {}],
];

for (const [name, headers] of allowed) {
  test(`allows ${name}`, () => assert.equal(isSameOrigin(new Headers(headers)), true));
}
for (const [name, headers] of refused) {
  test(`refuses ${name}`, () => assert.equal(isSameOrigin(new Headers(headers)), false));
}

test("online, only its own address works", (t) => {
  process.env.APP_URL = "https://beta.example";
  t.after(() => delete process.env.APP_URL);
  const from = (host: string, origin: string) => isSameOrigin(new Headers({ host, origin }));
  assert.equal(from("beta.example", "https://beta.example"), true);
  assert.equal(from("beta.example", "http://beta.example"), false);
  assert.equal(from("beta.example", "https://prod.example"), false);
  assert.equal(from("prod.example", "https://prod.example"), false);
  assert.equal(from(HOST, `http://${HOST}`), false);
});
