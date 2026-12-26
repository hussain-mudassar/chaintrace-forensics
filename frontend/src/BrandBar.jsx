import Logo from "./Logo.jsx";

const VIEWS = [["landing", "Overview"], ["workspace", "Workspace"], ["methodology", "Methodology"]];

// Shared header for all three views, the mark and the three views. The mark always returns to the overview.
export default function BrandBar({ view, onView }) {
  return (
    <header className="site-head">
      <div className="site-head-row">
        <button type="button" className="brand-home" onClick={() => onView("landing")} aria-label="ChainTrace, overview">
          <Logo />
          <span className="wordmark">ChainTrace</span>
        </button>
        <nav className="site-nav" aria-label="Views">
          {VIEWS.map(([v, label]) => (
            <button key={v} type="button" aria-current={view === v ? "page" : undefined} onClick={() => onView(v)}>{label}</button>
          ))}
        </nav>
      </div>
    </header>
  );
}
