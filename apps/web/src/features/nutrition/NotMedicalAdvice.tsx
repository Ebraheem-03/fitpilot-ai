/** FR-08: the plan is general guidance; situations needing a professional are referred. */
export function NotMedicalAdvice() {
  return (
    <aside
      data-testid="not-medical-advice"
      aria-label="Not medical advice"
      className="rounded-xl border border-border bg-surface p-4 text-sm"
    >
      <p className="font-semibold">Not medical or dietary advice</p>
      <p className="mt-1 text-muted">
        Meal plans here are general guidance built from approved recipes. Energy and nutrient
        figures are estimates, shown as ranges. If you have a medical condition, are pregnant or
        breastfeeding, or have had an eating disorder, talk to your doctor or a registered dietitian
        instead.
      </p>
    </aside>
  );
}
