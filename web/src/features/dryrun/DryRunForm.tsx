import { useMutation } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type ChangeEvent, type ReactNode } from "react";
import { GqlError, gqlRequest } from "@/api/client";
import { formatUtc } from "@/app/format";
import { Button } from "@/components/ui/button";
import { CanWeTakeDocument, type CanWeTakeQuery } from "@/gql/graphql";
import { useOrders } from "@/features/orders/queries";
import { HOUR_MS } from "@/features/timeline/view";
import { setMarker, setPicking, usePick } from "@/state/pick";
import { DEFAULT_MAX_OFF_NADIR, validateForm, type Errors, type FieldName, type RawForm } from "./validate";

type Answer = CanWeTakeQuery["canWeTake"];

const FIELDS: readonly FieldName[] = ["name", "lat", "lon", "windowStart", "windowEnd", "priority", "maxOffNadir"];
const isField = (name: string | null): name is FieldName => FIELDS.includes(name as FieldName);

const pad = (n: number) => String(n).padStart(2, "0");
/** A datetime-local value for a UTC instant. */
function utcLocal(ms: number): string {
  const d = new Date(ms);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
}

function initialForm(): RawForm {
  const hour = Math.floor(Date.now() / HOUR_MS) * HOUR_MS;
  return {
    name: "",
    lat: "",
    lon: "",
    windowStart: utcLocal(hour),
    windowEnd: utcLocal(hour + 12 * HOUR_MS),
    priority: "3",
    maxOffNadir: String(DEFAULT_MAX_OFF_NADIR),
  };
}

// Touch-sized below 1024px like the buttons, desktop-sized from there up.
const INPUT =
  "h-(--tap-target) w-full min-w-0 rounded-control border border-control bg-surface px-2 text-text lg:h-(--control-height) aria-[invalid=true]:border-negative";

function Field({ id, label, error, children }: { id: string; label: string; error?: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-muted">
        {label}
      </label>
      {children}
      {error && (
        <p id={`${id}-error`} className="text-small text-negative">
          {error}
        </p>
      )}
    </div>
  );
}

function OrderIds({ label, ids, names }: { label: string; ids: string[]; names: Map<string, string> }) {
  if (ids.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <p className="font-medium">{label}</p>
      <ul role="list" aria-label={label} className="m-0 list-none p-0">
        {ids.map((id) => (
          <li key={id}>{names.has(id) ? `${names.get(id)} (${id})` : id}</li>
        ))}
      </ul>
    </div>
  );
}

function slotText(answer: Answer): string | null {
  const slot = answer.assignment;
  if (!slot) return null;
  return `${slot.satId} at ${formatUtc(slot.start)}, ${Math.round(slot.offNadirDeg)}° off-nadir.`;
}

/**
 * The scheduler's answer, in words: the slot for a yes, the orders that give way, or the reason for
 * a no. The form places it inside a live region that is already on the page, so it is announced.
 */
export function DryRunAnswer({ answer, names }: { answer: Answer; names: Map<string, string> }) {
  const slot = slotText(answer);
  return (
    <div className="flex flex-col gap-2">
      {answer.verdict === "YES" && (
        <>
          <p className="font-medium">Yes, there is room.</p>
          {slot && <p>Slot: {slot}</p>}
        </>
      )}
      {answer.verdict === "YES_WITH_MOVES" && (
        <>
          <p className="font-medium">Yes, if other orders move.</p>
          {slot && <p>Slot: {slot}</p>}
          <OrderIds label="Would move" ids={answer.moved} names={names} />
          <OrderIds label="Would be bumped" ids={answer.bumped} names={names} />
        </>
      )}
      {answer.verdict === "NO" && (
        <>
          <p className="font-medium">No.</p>
          <p>{answer.reason.text}</p>
        </>
      )}
    </div>
  );
}

/**
 * "Can we take this order?": a dry run against the current plan. It is a mutation, not a cached
 * query, so a schedule run's refresh never repeats it, and it never refreshes the plan or orders.
 */
export function DryRunForm() {
  const uid = useId();
  const [form, setForm] = useState<RawForm>(initialForm);
  const [errors, setErrors] = useState<Errors>({});
  const pick = usePick();
  const [seenPick, setSeenPick] = useState(pick.picked?.seq ?? 0);
  const [checked, setChecked] = useState<string | null>(null);
  const orders = useOrders();
  const result = useRef<HTMLDivElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  // Counts refused checks (client or server); each one moves focus to the first invalid field.
  const [refusals, setRefusals] = useState(0);

  // A point picked on the map fills the two fields. Adjusted while rendering, not in an effect, so
  // there is no frame with the old values.
  if (pick.picked && pick.picked.seq !== seenPick) {
    setSeenPick(pick.picked.seq);
    setForm({ ...form, lat: pick.picked.lat.toFixed(2), lon: pick.picked.lon.toFixed(2) });
  }

  const check = useMutation({
    mutationFn: (input: NonNullable<ReturnType<typeof validateForm>["value"]>) => gqlRequest(CanWeTakeDocument, { input }),
    onError: (error) => {
      if (error instanceof GqlError && error.code === "VALIDATION" && isField(error.field)) {
        setErrors({ [error.field]: error.message });
        setRefusals((n) => n + 1);
      }
    },
  });

  // Show the typed or picked point on the map while it is a real place.
  const lat = Number(form.lat.trim() === "" ? NaN : form.lat);
  const lon = Number(form.lon.trim() === "" ? NaN : form.lon);
  const valid = Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;
  useEffect(() => {
    setMarker(valid ? { lat, lon } : null);
  }, [valid, lat, lon]);
  useEffect(
    () => () => {
      setMarker(null);
      setPicking(false);
    },
    [],
  );

  // Escape leaves pick mode wherever focus is, since the click it waits for lands on the map.
  useEffect(() => {
    if (!pick.picking) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPicking(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [pick.picking]);

  const edit = (name: FieldName) => (event: ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setForm({ ...form, [name]: event.target.value });
    if (errors[name]) setErrors({ ...errors, [name]: undefined });
  };

  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    const { errors: found, value } = validateForm(form, Date.now());
    setErrors(found);
    if (Object.values(found).some(Boolean)) setRefusals((n) => n + 1);
    if (value) {
      setChecked(JSON.stringify(form));
      check.mutate(value);
    }
  }

  // An answer belongs to the values it was asked about: editing a field retires it.
  const current = checked === JSON.stringify(form);

  // The answer lands below the form, which can sit past the bottom of the rail or the window;
  // bring it into view when it arrives. A refused field gets focus instead (below).
  const fieldError = check.error instanceof GqlError && check.error.code === "VALIDATION" && isField(check.error.field);
  const shown = check.data ?? (fieldError ? null : check.error);
  useEffect(() => {
    if (shown) result.current?.scrollIntoView?.({ block: "nearest" });
  }, [shown]);
  useEffect(() => {
    if (refusals > 0) formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [refusals]);
  const names = new Map((orders.data?.orders ?? []).map((o) => [o.id, o.name]));
  const props = (name: FieldName) => {
    const id = `${uid}-${name}`;
    const described = errors[name] ? `${id}-error` : undefined;
    return {
      id,
      value: form[name],
      onChange: edit(name),
      "aria-invalid": errors[name] ? (true as const) : undefined,
      "aria-describedby": described,
      className: INPUT,
    };
  };
  const fieldProps = (name: FieldName, label: string) => ({ id: `${uid}-${name}`, label, error: errors[name] });

  return (
    <form ref={formRef} noValidate onSubmit={onSubmit} className="flex flex-col gap-3">
      <Field {...fieldProps("name", "Name (optional)")}>
        <input {...props("name")} type="text" autoComplete="off" />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field {...fieldProps("lat", "Latitude")}>
          <input {...props("lat")} type="text" inputMode="decimal" autoComplete="off" />
        </Field>
        <Field {...fieldProps("lon", "Longitude")}>
          <input {...props("lon")} type="text" inputMode="decimal" autoComplete="off" />
        </Field>
      </div>
      <div>
        <Button
          size="sm"
          aria-pressed={pick.picking}
          onClick={() => setPicking(!pick.picking)}
          className={pick.picking ? "bg-primary text-on-primary hover:bg-primary-hover" : undefined}
        >
          Pick on map
        </Button>
        {pick.picking && <p className="mt-1 text-small text-muted">Click the map to choose the target, or press Escape to cancel.</p>}
      </div>
      <Field {...fieldProps("windowStart", "Window start (UTC)")}>
        <input {...props("windowStart")} type="datetime-local" />
      </Field>
      <Field {...fieldProps("windowEnd", "Window end (UTC)")}>
        <input {...props("windowEnd")} type="datetime-local" />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field {...fieldProps("priority", "Priority")}>
          <select {...props("priority")}>
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n} value={n}>
                {n === 1 ? "1 (lowest)" : n === 5 ? "5 (highest)" : n}
              </option>
            ))}
          </select>
        </Field>
        <Field {...fieldProps("maxOffNadir", "Max off-nadir (degrees)")}>
          <input {...props("maxOffNadir")} type="text" inputMode="decimal" autoComplete="off" />
        </Field>
      </div>
      <div className="flex flex-col items-start gap-2">
        <Button type="submit" variant="primary" disabled={check.isPending}>
          {check.isPending ? "Checking" : "Check order"}
        </Button>
        <p className="text-muted">Nothing was saved. This is a check only.</p>
      </div>
      <p role="status" aria-label="Check progress" className="sr-only">
        {check.isPending ? "Checking the order against the current plan." : ""}
      </p>
      <div ref={result} className="flex scroll-mb-4 flex-col gap-3">
        {current && check.isError && !fieldError && (
          <p role="alert" className="text-negative">
            The check did not run: {check.error.message}
          </p>
        )}
        {/* Always on the page, empty until an answer, so screen readers announce what arrives. */}
        <div role="status" aria-label="Check result" className={current && check.data ? "border-t border-rule pt-3" : undefined}>
          {current && check.data && <DryRunAnswer answer={check.data.canWeTake} names={names} />}
        </div>
      </div>
    </form>
  );
}
