import { useQuery } from "@tanstack/react-query";
import { gqlRequest } from "@/api/client";
import { ShellDocument } from "@/gql/graphql";

export const shellKey = ["shell"] as const;

export function useShell() {
  return useQuery({ queryKey: shellKey, queryFn: () => gqlRequest(ShellDocument) });
}
