import assert from "node:assert/strict";
import { test } from "node:test";
import { loginCookie, loginPath, safeNext } from "./login.ts";

test("only the login cookie is passed on", () => {
  assert.equal(loginCookie("theme=dark; session=abc; my_session=x"), "session=abc");
  assert.equal(loginCookie("__Host-session=abc"), "__Host-session=abc");
  assert.equal(loginCookie("theme=dark"), null);
  assert.equal(loginCookie(null), null);
});

test("logging in returns to the page you wanted", () => {
  const page = "/?chat=1&x=2";
  const address = new URL(loginPath(page), "http://localhost:3000");
  assert.equal(address.pathname, "/login");
  assert.equal(safeNext(address.searchParams.get("next")), page);
});

test("logging in never leads to another website", () => {
  for (const next of [
    "https://evil.example",
    "//evil.example",
    "/\\evil.example",
    "/\t/evil.example",
    "/.//evil.example",
    "javascript:alert(1)",
    ["/"],
    undefined,
  ]) {
    assert.equal(safeNext(next), "/", String(next));
  }
});
