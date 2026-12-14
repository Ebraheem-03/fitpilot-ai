import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { ProgressView } from "@/features/dashboard/ProgressView";
import { PlanView } from "@/features/plans/PlanView";
import { RaiseEscalation } from "@/features/trainer/RaiseEscalation";
import { RecentWorkouts } from "@/features/trainer/RecentWorkouts";
import { TrainerChangePlan } from "@/features/trainer/TrainerChangePlan";
import { TrainerPlanVersions } from "@/features/trainer/TrainerPlanVersions";
import { SummaryView } from "@/features/workouts/SummaryView";
import { getMe, listExercises } from "@/lib/api";
import { getTrainerMember } from "@/lib/api-trainer";
import {
  MEMBERSHIP_STATUS_LABELS,
  TRAINER_PLAN_STATUS_LABELS,
  formatDate,
  nameOrFallback,
} from "@/lib/gym-labels";
import { buildExerciseIndex } from "../../../_lib/exercise-index";

export const metadata: Metadata = { title: "Member · FitPilot AI" };

/**
 * One assigned member (FR-11, FR-10, FR-02): plan, versions, recent workouts and progress, and the
 * trainer's "Change plan". The API answers 404 for anyone not assigned; so does this page.
 */
async function MemberContent({ params }: Pick<PageProps<"/app/trainer/members/[id]">, "params">) {
  await connection();
  const me = await getMe();
  if (me.role !== "trainer") notFound();
  const detail = await getTrainerMember((await params).id);
  if (!detail) notFound();
  const catalogue = await listExercises();
  const index = buildExerciseIndex(catalogue);
  const names = new Map([...index].map(([id, entry]) => [id, entry.name]));
  const { member, current_plan: plan } = detail;
  const name = nameOrFallback(member.display_name);

  return (
    <>
      <header className="flex flex-col gap-1">
        <p>
          <Link href="/app/trainer" className="text-sm underline">
            Back to my members
          </Link>
        </p>
        <h1 className="text-2xl font-semibold tracking-tight">{name}</h1>
        <p className="text-muted" data-testid="trainer-member-facts">
          {MEMBERSHIP_STATUS_LABELS[member.membership_status]} · assigned since{" "}
          {formatDate(member.assigned_at)} · {member.sessions_last_30_days} workouts in the last 30
          days · {TRAINER_PLAN_STATUS_LABELS[member.plan_status]}
        </p>
      </header>

      <section aria-labelledby="member-plan-heading" className="flex flex-col gap-4">
        <h2 id="member-plan-heading" className="text-lg font-semibold">
          Current plan
          {plan && <span className="font-normal text-muted"> · version {plan.version}</span>}
        </h2>
        {plan?.plan ? (
          <>
            <TrainerChangePlan
              memberId={member.member_id}
              memberName={name}
              plan={plan.plan}
              names={names}
              swapOptions={catalogue.map((e) => ({ id: e.id, name: e.name }))}
            />
            <PlanView plan={plan.plan} exercises={index} />
          </>
        ) : (
          <p
            className="rounded-xl border border-dashed border-border p-5"
            data-testid="no-member-plan"
          >
            {member.plan_status === "needs_review"
              ? `${name}'s latest generated plan failed the checks, so there is no current plan to change.`
              : `${name} has no plan yet.`}
          </p>
        )}
      </section>

      <TrainerPlanVersions versions={detail.plan_versions} />
      <RecentWorkouts
        sessions={detail.recent_sessions}
        detail={(session) => (
          <SummaryView
            summary={session}
            names={Object.fromEntries(names)}
            noteLabel={`${name}'s note`}
          />
        )}
      />
      <section aria-labelledby="member-progress-heading" className="flex flex-col gap-3">
        <h2 id="member-progress-heading" className="text-lg font-semibold">
          Progress, last {detail.progress.weeks} weeks
        </h2>
        <ProgressView progress={detail.progress} names={names} viewer="trainer" />
      </section>
      <RaiseEscalation members={[member]} />
    </>
  );
}

export default function TrainerMemberPage({ params }: PageProps<"/app/trainer/members/[id]">) {
  return (
    <div className="flex flex-col gap-8">
      <Suspense
        fallback={
          <p role="status" className="text-muted">
            Loading…
          </p>
        }
      >
        <MemberContent params={params} />
      </Suspense>
    </div>
  );
}
