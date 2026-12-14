import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { EscalationQueue } from "@/features/trainer/EscalationQueue";
import { MemberList } from "@/features/trainer/MemberList";
import { RaiseEscalation } from "@/features/trainer/RaiseEscalation";
import { getMe } from "@/lib/api";
import { listTrainerEscalations, listTrainerMembers } from "@/lib/api-trainer";

export const metadata: Metadata = { title: "My members · FitPilot AI" };

/** The trainer's members and escalation queue (FR-11). Anyone else: not found, like the API. */
async function TrainerContent() {
  await connection();
  const me = await getMe();
  if (me.role !== "trainer") notFound();
  const [members, escalations] = await Promise.all([
    listTrainerMembers(),
    listTrainerEscalations(),
  ]);
  if (members === null || escalations === null) notFound();
  const names = new Map(members.map((m) => [m.member_id, m.display_name]));
  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">My members</h1>
        <p className="mt-1 text-muted">
          The members assigned to you: their training only, never their nutrition or chats.
        </p>
      </div>
      <EscalationQueue escalations={escalations} names={names} />
      <MemberList members={members} />
      <RaiseEscalation members={members} />
    </>
  );
}

export default function TrainerPage() {
  return (
    <div className="flex flex-col gap-6">
      {/* the heading renders after the role check, so nobody else sees a trainer page */}
      <Suspense
        fallback={
          <p role="status" className="text-muted">
            Loading your members…
          </p>
        }
      >
        <TrainerContent />
      </Suspense>
    </div>
  );
}
