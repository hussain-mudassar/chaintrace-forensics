import { useEffect, useId, useRef } from "react";

// Address, hops and submit, with the message for this attempt right under the field.
export default function TraceForm({ address, setAddress, hops, setHops, hopChoices, onTrace, onOpenReal, busy, status, hint, children }) {
  const uid = useId();
  const input = useRef(null);
  const error = status.kind === "error" ? status : null;
  useEffect(() => {
    if (status.kind === "error" && status.field) input.current?.focus();
  }, [status]);
  return (
    <form className="trace-form" onSubmit={onTrace} noValidate>
      <div className="trace-fields">
        <div className="field field-address">
          <label htmlFor={`${uid}a`}>Wallet address</label>
          <input ref={input} id={`${uid}a`} type="text" inputMode="text" autoComplete="off" autoCapitalize="off" spellCheck={false}
                 placeholder="0x and 40 characters" value={address} onChange={(e) => setAddress(e.target.value)}
                 aria-invalid={error?.field ? true : undefined} aria-describedby={[hint && `${uid}t`, error && `${uid}m`].filter(Boolean).join(" ") || undefined} />
        </div>
        <div className="field field-hops">
          <label htmlFor={`${uid}h`}>Depth</label>
          <select id={`${uid}h`} value={hops} onChange={(e) => setHops(Number(e.target.value))}>
            {hopChoices.map((h) => <option key={h} value={h}>{h} hop{h > 1 ? "s" : ""}</option>)}
          </select>
        </div>
        <button type="submit" className="btn btn-main" aria-disabled={busy || undefined}>{busy && status.trace ? "Tracing…" : "Trace wallet"}</button>
      </div>
      {hint && <p className="field-hint" id={`${uid}t`}>{hint}</p>}
      {error && (
        <p className="form-error" id={`${uid}m`} role="alert">
          {error.text}
          {error.retry && (
            <span className="form-error-actions">
              <button type="submit" className="text-btn">Try again</button>
              <button type="button" className="text-btn" onClick={onOpenReal}>Open a real case</button>
            </span>
          )}
        </p>
      )}
      {children}
    </form>
  );
}
