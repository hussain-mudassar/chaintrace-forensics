import { safeHttpUrl } from "./sanitize.js";
import { GITHUB_URL, LINKEDIN_URL, PAPER_URL, REPO_URL } from "./links.js";

const LINKS = [
  ["Paper (PDF)", PAPER_URL],
  ["Source code", REPO_URL],
  ["GitHub", GITHUB_URL],
  ["LinkedIn", LINKEDIN_URL],
];

// Site footer shown on all three views.
export default function Footer() {
  return (
    <footer className="site-foot">
      <div className="page site-foot-row">
        <p>Made by <strong>Mudassar Hussain</strong></p>
        <ul>
          {LINKS.map(([label, href]) => (
            <li key={label}>
              <a href={safeHttpUrl(href)} target="_blank" rel="noopener noreferrer" aria-label={`${label} (opens in a new tab)`}>{label}</a>
            </li>
          ))}
        </ul>
      </div>
    </footer>
  );
}
