import { useEffect, useRef, useState } from "react";
import { Count, useCalm } from "./motion.jsx";

const PHONE = "(max-width: 767px), (orientation: portrait)";

/** The photo, and over it the same scene in real time once that is ready. If it never is, the photo stays. */
function Scene({ hashes, paused }) {
  const box = useRef(null);
  const calm = useCalm();
  const [phone, setPhone] = useState(() => window.matchMedia(PHONE).matches);
  const still = useRef(paused);
  still.current = paused;
  const sync = useRef(() => {});

  useEffect(() => {
    const m = window.matchMedia(PHONE);
    const on = () => setPhone(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);

  useEffect(() => {
    if (calm || navigator.connection?.saveData) return undefined;
    const el = box.current;
    const section = el.closest(".hero");
    const img = el.querySelector("img");
    const canvas = document.createElement("canvas");
    canvas.className = "hero-canvas";
    let gone = false, scene = null, seen = true, timer = 0, idle = 0;
    const leave = () => { canvas.classList.remove("is-live"); setTimeout(() => canvas.remove(), 900); };
    const place = () => {
      const [x, y] = getComputedStyle(img).objectPosition.split(" ").map((v) => parseFloat(v) / 100);
      scene?.frame(el.clientWidth, el.clientHeight, x, y);
    };
    sync.current = () => { if (seen && !document.hidden && !still.current) scene?.play(); else scene?.pause(); };
    const point = (e) => { if (e.pointerType === "mouse") scene?.pointer((e.clientX / window.innerWidth) * 2 - 1, (e.clientY / window.innerHeight) * 2 - 1); };
    const scrolled = () => scene?.scroll(window.scrollY / section.offsetHeight);
    const wake = () => sync.current();
    const io = new IntersectionObserver((list) => { seen = list[list.length - 1].isIntersecting; wake(); });
    const ro = new ResizeObserver(place);

    const begin = async () => {
      const { createHero } = await import("./heroScene.js");
      if (gone) return;
      el.append(canvas);
      scene = createHero(canvas, { hashes, phone, onReady: () => canvas.classList.add("is-live"), onFail: leave });
      if (!scene) { canvas.remove(); return; }
      place();
      io.observe(section);
      ro.observe(el);
      window.addEventListener("pointermove", point, { passive: true });
      window.addEventListener("scroll", scrolled, { passive: true });
      document.addEventListener("visibilitychange", wake);
      scrolled();
      wake();
      await scene.start();
    };
    const load = () => begin().catch(() => { scene?.dispose(); canvas.remove(); });
    // Well after first paint: the form and the words never wait for it.
    if (window.requestIdleCallback) idle = window.requestIdleCallback(load, { timeout: 2000 }); else timer = setTimeout(load, 400);
    return () => {
      gone = true;
      clearTimeout(timer);
      if (idle) window.cancelIdleCallback(idle);
      io.disconnect();
      ro.disconnect();
      window.removeEventListener("pointermove", point);
      window.removeEventListener("scroll", scrolled);
      document.removeEventListener("visibilitychange", wake);
      scene?.dispose();
      canvas.remove();
    };
  }, [calm, phone, hashes]);

  useEffect(() => sync.current(), [paused]);

  return (
    <div className="hero-art" ref={box} aria-hidden="true">
      <picture>
        <source media={PHONE} srcSet="/hero/blockchain-phone.webp" />
        <img src="/hero/blockchain.webp" srcSet="/hero/blockchain-1280.webp 1280w, /hero/blockchain.webp 2000w" sizes="126vw" width="2000" height="1143" alt="" decoding="async" fetchpriority="high" />
      </picture>
    </div>
  );
}

const LINES = [["Follow", "the", "money."], ["Block", "by", "block."]];
const bounce = (e) => {
  const c = e.target.classList;
  if (e.pointerType === "mouse" && c.contains("letter")) c.add("is-hit");
};
const settle = (e) => { if (e.animationName === "letter-hit") e.target.classList.remove("is-hit"); };

/** One sentence for screen readers, and the same words as loose letters for the eye. */
function Headline() {
  let n = 0;
  return (
    <h1 id="hero-h" className="display hero-title">
      <span className="sr-only">Follow the money. Block by block.</span>
      <span aria-hidden="true" onPointerOver={bounce} onAnimationEnd={settle}>
        {LINES.map((line, i) => (
          <span className={i ? "hero-line is-ice" : "hero-line"} key={i}>
            {line.map((word, j) => (
              <span key={word}>{j > 0 && " "}<span className={`hero-word w-${(n += 1)}`}><span className="hero-float">
                {[...word].map((l, k) => <span className="letter" key={k}>{l}</span>)}
              </span></span></span>
            ))}
          </span>
        ))}
      </span>
    </h1>
  );
}

export default function Hero({ hashes, facts, onTrace, onOpenReal, busy }) {
  const [paused, setPaused] = useState(false);
  const calm = useCalm();
  return (
    <section className={`hero dark${paused ? " is-paused" : ""}`} aria-labelledby="hero-h">
      <Scene hashes={hashes} paused={paused} />
      <div className="page hero-body">
        <div className="hero-words">
          <p className="eyebrow">Ethereum wallet forensics</p>
          <Headline />
          <p className="hero-lead">Paste one wallet address. ChainTrace follows the ETH and tokens that left it, and cites the exact transaction behind every finding.</p>
          <div className="buttons">
            <button type="button" className="btn btn-main btn-big" onClick={onTrace}>Trace a wallet</button>
            <button type="button" className="btn btn-big" aria-disabled={busy || undefined} onClick={onOpenReal}>Open a real case</button>
          </div>
        </div>
        <div className="hero-bottom">
          <dl className="hero-facts">
            {facts.map(([n, label]) => <div key={label}><dt>{label}</dt><dd className="display"><Count to={n} /></dd></div>)}
          </dl>
          {!calm && (
            <button type="button" className="motion-toggle" onClick={() => setPaused(!paused)}>
              <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d={paused ? "M3 1.5v11l9-5.500z" : "M3 1.500h3v11H3zM8 1.500h3v11H8z"} /></svg>
              {paused ? "Play motion" : "Pause motion"}
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
