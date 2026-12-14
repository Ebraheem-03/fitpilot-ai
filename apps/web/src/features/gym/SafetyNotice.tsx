import { SAFETY_NOTICE } from "@/lib/gym-labels";

/** The fixed line for pain or discomfort. Not medical advice; never generated. */
export function SafetyNotice() {
  return (
    <p
      role="note"
      data-testid="safety-notice"
      className="rounded-lg border border-danger p-3 text-sm font-medium"
    >
      {SAFETY_NOTICE}
    </p>
  );
}
