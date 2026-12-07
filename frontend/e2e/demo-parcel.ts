// The guided demo's parcel (Survey 35, Jejuri, chosen on SEED 42's records: see app/page.tsx), found as the page finds it.
import type { Page } from "@playwright/test";

export async function demoParcel(page: Page): Promise<number> {
  const hits: { id: number; survey_no: string }[] = await (
    await page.request.get("/api/v1/parcels/search?q=Jejuri%2035")
  ).json();
  return hits.find((hit) => hit.survey_no === "35")!.id;
}
