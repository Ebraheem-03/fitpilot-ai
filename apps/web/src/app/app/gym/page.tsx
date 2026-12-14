import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";
import { AskTrainer } from "@/features/gym/AskTrainer";
import { JoinGymForm } from "@/features/gym/JoinGymForm";
import { MyGymCard } from "@/features/gym/MyGymCard";
import { MyRequests } from "@/features/gym/MyRequests";
import { getMyGym, listMyEscalations } from "@/lib/api-gym";
import { openRequest } from "./open-request";

export const metadata: Metadata = { title: "Your gym · FitPilot AI" };

/** The member's gym (FR-11): join one with its code, or see yours, your trainer and your requests. */
async function GymContent() {
  await connection();
  const membership = await getMyGym();
  if (!membership) return <JoinGymForm />;
  const requests = await listMyEscalations();
  const reachable = membership.trainer !== null && membership.status === "active";
  return (
    <>
      <MyGymCard membership={membership} />
      {reachable && (
        <AskTrainer
          gymId={membership.gym_id}
          trainerName={membership.trainer?.display_name ?? null}
          open={openRequest(requests, membership.gym_id)}
        />
      )}
      <MyRequests requests={requests} />
    </>
  );
}

export default function GymPage() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Your gym</h1>
        <p className="mt-1 text-muted">
          Join your gym so its trainers can look after your training.
        </p>
      </div>
      <Suspense
        fallback={
          <p role="status" className="text-muted">
            Loading your gym…
          </p>
        }
      >
        <GymContent />
      </Suspense>
    </div>
  );
}
