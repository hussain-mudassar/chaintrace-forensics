// ChainTrace mark: the path drawing at its smallest. A filled square (the traced wallet), one turn, and an
// open circle (the address the money reached). Same geometry as public/chaintrace-mark.svg and favicon.svg.
export default function Logo({ size = 26 }) {
  return (
    <svg className="logo" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <path className="logo-line" d="M7 8V24H20" />
      <rect className="logo-root" x="2" y="3" width="10" height="10" />
      <circle className="logo-end" cx="24.5" cy="24" r="4.5" />
    </svg>
  );
}
