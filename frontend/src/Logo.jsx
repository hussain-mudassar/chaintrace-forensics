import { useId } from "react";

// The ChainTrace mark: two blocks whose chains reach for each other. public/chaintrace-mark.svg has the same geometry;
// favicon.svg adds a dark tile and a bolder cut for 16px.
const LOWER = "M43.2 298.3L108 265.6Q125 257 142 265.6L206.8 298.3Q230 310 230 336V417Q230 443 206.7 454.5L142 486.6Q125 495 108 486.6L43.3 454.5Q20 443 20 417V336Q20 310 43.2 298.3ZM30 319L125 364L156 347M125 364V484M123 257V238Q123 212 146.3 200.4L205 171";
const UPPER = "M305.2 57.3L370 24.6Q387 16 404 24.6L468.8 57.3Q492 69 492 95V176Q492 202 468.7 213.5L404 245.6Q387 254 370 245.6L305.3 213.5Q282 202 282 176V95Q282 69 305.2 57.3ZM292 78L387 123L418 106M387 123V243M388 263V282Q388 308 364.7 319.6L306 349";

export default function Logo() {
  const id = useId().replace(/:/g, "");
  return (
    <span className="logo-tile" aria-hidden="true">
      <svg className="logo" viewBox="0 0 512 512" focusable="false">
        <defs>
          <linearGradient id={id} gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="512" y2="0">
            <stop stopColor="#00f2fe" /><stop offset=".5" stopColor="#37c1fe" /><stop offset="1" stopColor="#4facfe" />
          </linearGradient>
        </defs>
        <g fill="none" stroke={`url(#${id})`} strokeWidth="40" strokeLinecap="round" strokeLinejoin="round">
          <path className="logo-lower" d={LOWER} /><path className="logo-upper" d={UPPER} />
        </g>
      </svg>
    </span>
  );
}
