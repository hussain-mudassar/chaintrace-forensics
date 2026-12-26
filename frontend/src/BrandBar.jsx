import Logo from "./Logo.jsx";
import { safeHttpUrl } from "./sanitize.js";
import { GITHUB_URL, LINKEDIN_URL } from "./links.js";

const VIEWS = [["landing", "Overview"], ["workspace", "Workspace"], ["methodology", "Methodology"]];
const PROFILES = [["GitHub", GITHUB_URL], ["LinkedIn", LINKEDIN_URL]];

// Shared header for all three views, in three ruled cells. The mark always returns to the overview.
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
        <ul className="site-profiles">
          {PROFILES.map(([label, href]) => (
            <li key={label}><a href={safeHttpUrl(href)} target="_blank" rel="noopener noreferrer" aria-label={`${label} (opens in a new tab)`}>{label}</a></li>
          ))}
        </ul>
      </div>
    </header>
  );
}
