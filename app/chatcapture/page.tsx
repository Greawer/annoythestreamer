"use client";

import { useEffect, useRef, useState } from "react";
import { io, type Socket } from "socket.io-client";

type ChatMessage = {
  message: string;
  literal_emojis?: string[];
  id?: string;
  mention_ranks?: Record<string, { rank: string; rank_color: string | null }>;
} & (
  | { system: true; actor?: string; rainbow?: boolean; user?: never; rank_color?: never }
  | { system?: false; user: string; rank_color?: string | null; actor?: never }
);

const admins = ["Greawer"];
const colors = { admin: "#ffc0cb", user: "#a855f7", self: "#ef4444" };

const getCookie = (name: string) => {
  const value = `; ${document.cookie}`;
  const parts = value.split(`; ${name}=`);
  if (parts.length === 2) return parts.pop()?.split(";").shift() || "";
  return "";
};

const getUserColor = (user: string, currentUsername: string) => {
  if (admins.includes(user)) return colors.admin;
  if (user === currentUsername) return colors.self;
  return colors.user;
};

const ChatCapturePage = () => {
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [emojiUrls, setEmojiUrls] = useState<Record<string, string>>({});
  const [currentUsername, setCurrentUsername] = useState("");
  const chatBoxRef = useRef<HTMLDivElement>(null);
  const socketRef = useRef<Socket | null>(null);

  useEffect(() => {
    const usernameFromCookie = getCookie("ats_username") || "OBS";
    setCurrentUsername(usernameFromCookie);
  }, []);

  useEffect(() => {
    const loadEmojis = async () => {
      try {
        const res = await fetch("/api/public-emojis");
        if (!res.ok) throw new Error(res.statusText);
        const data: { name: string; url: string }[] = await res.json();
        setEmojiUrls(Object.fromEntries(data.map((emoji) => [emoji.name, emoji.url])));
      } catch (err) {
        console.warn("Failed to load emojis:", err);
      }
    };
    loadEmojis();
  }, []);

  useEffect(() => {
    if (!currentUsername) return;

    socketRef.current = io(window.location.origin, { query: { username: currentUsername } });

    socketRef.current.on("chat_message", (msg: ChatMessage) =>
      setChatMessages((prev) => [...prev, msg])
    );
    socketRef.current.on("chat_history", (msgs: ChatMessage[]) => {
      setChatMessages(msgs.slice(-50));
    });
    socketRef.current.on("chat_message_deleted", (event: { messageId: string; system?: boolean }) => {
      if (!event?.messageId) return;
      setChatMessages((messages) => event.system
        ? messages.filter((message) => message.id !== event.messageId)
        : messages.map((message) =>
            message.id === event.messageId
              ? {
                  id: message.id,
                  system: true,
                  message: "message deleted",
                  deleted: true,
                }
              : message,
          ),
      );
    });
    socketRef.current.on("asset_catalog_changed", (event: { asset_type: "sound" | "emoji" }) => {
      if (event.asset_type !== "emoji") return;
      void fetch("/api/public-emojis")
        .then((response) => {
          if (!response.ok) throw new Error(response.statusText);
          return response.json();
        })
        .then((emojis: { name: string; url: string }[]) => {
          setEmojiUrls(Object.fromEntries(emojis.map((emoji) => [emoji.name, emoji.url])));
        })
        .catch((error) => console.warn("Failed to refresh emojis:", error));
    });

    return () => {
      socketRef.current?.disconnect();
    };
  }, [currentUsername]);

  // Auto-scroll to bottom whenever messages change
  useEffect(() => {
    if (chatBoxRef.current) {
      chatBoxRef.current.scrollTop = chatBoxRef.current.scrollHeight;
    }
  }, [chatMessages]);

  const renderMessageWithEmojis = (
    message: string,
    literalEmojis: string[] = [],
    mentionRanks?: ChatMessage["mention_ranks"],
  ) => {
    const parts = message.split(/(:\w+:|@[\w]+)/gi);
    return parts.map((part, idx) => {
      const emojiName = part.replace(/:/g, "");
      if (emojiUrls[emojiName] && !literalEmojis.includes(emojiName)) {
        return (
          <img
            key={idx}
            src={emojiUrls[emojiName]}
            alt={emojiName}
            className="inline h-5 w-5 align-text-bottom"
          />
        );
      } else if (part.startsWith("@")) {
        const mentionRank = mentionRanks?.[part.slice(1).toLowerCase()];
        return (
          <span
            key={idx}
            className="mention-tag"
            style={{
              backgroundColor: mentionRank?.rank_color
                ? `color-mix(in srgb, ${mentionRank.rank_color} 28%, transparent)`
                : undefined,
            }}
          >
            {part}
          </span>
        );
      } else {
        return <span key={idx}>{part}</span>;
      }
    });
  };

  return (
    <div
      ref={chatBoxRef}
      className="flex flex-col gap-0.5 p-2 h-full font-sans text-foreground text-base overflow-auto scrollbar-none"
      style={{
        height: "100%",
        scrollbarWidth: "none",
        msOverflowStyle: "none",
      }}
    >
      <style>{`
        /* Hide scrollbar for Chrome, Safari and Opera */
        .scrollbar-none::-webkit-scrollbar {
          display: none;
        }
        html, body {
          overflow: hidden;
          height: 100%;
          margin: 0;
          padding: 0;
        }
      `}</style>

      {chatMessages.length === 0 && (
        <div className="text-center text-muted-foreground py-4">
          No messages yet.
        </div>
      )}

      {chatMessages.map((msg, idx) => {
        if (msg.system) {
          const isRainbowButtonPress =
            msg.rainbow && /^.+ JUST PRESSED THE BUTTON!!!$/.test(msg.message);
          return (
            <div
              key={msg.id || idx}
              className="rounded bg-muted/30 px-1 py-0.5 text-[15px] leading-tight text-muted-foreground"
            >
              {msg.actor && <span>{msg.actor}: </span>}
              <span className={`break-words ${isRainbowButtonPress ? "chat-rainbow-message" : ""}`}>
                {isRainbowButtonPress
                  ? msg.message.replace(/^\[([^\]]+)\] JUST PRESSED THE BUTTON!!!$/, "$1 JUST PRESSED THE BUTTON!!!")
                  : msg.message}
              </span>
            </div>
          );
        }

        const isMentioned = new RegExp(`@${currentUsername}\\b`, "i").test(msg.message);
        const highlightClass = isMentioned ? "mention-highlight-self" : "";

        return (
          <div
            key={msg.id || idx}
            className={`group p-1 sm:p-1.5 rounded flex items-start justify-between gap-2 ${highlightClass}`}
          >
            <div className="flex-1 min-w-0 break-words">
              <span style={{ color: msg.rank_color ?? getUserColor(msg.user, currentUsername) }} className="font-semibold">
                {msg.user}:
              </span>{" "}
              <span className="break-words">
                {renderMessageWithEmojis(msg.message, msg.literal_emojis, msg.mention_ranks)}
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
};

export default ChatCapturePage;
