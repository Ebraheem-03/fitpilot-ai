import Link from "next/link";
import { connection } from "next/server";
import { getMe } from "@/lib/api";

/** A link to /app/admin/system, rendered for platform admins only (cosmetic; the API gates it). */
export async function SystemHealthLink() {
  await connection();
  const me = await getMe();
  if (me.role !== "platform_admin") return null;
  return (
    <p>
      <Link
        href="/app/admin/system"
        className="font-medium text-brand underline-offset-4 hover:underline"
      >
        System health
      </Link>
    </p>
  );
}
