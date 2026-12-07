// The top bar's links, for every spec: inline from 1024 px, in the menu below (opened here first).
import type { Page } from "@playwright/test";

export async function barLinks(page: Page) {
  const menu = page.getByRole("button", { name: "Menu" });
  if (await menu.isVisible()) {
    await menu.click();
    return page.getByRole("navigation", { name: "Menu" }).getByRole("link");
  }
  return page.getByRole("navigation", { name: "Main" }).getByRole("link");
}

export async function openScreen(page: Page, name: string) {
  await (await barLinks(page)).filter({ hasText: new RegExp(`^${name}$`) }).click();
}
