import { connection } from "next/server";
import { exportAccount } from "@/lib/api-account";

/**
 * "Download my data" (FR-01): the member's export as a JSON file. Same-origin, behind the session
 * proxy like everything under /app; never cached.
 */
export async function GET(): Promise<Response> {
  await connection(); // per request, never prerendered at build time
  const data = await exportAccount();
  const day = data.exported_at.slice(0, 10);
  return new Response(`${JSON.stringify(data, null, 2)}\n`, {
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Content-Disposition": `attachment; filename="fitpilot-data-${day}.json"`,
      "Cache-Control": "no-store",
    },
  });
}
