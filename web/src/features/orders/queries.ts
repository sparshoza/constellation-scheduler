import { useQuery } from "@tanstack/react-query";
import { gqlRequest } from "@/api/client";
import { FleetDocument, OrderDetailDocument, OrdersDocument } from "@/gql/graphql";

export function useOrders() {
  return useQuery({ queryKey: ["orders"], queryFn: () => gqlRequest(OrdersDocument, {}) });
}

/** The fleet changes only with the orbit snapshot, so it is read once per sandbox. */
export function useFleet() {
  return useQuery({ queryKey: ["fleet"], queryFn: () => gqlRequest(FleetDocument), staleTime: Infinity });
}

export function useOrderDetail(orderId: string | null) {
  return useQuery({
    queryKey: ["order", orderId],
    queryFn: () => gqlRequest(OrderDetailDocument, { id: orderId ?? "" }),
    enabled: orderId !== null,
  });
}
