import type { ReferralReason } from "@fitpilot/exercise-contracts";
import { REFERRAL_LABELS } from "./labels";

/** Shown instead of a plan when the member needs a qualified professional (ADR-0013 §5). */
export function ReferralNotice({
  reasons,
  message,
}: {
  reasons: ReferralReason[];
  message: string;
}) {
  return (
    <section
      aria-labelledby="referral-heading"
      data-testid="meal-referral"
      className="rounded-xl border border-border bg-surface p-5"
    >
      <h2 id="referral-heading" className="font-semibold">
        Please talk to a qualified professional
      </h2>
      <p className="mt-1">{message}</p>
      <ul className="mt-2 list-disc pl-5 text-sm text-muted">
        {reasons.map((r) => (
          <li key={r}>{REFERRAL_LABELS[r]}</li>
        ))}
      </ul>
      <p className="mt-2 text-sm text-muted">
        No meal plan was made, and your answers were not saved.
      </p>
    </section>
  );
}
