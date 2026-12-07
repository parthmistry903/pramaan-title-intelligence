// Signs in once per role for the whole run; specs that are not about signing in reuse these sessions. Every local
// browser shares one address, so the login rate limit (10 a minute, NFR-8) must cover the suite: these 2 sign-ins
// plus shell.spec's 8.
import { expect, test as setup } from "@playwright/test";
import { session } from "./sessions";

for (const role of ["analyst", "buyer"] as const) {
  setup(`sign in as ${role}`, async ({ request }) => {
    const response = await request.post("/api/v1/auth/login", {
      data: { email: `${role}@pramaan.demo`, password: "pramaan-demo" },
    });
    expect(response.ok()).toBeTruthy();
    await request.storageState({ path: session(role) });
  });
}
