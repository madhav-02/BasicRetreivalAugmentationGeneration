import type { Conversation } from "@/lib/conversations";
import { outlineButton } from "@/components/ui";

const RECENT = 4;

/** What a new chat shows above the question box. */
export function Welcome({
  documentCount,
  onAddDocuments,
}: {
  /** Null while they are loading. */
  documentCount: number | null;
  onAddDocuments: () => void;
}) {
  if (documentCount === 0) {
    return (
      <div className="flex flex-col items-center gap-3 text-center">
        <h2 className="text-2xl font-semibold">Add your first document</h2>
        <p className="text-muted">
          Then ask it anything. Each answer shows the page it came from.
        </p>
        <button type="button" onClick={onAddDocuments} className={outlineButton}>
          Add documents
        </button>
      </div>
    );
  }
  return (
    <div className="flex flex-col items-center gap-2 text-center">
      <h2 className="text-2xl font-semibold">What would you like to know?</h2>
      <p className="text-muted">
        Answers come only from your documents, with the pages they came from.
      </p>
    </div>
  );
}

/** The chats used last, to carry on from. */
export function RecentChats({
  chats,
  onOpen,
}: {
  chats: Conversation[];
  onOpen: (id: string) => void;
}) {
  if (chats.length === 0) return null;
  return (
    <section aria-labelledby="recent" className="flex flex-col gap-2">
      <h2 id="recent" className="text-sm font-medium text-muted">
        Continue a chat
      </h2>
      <ul className="grid gap-2 sm:grid-cols-2">
        {chats.slice(0, RECENT).map(({ id, title }) => (
          <li key={id} className="min-w-0">
            <button
              type="button"
              onClick={() => onOpen(id)}
              title={title}
              className="w-full truncate rounded-lg border border-line px-3 py-2 text-left text-sm hover:bg-surface"
            >
              {title}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
