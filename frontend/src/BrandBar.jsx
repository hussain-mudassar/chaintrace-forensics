import Logo from "./Logo.jsx";

// Shared 72px cream brand strip for both views. Clicking the mark always returns to the overview.
export default function BrandBar({ onHome, children, className = "" }) {
  return (
    <header className={`brandbar ${className}`}>
      <button type="button" className="brand-home" onClick={onHome} aria-label="ChainTrace overview">
        <Logo size={38} animated />
        <span className="wordmark">ChainTrace</span>
      </button>
      {children}
    </header>
  );
}
