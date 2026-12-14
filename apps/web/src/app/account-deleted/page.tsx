import type { Metadata } from "next";
import { SignOutButton } from "@/features/auth/SignOutButton";

export const metadata: Metadata = { title: "Account deleted · FitPilot AI" };

// Neutral page (neither /app nor an auth page) so the proxy never redirects away from it. Reached
// when a sign-in still works but the FitPilot account behind it was deleted (FR-01).
export default function AccountDeletedPage() {
  return (
    <main className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-4 px-4 py-16">
      <h1 className="text-2xl font-semibold tracking-tight">This account was deleted</h1>
      <p className="text-muted">
        Your FitPilot account and its data were deleted, so there is nothing to show. Sign out to
        finish.
      </p>
      <SignOutButton />
    </main>
  );
}
