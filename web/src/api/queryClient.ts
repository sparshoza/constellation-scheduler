import { QueryClient } from "@tanstack/react-query";
import { onSandboxRenewed } from "./sandbox";

/** One query client for the app. A renewed sandbox holds different data, so every query refetches. */
export function createQueryClient(): QueryClient {
  const client = new QueryClient({
    defaultOptions: {
      queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false },
    },
  });
  onSandboxRenewed(() => {
    void client.invalidateQueries();
  });
  return client;
}
