import type { UserEvent } from "@testing-library/user-event";

/**
 * Press Tab (or Shift+Tab) until `target` has focus, as a keyboard-only user would, and fail if it
 * is never reached: the control must be in the tab order (WCAG 2.1.1).
 */
export async function tabTo(user: UserEvent, target: Element, { max = 60, back = false } = {}) {
  for (let i = 0; i < max; i++) {
    if (document.activeElement === target) return;
    await user.tab({ shift: back });
  }
  if (document.activeElement !== target) {
    const name = target.getAttribute("aria-label") ?? target.textContent ?? target.tagName;
    throw new Error(`"${name.trim()}" is not reachable with Tab`);
  }
}
