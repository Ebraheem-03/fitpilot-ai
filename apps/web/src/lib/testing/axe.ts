import axe from "axe-core";
import { expect } from "vitest";

/**
 * Run axe-core over a rendered component (jsdom). Colour contrast needs real layout and the
 * landmark rules need the whole page, so those run in the Playwright specs instead
 * (`@axe-core/playwright`); everything else (names, labels, roles, ARIA, lists, tables) runs here.
 */
export async function expectNoAxeViolations(container: Element): Promise<void> {
  const results = await axe.run(container, {
    rules: {
      "color-contrast": { enabled: false },
      region: { enabled: false },
      "landmark-one-main": { enabled: false },
      "page-has-heading-one": { enabled: false },
    },
  });
  const found = results.violations.map(
    (v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`,
  );
  expect(found).toEqual([]);
}
