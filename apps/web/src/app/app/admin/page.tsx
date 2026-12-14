import { Suspense } from "react";
import { SystemHealthLink } from "@/features/ops/SystemHealthLink";
import { RolePlaceholder } from "@/features/shell/RolePlaceholder";

export default function AdminPage() {
  return (
    <div className="flex flex-col gap-4">
      <Suspense>
        <RolePlaceholder allowed={["gym_admin", "platform_admin"]} title="Gym admin" />
      </Suspense>
      <Suspense>
        <SystemHealthLink />
      </Suspense>
    </div>
  );
}
