"use client";
import React, { useEffect, useRef, useState } from "react";
import { CornerDownLeft } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  ChatBubble,
  ChatBubbleAvatar,
  ChatBubbleMessage,
} from "@/components/ui/chat-bubble";
import { ChatInput } from "@/components/ui/chat-input";
import { ChatMessageList } from "@/components/ui/chat-message-list";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiFetch } from "@/lib/api";
import { useWorkspace } from "@/context/WorkspaceContext";

const WELCOME =
  "I only answer from PDFs you analyse on the left — not general knowledge. Upload files, click Analyse, then ask about those documents.";

const NOTICE = {
  no_documents: {
    title: "No documents indexed",
    hint: "Upload PDFs on the left and click Analyse first.",
  },
  no_match: {
    title: "Not found in your PDFs",
    hint: "Try another wording, or ask about a value, date, name, or symbol printed in the file.",
  },
  validation_fail: {
    title: "Not found in your PDFs",
    hint: "That answer was not supported by the indexed files.",
  },
  missing_file: {
    title: "That file is not indexed",
    hint: "Use the exact filename, or analyse the PDF first.",
  },
  empty: {
    title: "Empty question",
    hint: "Type a question about the indexed documents.",
  },
  index_unavailable: {
    title: "Document index unavailable",
    hint: "Your files were not changed. Try again in a moment.",
  },
  indexed: {
    title: "Documents ready",
    hint: "Ask about anything printed in those files — amounts, dates, names, symbols, and so on.",
  },
  cleared: {
    title: "Document memory cleared",
    hint: "Analyse PDFs again before asking.",
  },
};

function kindFromStatus(status) {
  if (!status || status === "ok") return "answer";
  if (status === "error") return "error";
  return "notice";
}

function validationBadgeClass(status) {
  if (status === "PASS") return "text-green-700";
  if (status === "FAIL") return "text-red-700";
  return "text-amber-800";
}

function validationLabel(status) {
  if (status === "PASS") return "Grounded in your PDFs";
  if (status === "FAIL") return "Not grounded — hidden";
  if (status === "REVIEW") return "Check this answer";
  return null;
}

function bubbleClass(message) {
  if (message.sender === "user") return "";
  if (message.kind === "error") {
    return "w-full max-w-full min-w-0 border border-red-200 bg-red-50 text-red-900";
  }
  if (message.kind === "notice") {
    if (message.status === "indexed") {
      return "w-full max-w-full min-w-0 border border-green-200 bg-green-50 text-green-950";
    }
    if (message.status === "cleared") {
      return "w-full max-w-full min-w-0 border border-gray-200 bg-gray-50";
    }
    return "w-full max-w-full min-w-0 border border-amber-200 bg-amber-50 text-amber-950";
  }
  return "w-full max-w-full min-w-0";
}

function historyForApi(messages) {
  return messages
    .filter((m) => m.kind === "user" || m.kind === "answer")
    .map((m) => ({
      role: m.sender === "user" ? "user" : "ai",
      content: m.content,
    }));
}

export default function ChatInterface() {
  const { indexedFiles, isIndexed, indexSession, clearSession, isIndexing, signOut } =
    useWorkspace();
  const [messages, setMessages] = useState([
    {
      id: "welcome",
      content: WELCOME,
      sender: "ai",
      kind: "welcome",
    },
  ]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const messagesEndRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, isLoading]);

  useEffect(() => {
    if (indexSession === 0) return;
    const list = indexedFiles.join(", ");
    const count = indexedFiles.length;
    const noticeId = `indexed-${indexSession}`;
    setMessages((prev) => {
      if (prev.some((m) => m.id === noticeId)) return prev;
      return [
        ...prev,
        {
          id: noticeId,
          sender: "ai",
          kind: "notice",
          status: "indexed",
          content: `Indexed ${count} PDF${count === 1 ? "" : "s"}: ${list}. Ask about anything printed in these files, including short questions.`,
        },
      ];
    });
  }, [indexSession, indexedFiles]);

  useEffect(() => {
    if (clearSession === 0) return;
    const noticeId = `cleared-${clearSession}`;
    setMessages((prev) => {
      if (prev.some((m) => m.id === noticeId)) return prev;
      return [
        ...prev,
        {
          id: noticeId,
          sender: "ai",
          kind: "notice",
          status: "cleared",
          content:
            "Document memory was cleared. Upload and analyse PDFs again to ask questions.",
        },
      ];
    });
  }, [clearSession]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!input.trim() || isLoading || isIndexing) return;

    const question = input.trim();
    const userMessage = {
      id: Date.now(),
      content: question,
      sender: "user",
      kind: "user",
    };
    const history = historyForApi(messages);
    setMessages((prev) => [...prev, userMessage]);
    setInput("");

    if (!isIndexed) {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now() + 1,
          sender: "ai",
          kind: "notice",
          status: "no_documents",
          content:
            "I do not have any indexed documents yet. Upload a PDF on the left and click Analyse first, then ask about that file.",
        },
      ]);
      return;
    }

    setIsLoading(true);

    try {
      const response = await apiFetch("/api/query", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          question,
          chat_history: history,
        }),
      });

      if (!response.ok) {
        let detail = "The answer service is unavailable right now. Try again in a moment.";
        try {
          const errorData = await response.json();
          if (typeof errorData.detail === "string" && errorData.detail) detail = errorData.detail;
        } catch (_err) {
          /* keep the safe sentence */
        }
        if (response.status === 401 && !detail.toLowerCase().includes("api key")) {
          signOut();
        }
        throw new Error(detail);
      }

      if (!response.body) {
        throw new Error("This browser cannot stream the answer.");
      }

      const aiMessageId = Date.now() + 1;
      setMessages((prev) => [
        ...prev,
        {
          id: aiMessageId,
          content: "",
          sender: "ai",
          kind: "answer",
          sources: [],
          streaming: true,
        },
      ]);
      setIsLoading(false);

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let partialLine = "";
      let receivedText = false;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        const chunkStr =
          typeof value === "string"
            ? value
            : decoder.decode(value, { stream: true });
        const lines = (partialLine + chunkStr).split("\n");
        partialLine = lines.pop() || "";

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          const dataStr = line.substring(6).trim();
          if (!dataStr) continue;

          try {
            const data = JSON.parse(dataStr);

            setMessages((prev) =>
              prev.map((msg) => {
                if (msg.id !== aiMessageId) return msg;
                if (data.chunk) {
                  receivedText = true;
                  return {
                    ...msg,
                    content: msg.content + data.chunk,
                    streaming: false,
                    kind: data.status ? kindFromStatus(data.status) : msg.kind,
                    status: data.status || msg.status,
                  };
                }
                if (data.done) {
                  return {
                    ...msg,
                    content: data.replace_answer || msg.content,
                    sources: data.sources || [],
                    streaming: false,
                    kind: data.status ? kindFromStatus(data.status) : msg.kind,
                    status: data.status || msg.status,
                    validation: data.validation || null,
                  };
                }
                if (data.error) {
                  return {
                    ...msg,
                    content: data.error,
                    kind: "error",
                    status: "error",
                    streaming: false,
                  };
                }
                return msg;
              })
            );
          } catch (err) {
            console.error("Error parsing stream chunk", err, dataStr);
          }
        }
      }

      if (!receivedText) {
        setMessages((prev) =>
          prev.map((msg) => {
            if (msg.id !== aiMessageId) return msg;
            if (msg.content || msg.status === "error" || msg.status === "index_unavailable") {
              return { ...msg, streaming: false };
            }
            return {
              ...msg,
              kind: "error",
              status: "error",
              streaming: false,
              content: "The server returned an empty answer. Try again.",
            };
          })
        );
      }
    } catch (error) {
      console.error(error);
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now() + 2,
          content: error.message || "Could not reach the SmartScan API.",
          sender: "ai",
          kind: "error",
          status: "error",
        },
      ]);
      setIsLoading(false);
    }
  };

  const placeholder = isIndexing
    ? "Indexing PDFs — wait until Analyse finishes…"
    : isIndexed
      ? "Ask about amounts, dates, names, or symbols in the indexed PDFs…"
      : "Analyse a PDF first, then ask about it…";

  const composerLocked = isLoading || isIndexing;

  return (
    <div className="flex flex-col flex-1 min-h-[28rem] lg:min-h-0 h-full border border-gray-200 rounded-lg overflow-hidden bg-white">
      <div className="px-4 py-3 border-b bg-gray-50/80 shrink-0">
        {isIndexed ? (
          <>
            <p className="text-sm text-foreground font-medium">
              Answering from indexed files
            </p>
            {indexedFiles.length > 0 ? (
              <div className="flex flex-wrap gap-1.5 mt-2">
                {indexedFiles.map((name) => (
                  <span
                    key={name}
                    className="inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium bg-blue-50 text-blue-800 border border-blue-200"
                  >
                    {name}
                  </span>
                ))}
              </div>
            ) : (
              <p className="text-xs text-muted-foreground mt-1">
                Files are in memory. Analyse again to show names here.
              </p>
            )}
          </>
        ) : (
          <p className="text-sm text-muted-foreground">
            Index PDFs on the left, then ask a question here.
          </p>
        )}
      </div>

      <div className="flex-1 min-h-0 bg-background" aria-live="polite">
        <ChatMessageList className="h-full p-4">
          {messages.map((message) => {
            const notice = NOTICE[message.status];
            return (
              <ChatBubble
                key={message.id}
                variant={message.sender === "user" ? "sent" : "received"}
              >
                <ChatBubbleAvatar
                  className="h-8 w-8 shrink-0"
                  src={message.sender === "user" ? "/User.jpeg" : "/robot.jpeg"}
                  fallback={message.sender === "user" ? "U" : "AI"}
                />
                <ChatBubbleMessage
                  variant={message.sender === "user" ? "sent" : "received"}
                  isLoading={Boolean(message.streaming && !message.content)}
                  className={bubbleClass(message)}
                >
                  {message.sender === "ai" ? (
                    <div className="prose prose-sm max-w-none break-words text-sm">
                      {notice?.title && (
                        <p className="mb-1 text-xs font-semibold uppercase tracking-wide opacity-80">
                          {notice.title}
                        </p>
                      )}
                      <ReactMarkdown
                        remarkPlugins={[remarkGfm]}
                        components={{
                          table: ({ node, ...props }) => (
                            <div className="overflow-x-auto my-2 rounded-md border border-gray-200">
                              <table
                                className="w-full border-collapse text-left text-sm"
                                {...props}
                              />
                            </div>
                          ),
                          thead: ({ node, ...props }) => (
                            <thead
                              className="bg-gray-100 text-gray-900 border-b border-gray-200"
                              {...props}
                            />
                          ),
                          th: ({ node, ...props }) => (
                            <th
                              className="px-4 py-3 font-semibold text-xs uppercase tracking-wider whitespace-nowrap"
                              {...props}
                            />
                          ),
                          td: ({ node, ...props }) => (
                            <td
                              className="px-4 py-3 border-b border-gray-100 last:border-0"
                              {...props}
                            />
                          ),
                          p: ({ node, ...props }) => (
                            <p className="mb-2 last:mb-0 leading-relaxed" {...props} />
                          ),
                          ul: ({ node, ...props }) => (
                            <ul className="list-disc pl-5 mb-2 space-y-1" {...props} />
                          ),
                          ol: ({ node, ...props }) => (
                            <ol className="list-decimal pl-5 mb-2 space-y-1" {...props} />
                          ),
                          li: ({ node, ...props }) => <li {...props} />,
                          a: ({ node, ...props }) => (
                            <a
                              className="text-blue-600 hover:underline"
                              target="_blank"
                              rel="noopener noreferrer"
                              {...props}
                            />
                          ),
                          code: ({
                            node,
                            inline,
                            className,
                            children,
                            ...props
                          }) =>
                            inline ? (
                              <code
                                className="bg-gray-100 px-1 py-0.5 rounded text-xs font-mono text-red-500"
                                {...props}
                              >
                                {children}
                              </code>
                            ) : (
                              <code
                                className="block bg-gray-900 text-gray-100 p-2 rounded text-xs font-mono overflow-x-auto my-2"
                                {...props}
                              >
                                {children}
                              </code>
                            ),
                        }}
                      >
                        {message.content}
                      </ReactMarkdown>
                      {notice?.hint && (
                        <p className="mt-2 mb-0 text-xs opacity-80">{notice.hint}</p>
                      )}
                      {message.validation?.status &&
                        message.status !== "validation_fail" &&
                        validationLabel(message.validation.status) && (
                        <p
                          className={`mt-3 mb-0 text-xs font-medium ${validationBadgeClass(
                            message.validation.status
                          )}`}
                        >
                          {validationLabel(message.validation.status)}
                        </p>
                      )}
                    </div>
                  ) : (
                    message.content
                  )}

                  {message.sender === "ai" &&
                    message.sources &&
                    message.sources.length > 0 && (
                      <div className="mt-4 pt-3 border-t border-gray-200">
                        <p className="text-xs font-semibold text-gray-500 mb-2">
                          Passages used
                        </p>
                        <div className="flex flex-wrap gap-2">
                          {message.sources.map((source, idx) => (
                            <span
                              key={`${source}-${idx}`}
                              className="inline-flex items-center px-2 py-1 rounded-md text-xs font-medium bg-blue-50 text-blue-700 border border-blue-200"
                            >
                              {source}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                </ChatBubbleMessage>
              </ChatBubble>
            );
          })}

          {isLoading && (
            <ChatBubble variant="received">
              <ChatBubbleAvatar
                className="h-8 w-8 shrink-0"
                src="/robot.jpeg"
                fallback="AI"
              />
              <ChatBubbleMessage
                isLoading
                loadingLabel="Reading your PDFs…"
              />
            </ChatBubble>
          )}
          <div ref={messagesEndRef} />
        </ChatMessageList>
      </div>

      <div className="p-3 border-t bg-gray-50/50">
        <form
          onSubmit={handleSubmit}
          className="relative rounded-lg border bg-background focus-within:ring-1 focus-within:ring-ring p-1"
        >
          <ChatInput
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSubmit(e);
              }
            }}
            placeholder={placeholder}
            disabled={composerLocked}
            className="min-h-12 resize-none rounded-lg bg-background border-0 p-3 shadow-none focus-visible:ring-0"
          />
          <div className="flex items-center p-3 pt-0 justify-between gap-3">
            <p className="text-xs text-muted-foreground">
              Enter to send · Shift+Enter for a new line
            </p>
            <Button
              type="submit"
              size="sm"
              className="ml-auto gap-1.5"
              disabled={composerLocked || !input.trim()}
            >
              Ask
              <CornerDownLeft className="size-3.5" />
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
