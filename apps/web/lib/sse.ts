/** Reads server-sent events: `event:` and `data:` lines, ended by a blank line. */

export type ServerEvent = { event: string; data: string };

export async function* readEvents(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<ServerEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder(); // holds back a character split between chunks
  let buffer = "";
  let event = "message";
  let data: string[] = [];

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return; // an event without its closing blank line is incomplete
      buffer += decoder.decode(value, { stream: true });

      const lines = buffer.split("\n");
      buffer = lines.pop() ?? ""; // the last line may still be arriving
      for (const raw of lines) {
        const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
        if (line === "") {
          if (data.length > 0) yield { event, data: data.join("\n") };
          event = "message";
          data = [];
          continue;
        }
        const [, field = "", content = ""] = /^([^:]*):? ?(.*)$/.exec(line) ?? [];
        if (field === "event") event = content;
        else if (field === "data") data.push(content);
        // Anything else is a comment, such as a keep-alive ping, or a field we don't use.
      }
    }
  } finally {
    // Also runs when the caller stops early, which tells the server to stop too.
    await reader.cancel().catch(() => {});
  }
}
