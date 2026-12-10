// ChainTrace mark: three hex nodes on a directed chain; the solid node is the traced endpoint.
export default function Logo({ size = 22 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <g stroke="#71717A" strokeWidth="1.7" strokeLinecap="square"><line x1="10.80" y1="20.59" x2="12.70" y2="18.91" /><line x1="19.30" y1="13.09" x2="21.20" y2="11.41" /></g><polygon points="7.50,20.00 10.53,21.75 10.53,25.25 7.50,27.00 4.47,25.25 4.47,21.75" fill="none" stroke="#71717A" strokeWidth="1.7" /><polygon points="16.00,12.50 19.03,14.25 19.03,17.75 16.00,19.50 12.97,17.75 12.97,14.25" fill="none" stroke="#D4D4D8" strokeWidth="1.7" /><polygon points="24.50,5.00 27.53,6.75 27.53,10.25 24.50,12.00 21.47,10.25 21.47,6.75" fill="#FAFAFA" stroke="#FAFAFA" strokeWidth="1.7" />
    </svg>
  );
}
