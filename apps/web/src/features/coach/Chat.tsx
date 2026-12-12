"use client";

import { COACH_LIMITS, type CoachMessage } from "@fitpilot/exercise-contracts";
import { useRouter } from "next/navigation";
import { useRef, useState, useTransition } from "react";
import { sendCoachMessageAction } from "./actions";
import { sendErrorMessage } from "./labels";
import { MessageView } from "./MessageView";
import type { SendResult } from "./state";

const EXAMPLES = [
  "What is on Monday?",
  "Summarize my last workout",
  "Why does my plan have these exercises?",
];

/**
 * The chat. One idempotency key per message, kept until an answer comes back: a retry after a
 * failure sends the same key, so it can't produce two answers or two proposals. With saving on,
 * the first answer opens the saved conversation (the URL changes, so a reload shows it); with
 * saving off, the exchange lives only on this page.
 */
export function Chat({
  conversationId,
  initialMessages,
  saving,
}: {
  conversationId: string | null;
  initialMessages: CoachMessage[];
  saving: boolean;
}) {
  const router = useRouter();
  const [messages, setMessages] = useState<CoachMessage[]>(initialMessages);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [unsaved, setUnsaved] = useState(false);
  const [pending, startTransition] = useTransition();
  const key = useRef<{ key: string; text: string } | null>(null);

  function send(message: string) {
    const trimmed = message.trim();
    if (!trimmed || pending) return;
    if (key.current === null || key.current.text !== trimmed) {
      key.current = { key: crypto.randomUUID(), text: trimmed };
    }
    const attempt = key.current.key;
    setError(null);
    startTransition(async () => {
      const result: SendResult = await sendCoachMessageAction({
        key: attempt,
        message: trimmed,
        conversationId,
      }).catch(() => ({ status: "error", code: "unknown", retryAfterS: null }) as const);
      if (result.status === "error") {
        // a key the server won't accept again is dropped, so "send again" makes a fresh one
        if (result.code === "idempotency_key_reused") key.current = null;
        setError(sendErrorMessage(result.code, result.retryAfterS));
        return;
      }
      key.current = null;
      const { reply } = result;
      setMessages((m) => [...m, reply.member_message, reply.assistant_message]);
      setText("");
      setUnsaved(!reply.stored);
      if (reply.stored && reply.conversation_id !== conversationId) {
        router.replace(`/app/assistant?c=${reply.conversation_id}`, { scroll: false });
      }
    });
  }

  return (
    <section aria-labelledby="chat-heading" className="flex flex-col gap-4">
      <h2 id="chat-heading" className="sr-only">
        Chat with the coach
      </h2>
      {messages.length === 0 ? (
        <div
          data-testid="coach-empty"
          className="rounded-xl border border-dashed border-border p-5"
        >
          <p>
            Ask about your plan, your saved workouts or an exercise in the library. The coach can
            suggest a change to your plan; you decide on your plan page.
          </p>
          <ul className="mt-3 flex flex-wrap gap-2">
            {EXAMPLES.map((example) => (
              <li key={example}>
                <button
                  type="button"
                  onClick={() => setText(example)}
                  className="rounded-full border border-border px-3 py-1 text-sm hover:bg-surface"
                >
                  {example}
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <ol className="flex flex-col gap-3" data-testid="coach-messages">
          {messages.map((m, i) => (
            <MessageView key={m.id ?? `local-${i}`} message={m} />
          ))}
        </ol>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
        className="flex flex-col gap-2"
        aria-busy={pending}
      >
        <label htmlFor="coach-input" className="font-medium">
          Your message
        </label>
        <textarea
          id="coach-input"
          name="message"
          value={text}
          maxLength={COACH_LIMITS.messageLength}
          rows={3}
          onChange={(e) => setText(e.target.value)}
          className="rounded-md border border-border bg-background p-2"
        />
        <div>
          <button
            type="submit"
            disabled={pending || text.trim().length === 0}
            className="rounded-md bg-brand px-4 py-2 font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60"
          >
            {pending ? "The coach is thinking…" : "Send"}
          </button>
        </div>
        <div role="status" aria-live="polite" data-testid="coach-status">
          {error && (
            <p className="text-danger" data-testid="coach-error">
              {error}
            </p>
          )}
          {!error && unsaved && (
            <p className="text-sm text-muted" data-testid="coach-unsaved">
              {saving
                ? "That exchange was not saved. Messages about health are never saved, and nothing is saved into a chat deleted while the coach was answering."
                : "Not saved: saving chats is off, so this chat disappears when you leave the page."}
            </p>
          )}
        </div>
      </form>
    </section>
  );
}
