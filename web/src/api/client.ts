import type { TypedDocumentNode } from "@graphql-typed-document-node/core";
import { Kind, print, type DocumentNode } from "graphql";
import { StartSessionDocument } from "@/gql/graphql";
import { SANDBOX_HEADER, currentSandboxId, rememberSandbox } from "./sandbox";

export const GRAPHQL_URL = "/graphql";

type GraphQLErrorBody = {
  message: string;
  extensions?: { code?: string; field?: string };
};

type GraphQLResponse<T> = { data?: T | null; errors?: GraphQLErrorBody[] };

/** A failed request: an HTTP failure (code "HTTP") or the first GraphQL error the server sent. */
export class GqlError extends Error {
  readonly code: string;
  readonly field: string | null;
  readonly status: number;

  constructor(message: string, options: { code: string; field?: string | null; status: number }) {
    super(message);
    this.name = "GqlError";
    this.code = options.code;
    this.field = options.field ?? null;
    this.status = options.status;
  }
}

// Page-load gate. The first request of a page load settles before any other is sent, whether or
// not the browser holds a sandbox id. With no id it creates the sandbox; with an expired id it gets
// the replacement. Either way the requests behind it then carry one good id, so parallel queries
// on load make one sandbox, not one each. The gate opens once a response names a sandbox.
// The server creates a sandbox for a request without an id only when the operation asks for the
// sandbox field, so with no id a first request that does not ask for it goes after StartSession.
let gateOpen = false;
let firstRequest: Promise<unknown> | null = null;

async function send<TResult>(query: string, variables: unknown): Promise<TResult> {
  const sentId = currentSandboxId();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "application/json",
  };
  if (sentId) headers[SANDBOX_HEADER] = sentId;

  const response = await fetch(GRAPHQL_URL, {
    method: "POST",
    headers,
    body: JSON.stringify({ query, variables: variables ?? {} }),
  });
  rememberSandbox(response.headers, sentId);
  if (response.headers.get(SANDBOX_HEADER)) gateOpen = true;

  if (!response.ok) {
    throw new GqlError(`The server answered ${response.status}.`, {
      code: "HTTP",
      status: response.status,
    });
  }
  const body = (await response.json()) as GraphQLResponse<TResult>;
  const first = body.errors?.[0];
  if (first) {
    throw new GqlError(first.message, {
      code: first.extensions?.code ?? "GRAPHQL",
      field: first.extensions?.field ?? null,
      status: response.status,
    });
  }
  if (body.data == null) {
    throw new GqlError("The server sent no data.", { code: "GRAPHQL", status: response.status });
  }
  return body.data;
}

/** True when the operation asks for the sandbox field at its root, which starts a session. */
function startsSession(doc: DocumentNode): boolean {
  return doc.definitions.some(
    (d) =>
      d.kind === Kind.OPERATION_DEFINITION &&
      d.selectionSet.selections.some((s) => s.kind === Kind.FIELD && s.name.value === "sandbox"),
  );
}

/** Send one typed operation to the API, carrying the visitor's sandbox id. */
export async function gqlRequest<TResult, TVars>(
  doc: TypedDocumentNode<TResult, TVars>,
  vars?: TVars,
): Promise<TResult> {
  const query = print(doc);
  // A loop, not a single wait: if the first request fails before the server names a sandbox,
  // exactly one waiting request takes its place as the new first one.
  while (!gateOpen) {
    if (firstRequest) {
      await firstRequest.catch(() => undefined);
      continue;
    }
    if (currentSandboxId() === null && !startsSession(doc)) {
      const starting = send(print(StartSessionDocument), {});
      firstRequest = starting;
      try {
        await starting;
      } finally {
        firstRequest = null;
      }
      continue;
    }
    const pending = send<TResult>(query, vars);
    firstRequest = pending;
    try {
      return await pending;
    } finally {
      firstRequest = null;
    }
  }
  return send<TResult>(query, vars);
}

/** Start the next test as a fresh page load. */
export function resetClientStateForTests(): void {
  gateOpen = false;
  firstRequest = null;
}
