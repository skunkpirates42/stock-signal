// @vitest-environment jsdom

import { createElement, StrictMode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ResponseShapeError } from "@/lib/parse";

const location = vi.hoisted(() => ({ search: "" }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(location.search),
}));

import ErrorPage from "./error";

afterEach(() => {
  cleanup();
  location.search = "";
  vi.restoreAllMocks();
});

it.each([
  [new TypeError("secret token in rendering message"), "unexpected"],
  [new ResponseShapeError("private account payload", "number"), "schema"],
  [new SyntaxError("raw JSON body"), "json"],
])("uses a neutral fallback and sanitized diagnostics", (error, category) => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  Object.assign(error, { digest: "abc123" });
  const retry = vi.fn();
  const view = render(createElement(ErrorPage, { error, retry }));
  expect(view.container.textContent).toContain("This dashboard view could not be loaded");
  expect(view.container.textContent).not.toContain("Flask API");
  expect(view.container.textContent).not.toContain(error.message);
  expect(view.container.textContent).toContain(`Failure category: ${category}`);
  expect(view.container.textContent).toContain("Error reference: abc123");
  expect(log.mock.calls).toEqual([
    ["web_failure", { resource: "route", category, reference: "abc123" }],
  ]);
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(retry).toHaveBeenCalledOnce();
  view.rerender(createElement(ErrorPage, { error, retry }));
  expect(log).toHaveBeenCalledOnce();
});

it("omits an unsafe reference without exposing it in markup or logs", () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  const error = Object.assign(new Error("private details"), { digest: "Authorization: secret\n" });
  const view = render(createElement(ErrorPage, { error, retry: vi.fn() }));
  expect(view.container.textContent).not.toContain("Error reference:");
  expect(JSON.stringify(log.mock.calls)).not.toContain("secret");
});

it("gives way to the page of a new query, but not to a repeated render of the failed one", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const props = { error: new Error("API down"), retry: vi.fn() };
  location.search = "ticker=PAGE&page=2";
  const view = render(createElement(ErrorPage, props));
  view.rerender(createElement(ErrorPage, { ...props }));
  expect(props.retry).not.toHaveBeenCalled();
  location.search = "ticker=PAGE";
  view.rerender(createElement(ErrorPage, { ...props }));
  expect(props.retry).toHaveBeenCalledOnce();
  location.search = "ticker=PAGE&page=2";
  view.rerender(createElement(ErrorPage, { ...props }));
  expect(props.retry).toHaveBeenCalledTimes(2);
});

it("loads the page again when Back returns to an old failure, but not after a new one", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const show = (error: Error) => {
    const retry = vi.fn();
    render(createElement(StrictMode, null, createElement(ErrorPage, { error, retry })));
    return retry;
  };
  const failure = new Error("API down");
  expect(show(failure)).not.toHaveBeenCalled();
  cleanup();
  expect(show(failure)).toHaveBeenCalledOnce();
  cleanup();
  expect(show(new Error("API still down"))).not.toHaveBeenCalled();
});
