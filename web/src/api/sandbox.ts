// Each visitor works in a private sandbox. The server names it in the X-Sandbox-Id response
// header; the browser keeps the id and sends it back on every request. When the sandbox
// is gone (expired, unknown, or its preset ended) the server makes a fresh one and says so with
// X-Sandbox-Created: 1.

export const SANDBOX_KEY = "cs.sandbox";
export const SANDBOX_HEADER = "X-Sandbox-Id";
export const CREATED_HEADER = "X-Sandbox-Created";

export type SandboxRenewal = { previousId: string; id: string };
type Listener = (renewal: SandboxRenewal) => void;

const listeners = new Set<Listener>();

export function readSandboxId(): string | null {
  try {
    return localStorage.getItem(SANDBOX_KEY);
  } catch {
    return null;
  }
}

function writeSandboxId(id: string): void {
  try {
    localStorage.setItem(SANDBOX_KEY, id);
  } catch {
    // Storage can be blocked (private mode, strict settings). The id then lives for this page only.
  }
  memoryId = id;
}

let memoryId: string | null = null;

/** The id to send: the stored one, or the one this page learned when storage is blocked. */
export function currentSandboxId(): string | null {
  return readSandboxId() ?? memoryId;
}

/**
 * Store the sandbox id a response names. `sentId` is the id the request carried.
 * A fresh sandbox on a request that carried an id means the old one is gone: listeners hear of it.
 */
export function rememberSandbox(headers: Headers, sentId: string | null): void {
  const id = headers.get(SANDBOX_HEADER);
  if (!id) return;
  writeSandboxId(id);
  const created = headers.get(CREATED_HEADER) === "1";
  if (created && sentId !== null && sentId !== id) {
    const renewal = { previousId: sentId, id };
    for (const listener of listeners) listener(renewal);
  }
}

/** Subscribe to sandbox renewals. Returns the unsubscribe function. */
export function onSandboxRenewed(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Forget the in-memory id and listeners so each test starts clean. */
export function resetSandboxStateForTests(): void {
  memoryId = null;
  listeners.clear();
}
