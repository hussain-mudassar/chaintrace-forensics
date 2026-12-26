import { safeHttpUrl } from "./sanitize.js";
import { GITHUB_URL, LINKEDIN_URL, PAPER_URL, REPO_URL } from "./links.js";

const PROJECT = [["Paper (PDF)", PAPER_URL], ["Source code", REPO_URL]];
const PROFILES = [["GitHub", GITHUB_URL], ["LinkedIn", LINKEDIN_URL]];

const Links = ({ list, className }) => (
  <ul>
    {list.map(([label, href]) => (
      <li key={label}>
        <a className={className} href={safeHttpUrl(href)} target="_blank" rel="noopener noreferrer" aria-label={`${label} (opens in a new tab)`}>{label}</a>
      </li>
    ))}
  </ul>
);

// Site footer shown on all three views.
export default function Footer() {
  return (
    <footer className="site-foot">
      <div className="page site-foot-row">
        <p>Made by <strong>Mudassar Hussain</strong></p>
        <Links list={PROJECT} />
        <Links list={PROFILES} className="btn btn-small" />
      </div>
    </footer>
  );
}
