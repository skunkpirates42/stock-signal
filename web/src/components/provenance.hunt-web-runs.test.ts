import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import ProvenanceBand, { type ProvenanceBandProps } from "./ProvenanceBand";

function render(props: ProvenanceBandProps) {
  const [statement] = renderToStaticMarkup(createElement(ProvenanceBand, props)).split("</p>");
  return statement.replaceAll("&amp;", "&");
}

it.each([
  ["live", "/?source=all&from=2026-03-01&to=2026-04-01"],
  ["all", "/?from=2026-03-01&to=2026-04-01"],
] as const)("keeps the closed dates when it leaves the %s view", (source, target) => {
  const range = { from: "2026-03-01", to: "2026-04-01" };
  expect(render({ source, nClosed: 3, nLiveClosed: 3, range })).toContain(`href="${target}"`);
});

it.each([
  ["live", "/?source=all"],
  ["all", "/"],
] as const)("links to the whole other view from an undated %s view", (source, target) => {
  expect(render({ source, nClosed: 3, nLiveClosed: 3 })).toContain(`href="${target}"`);
});

it.each([
  [0, 0, "0 trades. "],
  [28, 0, "28 trades, none recorded as live"],
  [28, 5, "28 trades, 5 recorded as live"],
  [5, 5, "5 trades, all recorded as live"],
])("counts live trades instead of claiming a blend: %i closed, %i live", (closed, live, text) => {
  const statement = render({ source: "all", nClosed: closed, nLiveClosed: live });
  expect(statement).toContain(text);
  expect(statement).not.toContain("replay");
});
