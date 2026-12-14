import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { SystemHealthView } from "@/features/ops/SystemHealthView";
import { getMe } from "@/lib/api";
import { getSystemHealth } from "@/lib/api-admin";

export const metadata: Metadata = { title: "System health · FitPilot AI" };

/** Platform admins only (FR-13). The API enforces it (404 for everyone else); so does this page. */
async function SystemHealthContent() {
  await connection();
  const me = await getMe();
  if (me.role !== "platform_admin") notFound();
  const health = await getSystemHealth();
  if (health === null) notFound();
  return <SystemHealthView health={health} />;
}

export default function SystemHealthPage() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">System health</h1>
        <p className="mt-1 text-muted">
          Requests, AI generation and pose-tracking reliability, as counts and timings only.
        </p>
      </div>
      <Suspense
        fallback={
          <p role="status" className="text-muted">
            Loading system health…
          </p>
        }
      >
        <SystemHealthContent />
      </Suspense>
    </div>
  );
}
