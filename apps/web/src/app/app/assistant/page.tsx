import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";
import { Chat } from "@/features/coach/Chat";
import { ChatConsent } from "@/features/coach/ChatConsent";
import { ConversationList } from "@/features/coach/ConversationList";
import { MessageView } from "@/features/coach/MessageView";
import { getChatConsent, getConversation, listConversations } from "@/lib/api-coach";

export const metadata: Metadata = { title: "Ask the coach · FitPilot AI" };

async function Assistant({ searchParams }: Pick<PageProps<"/app/assistant">, "searchParams">) {
  await connection();
  const consent = await getChatConsent();
  if (consent === null) {
    return (
      <p
        data-testid="coach-needs-profile"
        className="rounded-xl border border-dashed border-border p-5"
      >
        Set up your{" "}
        <Link href="/app/onboarding" className="font-medium underline">
          training profile
        </Link>{" "}
        first, then the coach can answer from your plan and workouts.
      </p>
    );
  }
  const raw = (await searchParams).c;
  const requested = typeof raw === "string" ? raw : null;
  const [conversations, conversation] = await Promise.all([
    listConversations(),
    requested ? getConversation(requested) : Promise.resolve(null),
  ]);

  return (
    <>
      <ChatConsent consent={consent} hasSaved={conversations.length > 0} />
      <ConversationList conversations={conversations} currentId={conversation?.id ?? null} />
      {requested && !conversation && (
        <p data-testid="coach-conversation-missing" className="text-sm text-muted">
          That conversation isn&apos;t available. It may have been deleted or be older than 90 days.
          You can start a new chat below.
        </p>
      )}
      {conversation && !consent.active ? (
        <section className="flex flex-col gap-3" aria-label="Saved conversation">
          <p className="text-sm text-muted" data-testid="coach-read-only">
            Saving is off, so this saved conversation can&apos;t be continued.{" "}
            <Link href="/app/assistant" className="font-medium underline">
              Start a new chat
            </Link>
          </p>
          <ol className="flex flex-col gap-3" data-testid="coach-messages">
            {conversation.messages.map((m) => (
              <MessageView key={m.id} message={m} />
            ))}
          </ol>
        </section>
      ) : (
        <Chat
          key={conversation?.id ?? "new"}
          conversationId={conversation?.id ?? null}
          initialMessages={conversation?.messages ?? []}
          saving={consent.active}
        />
      )}
    </>
  );
}

export default function AssistantPage({ searchParams }: PageProps<"/app/assistant">) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Ask the coach</h1>
        <p className="mt-1 text-muted">
          Answers come from your profile, your current plan, your saved workouts and the approved
          exercise library. The coach can suggest a change to your plan, but only you can accept it.
          It can&apos;t give medical advice.
        </p>
      </div>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Assistant searchParams={searchParams} />
      </Suspense>
    </div>
  );
}
