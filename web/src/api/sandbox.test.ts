import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OrdersDocument, ShellDocument } from "@/gql/graphql";
import { GqlError, gqlRequest, resetClientStateForTests } from "./client";
import { SANDBOX_KEY, onSandboxRenewed, resetSandboxStateForTests } from "./sandbox";

type Reply = { id?: string; created?: boolean; status?: number; body?: unknown };

function respond({ id, created = false, status = 200, body = { data: {} } }: Reply): Response {
  const headers = new Headers({ "Content-Type": "application/json" });
  if (id) headers.set("X-Sandbox-Id", id);
  if (created) headers.set("X-Sandbox-Created", "1");
  return new Response(JSON.stringify(body), { status, headers });
}

const fetchMock = vi.fn<typeof fetch>();

/** The X-Sandbox-Id header the nth fetch call carried, or null. */
function sentId(n: number): string | null {
  const call = fetchMock.mock.calls[n];
  if (!call) throw new Error(`fetch was not called ${n + 1} times`);
  return new Headers(call[1]?.headers).get("X-Sandbox-Id");
}

beforeEach(() => {
  localStorage.clear();
  resetSandboxStateForTests();
  resetClientStateForTests();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("sandbox id", () => {
  it("stores and renews sandbox id", async () => {
    const renewed = vi.fn();
    const stop = onSandboxRenewed(renewed);

    fetchMock.mockResolvedValueOnce(respond({ id: "sb-1", created: true }));
    await gqlRequest(ShellDocument);
    expect(sentId(0)).toBeNull();
    expect(localStorage.getItem(SANDBOX_KEY)).toBe("sb-1");
    // A first visit creates a sandbox; that is not a renewal.
    expect(renewed).not.toHaveBeenCalled();

    fetchMock.mockResolvedValueOnce(respond({ id: "sb-2", created: true }));
    await gqlRequest(ShellDocument);
    expect(sentId(1)).toBe("sb-1");
    expect(localStorage.getItem(SANDBOX_KEY)).toBe("sb-2");
    expect(renewed).toHaveBeenCalledTimes(1);
    expect(renewed).toHaveBeenCalledWith({ previousId: "sb-1", id: "sb-2" });

    stop();
  });

  it("sends the stored id and keeps it when the server agrees", async () => {
    localStorage.setItem(SANDBOX_KEY, "sb-7");
    const renewed = vi.fn();
    const stop = onSandboxRenewed(renewed);
    fetchMock.mockResolvedValueOnce(respond({ id: "sb-7" }));

    await gqlRequest(ShellDocument);

    expect(sentId(0)).toBe("sb-7");
    expect(localStorage.getItem(SANDBOX_KEY)).toBe("sb-7");
    expect(renewed).not.toHaveBeenCalled();
    stop();
  });

  it("holds parallel first requests until the first one has an id", async () => {
    let release: (r: Response) => void = () => {};
    fetchMock.mockReturnValueOnce(new Promise<Response>((resolve) => (release = resolve)));
    fetchMock.mockResolvedValueOnce(respond({ id: "sb-1" }));

    const first = gqlRequest(ShellDocument);
    const second = gqlRequest(ShellDocument);
    await Promise.resolve();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    release(respond({ id: "sb-1", created: true }));
    await Promise.all([first, second]);

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(sentId(1)).toBe("sb-1");
  });
});

describe("page-load gate", () => {
  it("sends one request with an expired stored id, then reuses the fresh id", async () => {
    localStorage.setItem(SANDBOX_KEY, "sb-old");
    const renewed = vi.fn();
    const stop = onSandboxRenewed(renewed);
    let release: (r: Response) => void = () => {};
    fetchMock.mockReturnValueOnce(new Promise<Response>((resolve) => (release = resolve)));
    fetchMock.mockImplementation(async () => respond({ id: "sb-new" }));

    const requests = [gqlRequest(ShellDocument), gqlRequest(ShellDocument), gqlRequest(ShellDocument)];
    await Promise.resolve();
    await Promise.resolve();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(sentId(0)).toBe("sb-old");

    release(respond({ id: "sb-new", created: true }));
    await Promise.all(requests);

    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(sentId(1)).toBe("sb-new");
    expect(sentId(2)).toBe("sb-new");
    expect(renewed).toHaveBeenCalledTimes(1);
    expect(renewed).toHaveBeenCalledWith({ previousId: "sb-old", id: "sb-new" });
    stop();
  });

  it("lets later requests go at once after the first one answered", async () => {
    localStorage.setItem(SANDBOX_KEY, "sb-7");
    fetchMock.mockResolvedValueOnce(respond({ id: "sb-7" }));
    await gqlRequest(ShellDocument);

    fetchMock.mockReturnValue(new Promise<Response>(() => {}));
    void gqlRequest(ShellDocument);
    void gqlRequest(ShellDocument);
    await Promise.resolve();
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("hands the gate to one waiting request when the first one fails to connect", async () => {
    localStorage.setItem(SANDBOX_KEY, "sb-7");
    let fail: (e: Error) => void = () => {};
    let release: (r: Response) => void = () => {};
    fetchMock.mockReturnValueOnce(new Promise<Response>((_, reject) => (fail = reject)));
    fetchMock.mockReturnValueOnce(new Promise<Response>((resolve) => (release = resolve)));
    fetchMock.mockImplementation(async () => respond({ id: "sb-7" }));

    const first = gqlRequest(ShellDocument).catch((e: unknown) => e);
    const second = gqlRequest(ShellDocument);
    const third = gqlRequest(ShellDocument);
    await Promise.resolve();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fail(new TypeError("Failed to fetch"));
    expect(await first).toBeInstanceOf(TypeError);
    for (let i = 0; i < 5; i++) await Promise.resolve();
    expect(fetchMock).toHaveBeenCalledTimes(2);

    release(respond({ id: "sb-7" }));
    await Promise.all([second, third]);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });
});

describe("errors", () => {
  it("raises GraphQL errors with their code and field", async () => {
    fetchMock.mockResolvedValueOnce(
      respond({
        id: "sb-1",
        body: {
          data: null,
          errors: [
            {
              message: "windowEnd must be after windowStart",
              extensions: { code: "VALIDATION", field: "windowEnd" },
            },
          ],
        },
      }),
    );

    const error = await gqlRequest(ShellDocument).catch((e: unknown) => e);

    expect(error).toBeInstanceOf(GqlError);
    expect(error).toMatchObject({
      message: "windowEnd must be after windowStart",
      code: "VALIDATION",
      field: "windowEnd",
    });
  });

  it("raises on a non-200 response", async () => {
    fetchMock.mockResolvedValueOnce(respond({ status: 502, body: { detail: "bad gateway" } }));

    await expect(gqlRequest(ShellDocument)).rejects.toMatchObject({ code: "HTTP", status: 502 });
  });
});

describe("session start", () => {
  it("asks for the sandbox first when a first request has no id and does not start a session", async () => {
    fetchMock.mockResolvedValueOnce(
      respond({ id: "sb-1", created: true, body: { data: { sandbox: { id: "sb-1", expiresAt: "", createdFresh: true } } } }),
    );
    fetchMock.mockResolvedValueOnce(respond({ id: "sb-1", body: { data: { orders: [] } } }));

    const out = await gqlRequest(OrdersDocument, {});

    expect(out).toEqual({ orders: [] });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const first = JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body)) as { query: string };
    expect(first.query).toContain("StartSession");
    expect(sentId(0)).toBeNull();
    expect(sentId(1)).toBe("sb-1");
  });

  it("sends a session-starting request as it is", async () => {
    fetchMock.mockResolvedValueOnce(respond({ id: "sb-1", created: true }));
    await gqlRequest(ShellDocument);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("with a stored id sends the request itself, so an expired id is renewed by any first request", async () => {
    localStorage.setItem(SANDBOX_KEY, "sb-old");
    fetchMock.mockResolvedValueOnce(respond({ id: "sb-new", created: true, body: { data: { orders: [] } } }));
    await gqlRequest(OrdersDocument, {});
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(sentId(0)).toBe("sb-old");
    expect(localStorage.getItem(SANDBOX_KEY)).toBe("sb-new");
  });
});
