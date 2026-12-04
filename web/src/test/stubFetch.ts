import { vi } from "vitest";

/** Data for each operation, keyed by operation name, or a function (sync or async) of the request's variables. */
export type Routes = Record<string, unknown | ((variables: Record<string, unknown>) => unknown)>;

/**
 * Stub `fetch` with a fake GraphQL server: each request is answered with the data its operation
 * name maps to. StartSession, which the client sends first when it holds no sandbox id, answers
 * with the sandbox unless the test routes it. Returns the mock so a test can read the calls.
 */
export function stubGraphql(input: Routes, sandboxId = "sb-1") {
  const session = { sandbox: { id: sandboxId, expiresAt: "2026-12-04T12:00:00+00:00", createdFresh: true } };
  const routes: Routes = { StartSession: session, ...input };
  const mock = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body)) as { query: string; variables: Record<string, unknown> };
    const name = /(?:query|mutation)\s+(\w+)/.exec(body.query)?.[1] ?? "";
    if (!(name in routes)) throw new Error(`no stub for operation ${name}`);
    const route = routes[name];
    const data: unknown = await (typeof route === "function" ? (route as (v: Record<string, unknown>) => unknown)(body.variables) : route);
    return new Response(JSON.stringify({ data }), {
      headers: { "Content-Type": "application/json", "X-Sandbox-Id": sandboxId },
    });
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

/** The operation names the stub was asked for, in order, leaving out the client's StartSession. */
export function operations(mock: ReturnType<typeof stubGraphql>): string[] {
  return mock.mock.calls
    .map(([, init]) => {
      const body = JSON.parse(String(init?.body)) as { query: string };
      return /(?:query|mutation)\s+(\w+)/.exec(body.query)?.[1] ?? "";
    })
    .filter((name) => name !== "StartSession");
}
