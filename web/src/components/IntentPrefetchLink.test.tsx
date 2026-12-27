// @vitest-environment jsdom

import { cleanup, fireEvent, render } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, expect, it, vi } from "vitest";

import IntentPrefetchLink from "./IntentPrefetchLink";

vi.mock("next/link", () => ({
  default: ({ prefetch, ...props }: ComponentProps<"a"> & { prefetch: boolean | null }) => (
    <a {...props} data-prefetch={prefetch === null ? "auto" : "off"} />
  ),
}));

afterEach(cleanup);

function navigationLink() {
  return render(<IntentPrefetchLink href="/signals">Signals</IntentPrefetchLink>).getByRole("link");
}

it("stops prefetching after a hover unless the link still has focus", () => {
  const link = navigationLink();
  expect(link.dataset.prefetch).toBe("off");
  fireEvent.mouseEnter(link);
  expect(link.dataset.prefetch).toBe("auto");
  fireEvent.mouseLeave(link);
  expect(link.dataset.prefetch).toBe("off");
  fireEvent.focus(link);
  fireEvent.mouseEnter(link);
  fireEvent.mouseLeave(link);
  expect(link.dataset.prefetch).toBe("auto");
  fireEvent.blur(link);
  expect(link.dataset.prefetch).toBe("off");
});

it("preserves hover when focus moves away", () => {
  const link = navigationLink();
  fireEvent.mouseEnter(link);
  fireEvent.focus(link);
  fireEvent.blur(link);
  expect(link.dataset.prefetch).toBe("auto");
});

it.each(["touchCancel", "touchEnd"] as const)("clears touch intent on %s", (finish) => {
  const link = navigationLink();
  fireEvent.touchStart(link);
  expect(link.dataset.prefetch).toBe("auto");
  fireEvent[finish](link);
  expect(link.dataset.prefetch).toBe("off");
});
