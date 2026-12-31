import { useEffect, useRef, useState } from "react";

const CALM = "(prefers-reduced-motion: reduce)";
export const isCalm = () => window.matchMedia(CALM).matches;

export function useCalm() {
  const [calm, setCalm] = useState(isCalm);
  useEffect(() => {
    const m = window.matchMedia(CALM);
    const on = () => setCalm(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return calm;
}

/** Calls back once when the element scrolls into view. Elements already on screen, and calm readers, are left alone. */
function useArrival(ref, prepare, arrive) {
  useEffect(() => {
    const el = ref.current;
    if (!el || isCalm() || typeof IntersectionObserver === "undefined" || el.getBoundingClientRect().top < window.innerHeight) return undefined;
    prepare(el);
    const io = new IntersectionObserver((seen) => {
      // A fast scroll can pass the element between two looks, so one that is already above counts too.
      if (!seen.some((e) => e.isIntersecting || e.boundingClientRect.top < 0)) return;
      io.disconnect();
      arrive(el);
    }, { rootMargin: "0px 0px -8% 0px" });
    io.observe(el);
    return () => { io.disconnect(); el.classList.remove("is-waiting"); };
  }, []); // once per element: it must not run again when the page renders
}

/** A section heading whose words spring in once. The text is in the page from the start, one whole sentence. */
export function Spring({ as: Tag = "h2", className = "", children, ...rest }) {
  const ref = useRef(null);
  useArrival(ref, (el) => el.classList.add("is-waiting"), (el) => el.classList.replace("is-waiting", "is-springing"));
  const words = String(children).split(" ");
  return (
    <Tag ref={ref} className={`display ${className}`} {...rest}>
      {words.map((w, i) => [i > 0 && " ", <span className="word" key={i}>{w}</span>])}
    </Tag>
  );
}

/** A number that counts up once. Its final width is reserved, and screen readers only ever get the final value. */
export function Count({ to, digits = 0, suffix = "" }) {
  const ref = useRef(null);
  const text = (n) => n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }) + suffix;
  useArrival(ref, () => {}, (el) => {
    const start = performance.now();
    const step = (now) => {
      const k = Math.min(1, (now - start) / 1100);
      el.textContent = text(k === 1 ? to : to * (1 - (1 - k) ** 4));
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
  return <span className="count"><span className="count-room">{text(to)}</span><span className="count-now" ref={ref} aria-hidden="true">{text(to)}</span></span>;
}

/** Leans a card a little towards the pointer. CSS reads the two variables. */
export const tilt = {
  onPointerMove(e) {
    if (e.pointerType !== "mouse") return;
    const el = e.currentTarget, b = el.getBoundingClientRect();
    el.style.setProperty("--tx", ((e.clientX - b.left) / b.width - 0.5).toFixed(3));
    el.style.setProperty("--ty", ((e.clientY - b.top) / b.height - 0.5).toFixed(3));
  },
  onPointerLeave(e) {
    e.currentTarget.style.removeProperty("--tx");
    e.currentTarget.style.removeProperty("--ty");
  },
};
