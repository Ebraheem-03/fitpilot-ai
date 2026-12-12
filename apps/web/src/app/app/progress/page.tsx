import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";
import { Adjustments } from "@/features/dashboard/Adjustments";
import { ProgressView } from "@/features/dashboard/ProgressView";
import { PROGRESS_INTRO, PROGRESS_TITLE, WEEKS_OPTIONS } from "@/features/dashboard/labels";
import { PendingProposals } from "@/features/plans/PendingProposals";
import { listExercises } from "@/lib/api";
import { listProposals } from "@/lib/api-plans";
import { getAdjustments, getProgress } from "@/lib/api-progress";
import { buildExerciseIndex } from "../_lib/exercise-index";

export const metadata: Metadata = { title: "Your progress · FitPilot AI" };

const DEFAULT_WEEKS = 8;

function weeksFrom(raw: string | string[] | undefined): number {
  const value = Number.parseInt(typeof raw === "string" ? raw : "", 10);
  return (WEEKS_OPTIONS as readonly number[]).includes(value) ? value : DEFAULT_WEEKS;
}

async function ProgressContent({ searchParams }: Pick<PageProps<"/app/progress">, "searchParams">) {
  await connection();
  const weeks = weeksFrom((await searchParams).weeks);
  const [progress, adjustments, catalogue, proposals] = await Promise.all([
    getProgress(weeks),
    getAdjustments(),
    listExercises(),
    listProposals(),
  ]);
  const index = buildExerciseIndex(catalogue);
  const names = new Map([...index].map(([id, entry]) => [id, entry.name]));
  // The rule-based proposal waiting for the member is decided here with the same buttons as on
  // the plan page; the sessions it cites are listed under "Suggested changes" above it.
  const mine = proposals.filter((p) => p.source === "adjustment_rule");

  return (
    <>
      <Adjustments adjustments={adjustments} names={names} />
      <PendingProposals proposals={mine} exercises={index} />
      <ProgressView progress={progress} names={names} />
    </>
  );
}

export default function ProgressPage({ searchParams }: PageProps<"/app/progress">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{PROGRESS_TITLE}</h1>
        <p className="mt-1 text-muted">{PROGRESS_INTRO}</p>
      </div>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <ProgressContent searchParams={searchParams} />
      </Suspense>
    </div>
  );
}
