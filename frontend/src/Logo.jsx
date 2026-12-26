// ChainTrace mark: the eclipse at its smallest. The dark disc is the traced wallet, lit from behind, and one
// ray of its money breaks away. public/chaintrace-mark.svg has this geometry; favicon.svg is a simpler cut that stays readable at 16px.
export default function Logo({ size = 34 }) {
  return (
    <svg className="logo" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <circle className="logo-rim" cx="12" cy="20" r="11.5" />
      <circle className="logo-disc" cx="10.6" cy="21.4" r="10.6" />
      <path className="logo-ray" d="M17.27 10.92L31.8 0.2L21.08 14.73Z" />
    </svg>
  );
}
