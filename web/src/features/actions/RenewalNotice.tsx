import { useCallback, useEffect, useState } from "react";
import { onSandboxRenewed } from "@/api/sandbox";
import { RenewalToast } from "./RenewalToast";

/** Shows the renewal toast when the stored sandbox was replaced by a fresh one. */
export function RenewalNotice() {
  const [renewed, setRenewed] = useState(false);
  const close = useCallback(() => setRenewed(false), []);
  useEffect(() => onSandboxRenewed(() => setRenewed(true)), []);
  return renewed ? <RenewalToast onDismiss={close} /> : null;
}
