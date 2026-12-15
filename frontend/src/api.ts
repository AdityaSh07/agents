import { useCallback, useEffect, useRef, useState } from "react";

import type { ChatEvent } from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

const UNREACHABLE = "Can't reach PolicyPilot right now. Check that it is running and try again.";

async function request(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new ApiError(0, UNREACHABLE);
  }
  if (response.ok) return response;
  if (response.status === 401) window.dispatchEvent(new Event("logged-out"));
  const body = await response.json().catch(() => null);
  if (typeof body?.detail === "string") throw new ApiError(response.status, body.detail);
  throw new ApiError(
    response.status,
    response.status === 422 ? "Some of these details aren't valid. Please check them." : UNREACHABLE,
  );
}

function json(body: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  };
}

export async function get<T>(path: string): Promise<T> {
  return (await request(path)).json();
}

export async function post<T>(path: string, body?: unknown): Promise<T> {
  const response = await request(path, json(body));
  return response.status === 204 ? (undefined as T) : response.json();
}

export async function postFile(path: string, file: Blob, name: string): Promise<{ ids: string[] }> {
  const form = new FormData();
  form.append("files", file, name);
  return (await request(path, { method: "POST", body: form })).json();
}

/** Send a chat request and hand over each event as it arrives. */
export async function stream(
  path: string,
  body: unknown,
  signal: AbortSignal,
  onEvent: (event: ChatEvent) => void,
): Promise<void> {
  const response = await request(path, { ...json(body), signal });
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let finished = false;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += value;
      const messages = buffer.split("\n\n");
      buffer = messages.pop()!;
      for (const message of messages) {
        if (!message.startsWith("data:")) continue; // a keep-alive comment
        const event = JSON.parse(message.slice(5)) as ChatEvent;
        finished ||= event.type === "done";
        onEvent(event);
      }
    }
  } catch (error) {
    if (signal.aborted) throw error;
  }
  if (!finished) throw new ApiError(0, "The connection was lost before the reply was finished.");
}

/** Load something and optionally refresh it every few seconds while the page is visible. */
export function useApi<T>(path: string | null, every?: number) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string>();
  const current = useRef(path);
  current.current = path;

  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const result = await get<T>(path);
      if (current.current !== path) return; // the page has moved on
      setData(result);
      setError(undefined);
    } catch (problem) {
      if (current.current === path) setError((problem as Error).message);
    }
  }, [path]);

  useEffect(() => {
    setData(undefined);
    setError(undefined);
    void reload();
    if (!every) return;
    const timer = setInterval(() => {
      if (!document.hidden) void reload();
    }, every);
    return () => clearInterval(timer);
  }, [reload, every]);

  return { data, error, reload };
}
