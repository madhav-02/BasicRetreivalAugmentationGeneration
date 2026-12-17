import "server-only";

const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";

export type Connection = "connected" | "database-down" | "api-down";

export async function checkConnection(): Promise<Connection> {
  try {
    const response = await fetch(`${API_URL}/health`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    if (response.ok) return "connected";
    // The API answers 503 when it is running but cannot reach its database.
    return response.status === 503 ? "database-down" : "api-down";
  } catch {
    return "api-down";
  }
}
