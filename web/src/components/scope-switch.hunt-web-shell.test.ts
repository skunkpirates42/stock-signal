import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, expect, it, vi } from "vitest";

const location = vi.hoisted(() => ({ pathname: "/", search: "" }));

vi.mock("next/navigation", () => ({
  usePathname: () => location.pathname,
  useSearchParams: () => new URLSearchParams(location.search),
}));

import SideRail from "./SideRail";

function scopeLink(label: "Live" | "All") {
  const markup = renderToStaticMarkup(createElement(SideRail));
  const tag = markup.match(new RegExp(`<a [^>]*>(?=${label}</a>)`))?.[0];
  const href = tag?.match(/href="([^"]*)"/)?.[1].replaceAll("&amp;", "&");
  return new URL(href ?? "", "http://dashboard");
}

beforeEach(() => {
  location.pathname = "/";
  location.search = "";
});

it("keeps the closed-trade dates on the Overview when the scope changes", () => {
  location.search = "from=2026-06-01&to=2026-06-30";
  const all = scopeLink("All");
  expect(all.pathname).toBe("/");
  expect(Object.fromEntries(all.searchParams)).toEqual({
    from: "2026-06-01",
    to: "2026-06-30",
    source: "all",
  });

  location.search = "source=all&from=2026-06-01&to=2026-06-30";
  expect(Object.fromEntries(scopeLink("Live").searchParams)).toEqual({
    from: "2026-06-01",
    to: "2026-06-30",
  });
});

it("starts the other scope's signal search on its first page with the same filters", () => {
  location.pathname = "/signals";
  location.search = "ticker=PAGE&page=2&snapshot_id=875";
  expect(Object.fromEntries(scopeLink("All").searchParams)).toEqual({
    ticker: "PAGE",
    source: "all",
  });
});
