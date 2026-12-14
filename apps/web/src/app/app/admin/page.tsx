import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { Analytics } from "@/features/gym-admin/Analytics";
import { AuditTrail } from "@/features/gym-admin/AuditTrail";
import { JoinCodeCard } from "@/features/gym-admin/JoinCodeCard";
import { MembersTable } from "@/features/gym-admin/MembersTable";
import { PlatformAdmin } from "@/features/gym-admin/PlatformAdmin";
import { SystemHealthLink } from "@/features/ops/SystemHealthLink";
import { getMe } from "@/lib/api";
import {
  getAuditPage,
  getGymAnalytics,
  getJoinCode,
  getMemberPage,
  listManagedGyms,
} from "@/lib/api-admin";

export const metadata: Metadata = { title: "Gym admin · FitPilot AI" };

/**
 * Gym admin and platform admin (FR-11, ADR-0016 §2). Everyone else gets "not found", like the API
 * (which checks every call again). A gym admin manages their one gym (M5: one gym per user).
 */
async function AdminContent() {
  await connection();
  const me = await getMe();
  if (me.role === "platform_admin") {
    const gyms = await listManagedGyms();
    if (gyms === null) notFound();
    return (
      <>
        <h1 className="text-2xl font-semibold tracking-tight">Admin</h1>
        <PlatformAdmin gyms={gyms} />
      </>
    );
  }
  if (me.role !== "gym_admin") notFound();
  const gyms = await listManagedGyms();
  if (gyms === null) notFound();
  const gym = gyms[0];
  if (!gym) {
    return (
      <>
        <h1 className="text-2xl font-semibold tracking-tight">Gym admin</h1>
        <p
          data-testid="no-managed-gym"
          className="rounded-xl border border-dashed border-border p-5"
        >
          You don&apos;t manage an active gym right now. A platform admin appoints gym admins.
        </p>
      </>
    );
  }
  const [code, page, analytics, audit] = await Promise.all([
    getJoinCode(gym.id),
    getMemberPage(gym.id),
    getGymAnalytics(gym.id),
    getAuditPage(gym.id),
  ]);
  if (!code || !page || !analytics || !audit) notFound();
  const names = new Map(page.members.map((m) => [m.user_id, m.display_name]));
  return (
    <>
      <JoinCodeCard gymId={gym.id} gymName={gym.name} joinCode={code.join_code} />
      <Analytics analytics={analytics} />
      <MembersTable gymId={gym.id} members={page.members} total={page.total} selfId={me.id} />
      <AuditTrail
        gymId={gym.id}
        events={audit.events}
        nextBefore={audit.next_before}
        names={names}
      />
    </>
  );
}

export default function AdminPage() {
  return (
    <div className="flex flex-col gap-6">
      <Suspense
        fallback={
          <p role="status" className="text-muted">
            Loading…
          </p>
        }
      >
        <AdminContent />
      </Suspense>
      <Suspense>
        <SystemHealthLink />
      </Suspense>
    </div>
  );
}
