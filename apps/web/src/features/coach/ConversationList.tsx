"use client";

import type { CoachConversationSummary } from "@fitpilot/exercise-contracts";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { deleteConversationAction } from "./actions";
import { formatDate } from "./labels";

/** The member's saved conversations (newest activity first), each deletable. */
export function ConversationList({
  conversations,
  currentId,
}: {
  conversations: CoachConversationSummary[];
  currentId: string | null;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function remove(id: string) {
    setBusy(id);
    setError(null);
    const res = await deleteConversationAction(id).catch(() => null);
    setBusy(null);
    if (!res?.ok) {
      setError("We couldn't delete that conversation. Please try again.");
      return;
    }
    if (id === currentId) router.replace("/app/assistant");
    router.refresh();
  }

  if (conversations.length === 0) return null;
  return (
    <nav aria-labelledby="saved-chats-heading" className="flex flex-col gap-2">
      <h2 id="saved-chats-heading" className="font-semibold">
        Saved chats
      </h2>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <ul className="flex flex-col gap-2">
        {conversations.map((c) => (
          <li
            key={c.id}
            data-testid="coach-conversation"
            className="flex items-center justify-between gap-2 rounded-md border border-border p-2 text-sm"
          >
            <Link
              href={`/app/assistant?c=${c.id}`}
              aria-current={c.id === currentId ? "page" : undefined}
              className="min-w-0 flex-1 truncate underline"
            >
              {c.preview || "Conversation"}{" "}
              <span className="text-muted">· {formatDate(c.updated_at)}</span>
            </Link>
            <button
              type="button"
              disabled={busy === c.id}
              onClick={() => void remove(c.id)}
              aria-label={`Delete conversation from ${formatDate(c.updated_at)}`}
              className="rounded-md border border-border px-2 py-1 hover:bg-surface disabled:opacity-50"
            >
              Delete
            </button>
          </li>
        ))}
      </ul>
      <Link href="/app/assistant" className="text-sm font-medium underline">
        Start a new chat
      </Link>
    </nav>
  );
}
