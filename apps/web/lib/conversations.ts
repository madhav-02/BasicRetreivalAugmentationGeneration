/** Reading, changing and deleting saved conversations, through this app's own server. */

import type { Citation } from "./ask.ts";
import { failure } from "./errors.ts";

export type Conversation = {
  id: string;
  title: string;
  pinned: boolean;
  updated_at: string;
};

export type Message = {
  id: string;
  question: string;
  /** Null if it was stopped or failed before it was finished. */
  answer: string | null;
  found: boolean | null;
  citations: Citation[];
  /** Your thumbs up or down, and why. Null until you give one. */
  helpful: boolean | null;
  feedback_note: string | null;
};

async function request(
  path: string,
  method: string,
  fallback: string,
  body?: object,
) {
  let response: Response;
  try {
    response = await fetch(`/api/conversations${path}`, {
      method,
      ...(body && {
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      }),
    });
  } catch {
    throw new Error("Can't reach the app");
  }
  if (!response.ok) throw await failure(response, fallback);
  return response;
}

export async function listConversations(): Promise<Conversation[]> {
  const response = await request("", "GET", "Couldn't load your chats");
  return response.json();
}

export type ConversationDetail = {
  messages: Message[];
  /** The documents it is limited to. Empty means all of them. */
  document_ids: string[];
};

export async function readConversation(
  id: string,
): Promise<ConversationDetail> {
  const path = `/${encodeURIComponent(id)}`;
  const response = await request(path, "GET", "Couldn't open this chat");
  return response.json();
}

/** Renames, pins or unpins a chat. What isn't mentioned stays as it is. */
export async function changeConversation(
  id: string,
  changes: Partial<Pick<Conversation, "title" | "pinned">>,
): Promise<void> {
  const path = `/${encodeURIComponent(id)}`;
  await request(path, "PATCH", "Couldn't change this chat", changes);
}

export async function deleteConversation(id: string): Promise<void> {
  const path = `/${encodeURIComponent(id)}`;
  await request(path, "DELETE", "Couldn't delete this chat");
}

/** Replaces any feedback given on this answer before. */
export async function giveFeedback(
  messageId: string,
  helpful: boolean | null,
  note: string,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(
      `/api/messages/${encodeURIComponent(messageId)}/feedback`,
      {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ helpful, note }),
      },
    );
  } catch {
    throw new Error("Can't reach the app");
  }
  if (!response.ok) {
    throw await failure(response, "Couldn't save your feedback");
  }
}
