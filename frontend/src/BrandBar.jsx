import { useEffect, useRef, useState } from "react";
import Logo from "./Logo.jsx";

const VIEWS = [["landing", "Overview"], ["workspace", "Workspace"], ["methodology", "Methodology"]];

// Shared header for all three views. It lies over the hero on the overview and on its own dark band elsewhere.
export default function BrandBar({ view, onView, onTrace }) {
  const [open, setOpen] = useState(false);
  const bar = useRef(null);
  const toggle = useRef(null);
  useEffect(() => setOpen(false), [view]);
  useEffect(() => {
    if (!open) return undefined;
    const key = (e) => { if (e.key === "Escape") { setOpen(false); toggle.current?.focus(); } };
    const away = (e) => { if (!bar.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("keydown", key);
    document.addEventListener("pointerdown", away);
    return () => { document.removeEventListener("keydown", key); document.removeEventListener("pointerdown", away); };
  }, [open]);
  const go = (act) => () => { setOpen(false); act(); };
  return (
    <header ref={bar} className={`site-head dark${view === "landing" ? " is-over" : ""}`}>
      <div className="page site-head-row">
        <button type="button" className="brand-home" onClick={go(() => onView("landing"))} aria-label="ChainTrace, overview">
          <Logo />
          <span className="wordmark">ChainTrace</span>
        </button>
        <nav id="site-nav" className={`site-nav${open ? " is-open" : ""}`} aria-label="Views">
          {VIEWS.map(([v, label]) => (
            <button key={v} type="button" aria-current={view === v ? "page" : undefined} onClick={go(() => onView(v))}>{label}</button>
          ))}
          <button type="button" className="btn btn-white nav-trace" onClick={go(onTrace)}>Trace a wallet</button>
        </nav>
        <button type="button" className="btn btn-white head-cta" onClick={go(onTrace)}>Trace a wallet</button>
        <button type="button" ref={toggle} className="menu-toggle" aria-expanded={open} aria-controls="site-nav" aria-label={open ? "Close menu" : "Open menu"} onClick={() => setOpen(!open)}>
          <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><path d={open ? "M5 5l14 14M19 5L5 19" : "M3 7h18M3 12h18M3 17h18"} /></svg>
        </button>
      </div>
    </header>
  );
}
