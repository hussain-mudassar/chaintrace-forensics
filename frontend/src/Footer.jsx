import Logo from "./Logo.jsx";
import { safeHttpUrl } from "./sanitize.js";
import { GITHUB_URL, LINKEDIN_URL, PAPER_URL, REPO_URL } from "./links.js";

const VIEWS = [["landing", "Overview"], ["workspace", "Workspace"], ["methodology", "Methodology"]];
const PROJECT = [["Paper (PDF)", PAPER_URL], ["Source code", REPO_URL], ["GitHub", GITHUB_URL], ["LinkedIn", LINKEDIN_URL]];

// Site footer shown on all three views.
export default function Footer({ onView }) {
  return (
    <footer className="site-foot dark">
      <div className="page">
        <div className="site-foot-row">
          <div className="foot-brand">
            <p className="foot-name"><Logo /><span className="wordmark">ChainTrace</span></p>
            <p>Follows the money out of an Ethereum wallet and cites the transaction behind every finding.</p>
          </div>
          <nav aria-label="Explore">
            <h2>Explore</h2>
            <ul>{VIEWS.map(([v, label]) => <li key={v}><button type="button" onClick={() => onView(v)}>{label}</button></li>)}</ul>
          </nav>
          <div>
            <h2>Project</h2>
            <ul>
              {PROJECT.map(([label, href]) => (
                <li key={label}><a href={safeHttpUrl(href)} target="_blank" rel="noopener noreferrer" aria-label={`${label} (opens in a new tab)`}>{label}</a></li>
              ))}
            </ul>
          </div>
        </div>
        <p className="foot-line">Made by <strong>Mudassar Hussain</strong></p>
      </div>
    </footer>
  );
}
