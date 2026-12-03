import { vi } from "vitest";

/** Data for each operation, keyed by operation name, or a function (sync or async) of the request's variables. */
export type Routes = Record<string, unknown | ((variables: Record<string, unknown>) => unknown)>;

/**
 * Stub `fetch` with a fake GraphQL server: each request is answered with the data its operation
 * name maps to. Returns the mock so a test can read the calls.
 */
export function stubGraphql(routes: Routes, sandboxId = "sb-1") {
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

/** The operation names the stub was asked for, in order. */
export function operations(mock: ReturnType<typeof stubGraphql>): string[] {
  return mock.mock.calls.map(([, init]) => {
    const body = JSON.parse(String(init?.body)) as { query: string };
    return /(?:query|mutation)\s+(\w+)/.exec(body.query)?.[1] ?? "";
  });
}
