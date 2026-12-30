"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import Link from "next/link";
import { Maximize2, MessageCircle, Send, Trash2, X } from "lucide-react";

import { useChat } from "@/lib/useChat";
import { AnalystReply } from "@/components/chat/AnalystReply";
import { useChatViewport } from "./useChatViewport";

const SUGGESTIONS = [
  "What's the AI decision on gold right now?",
  "Any big news releases coming up?",
  "What does premium/discount mean?",
];

export function ChatWidget() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const { messages, loading, error, sendMessage, clearConversation } = useChat();
  const scrollRef = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const visible = open && pathname !== "/assistant";
  const panel = useChatViewport<HTMLDialogElement>(visible);

  useEffect(() => {
    const dialog = panel.current;
    if (!visible || !dialog || dialog.open) return;
    if (window.matchMedia("(max-width: 639px), (max-height: 500px)").matches) {
      dialog.showModal();
    } else {
      dialog.show();
    }
    dialog.querySelector<HTMLButtonElement>("[data-close]")?.focus({ preventScroll: true });
  }, [visible, panel]);

  useEffect(() => {
    if (!visible) return;
    const frame = requestAnimationFrame(() => {
      scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
    });
    return () => cancelAnimationFrame(frame);
  }, [messages, loading, visible]);

  // The full-page assistant already shows this same conversation —
  // no need for the floating version on top of it too.
  if (pathname === "/assistant") return null;

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!input.trim() || loading) return;
    const text = input;
    setInput("");
    sendMessage(text);
  }

  return (
    <>
      {open && (
        <dialog
          ref={panel}
          id="assistant-widget"
          aria-labelledby="assistant-widget-title"
          className="chat-panel fixed z-50 m-0 flex-col rounded-xl border border-border bg-panel p-0 text-ink shadow-xl open:flex backdrop:bg-black/60"
          onKeyDown={(e) => {
            if (e.key === "Escape" && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.close();
            }
          }}
          onClose={() => {
            setOpen(false);
            trigger.current?.focus({ preventScroll: true });
          }}
        >
          <div className="flex shrink-0 items-center justify-between border-b border-border px-2 py-1 sm:px-3">
            <h2 id="assistant-widget-title" className="pl-1 font-display text-sm font-medium text-ink">Research Assistant</h2>
            <div className="flex shrink-0 items-center">
              <Link href="/assistant" onClick={() => setOpen(false)} aria-label="Open full assistant page" className="grid h-11 w-11 place-items-center rounded text-muted hover:bg-bg hover:text-ink">
                <Maximize2 size={15} aria-hidden="true" />
              </Link>
              {messages.length > 0 && (
                <button
                  type="button"
                  onClick={clearConversation}
                  aria-label="Clear conversation"
                  className="grid h-11 w-11 place-items-center rounded text-muted hover:bg-bg hover:text-ink"
                >
                  <Trash2 size={15} aria-hidden="true" />
                </button>
              )}
              <button
                type="button"
                data-close
                onClick={() => panel.current?.close()}
                aria-label="Close chat"
                className="grid h-11 w-11 place-items-center rounded text-muted hover:bg-bg hover:text-ink"
              >
                <X size={18} aria-hidden="true" />
              </button>
            </div>
          </div>

          <div ref={scrollRef} role="log" aria-label="Conversation" className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain px-3 py-3 [overflow-wrap:anywhere]">
            {messages.length === 0 && (
              <div className="space-y-3">
                <p className="text-sm text-muted">
                  Ask about current signals, AI decisions, or upcoming releases. Not financial advice.
                </p>
                <div className="flex flex-wrap gap-2">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      onClick={() => sendMessage(s)}
                      className="min-h-11 max-w-full rounded-full border border-border px-3 py-1.5 text-xs text-muted hover:border-gold hover:text-ink"
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((m, i) => (
              <div key={i} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                <div
                  className={`min-w-0 max-w-[90%] rounded px-3 py-2 text-sm ${
                    m.role === "user" ? "bg-gold/10 text-ink" : "bg-bg text-ink"
                  }`}
                >
                  {m.role==="assistant"?<AnalystReply text={m.content}/>:<span className="whitespace-pre-wrap break-words">{m.content}</span>}
                </div>
              </div>
            ))}

            {loading && <div className="text-xs text-muted">Thinking…</div>}
            {error && <div className="text-xs text-negative">{error}</div>}
          </div>

          <form onSubmit={handleSubmit} className="flex shrink-0 items-center gap-2 border-t border-border p-2 sm:p-3">
            <input
              type="text"
              aria-label="Ask the research assistant"
              enterKeyHint="send"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask a question…"
              disabled={loading}
              className="h-11 min-w-0 flex-1 rounded border border-border bg-bg px-3 py-2 text-base sm:text-sm text-ink outline-none focus:border-gold disabled:opacity-50"
            />
            <button
              type="submit"
              disabled={loading || !input.trim()}
              aria-label="Send message"
              className="flex h-11 w-11 shrink-0 items-center justify-center rounded bg-gold text-bg disabled:opacity-50"
            >
              <Send size={16} aria-hidden="true" />
            </button>
          </form>
        </dialog>
      )}

      <button
        ref={trigger}
        aria-haspopup="dialog"
        aria-expanded={visible}
        aria-controls={visible ? "assistant-widget" : undefined}
        type="button"
        onClick={() => open ? panel.current?.close() : setOpen(true)}
        aria-label={open ? "Close AI assistant" : "Open AI assistant"}
        className="chat-launcher fixed z-50 flex h-12 w-12 items-center justify-center rounded-full bg-gold text-bg shadow-lg transition-transform hover:scale-105 sm:right-6"
      >
        {open ? <X size={22} aria-hidden="true" /> : <MessageCircle size={22} aria-hidden="true" />}
      </button>
    </>
  );
}
