// ChainTrace mark: three hex nodes on a directed chain; the solid node is the traced endpoint.
// Ink (#111111) chain with a burnt-orange (#D9541E) traced node. Same geometry as public/chaintrace-mark.svg and public/favicon.svg. With `animated`, a packet
// travels the chain and the endpoint pulses (CSS transform/opacity only; off under reduced motion).
export default function Logo({ size = 22, animated = false }) {
  return (
    <svg className={`logo${animated ? " logo-live" : ""}`} width={size} height={size} viewBox="0 0 32 32"
         aria-hidden="true" focusable="false">
      <g stroke="#111111" strokeWidth="1.7" strokeLinecap="square">
        <line x1="10.80" y1="20.59" x2="12.70" y2="18.91" />
        <line x1="19.30" y1="13.09" x2="21.20" y2="11.41" />
      </g>
      <polygon points="7.50,20.00 10.53,21.75 10.53,25.25 7.50,27.00 4.47,25.25 4.47,21.75" fill="none" stroke="#6B645A" strokeWidth="1.7" />
      <polygon points="16.00,12.50 19.03,14.25 19.03,17.75 16.00,19.50 12.97,17.75 12.97,14.25" fill="none" stroke="#111111" strokeWidth="1.7" />
      {animated && <circle className="logo-packet" cx="7.5" cy="23.5" r="1.35" fill="#D9541E" />}
      {animated && (
        <polygon className="logo-ring" points="24.50,3.60 28.74,6.05 28.74,10.95 24.50,13.40 20.26,10.95 20.26,6.05"
                 fill="none" stroke="#D9541E" strokeWidth="0.9" />
      )}
      <polygon points="24.50,5.00 27.53,6.75 27.53,10.25 24.50,12.00 21.47,10.25 21.47,6.75" fill="#D9541E" stroke="#D9541E" strokeWidth="1.7" />
    </svg>
  );
}
