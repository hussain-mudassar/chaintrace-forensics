// The hero in real time: glass blocks full of binary, joined by glowing links. Loaded as its own chunk after first paint.
// The camera and the rows were solved from the corners of the blocks in public/hero/blockchain.webp, so the first
// frame lies on top of the photo and the change from one to the other is hard to see.
import {
  AdditiveBlending, BackSide, BoxGeometry, BufferAttribute, BufferGeometry, CanvasTexture, Color, DepthTexture, DynamicDrawUsage, HalfFloatType,
  InstancedBufferAttribute, InstancedMesh, LinearFilter, LinearMipmapLinearFilter, Matrix4, Mesh, MeshBasicMaterial, MeshPhysicalMaterial,
  NoToneMapping, OrthographicCamera, PerspectiveCamera, PlaneGeometry, PMREMGenerator, Quaternion, Scene, ShaderMaterial, TorusGeometry,
  UnsignedIntType, Vector2, Vector3, Vector4, WebGLRenderer, WebGLRenderTarget, DoubleSide,
} from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";

// The photo, and where the phone crop sits in it, in photo pixels.
const PHOTO = { w: 2000, h: 1143 };
const CROP = { wide: [0, 0, 2000, 1143], phone: [640, 0, 1000, 1143] };
const CAMERA = { at: [5.08790885, -1.48507513, 4.54325778], turn: [0.02489032, 0.44617834, -0.19308798, 0.87351153], fov: 20.957 };
const STEP = 2.490172; // from one block to the next
const FOCUS = 6.95; // distance to the sharp block
// Rows run along x. `from` is the first slot and `count` the number of blocks; slot 0 of row one is the large block.
const ROWS = [
  { at: [0, 0, 0], from: -6, count: 8, near: true, speed: 1 },
  { at: [-5.346316, 2.80680862, -3.94870322], from: -10, count: 13, speed: 1 },
  { at: [-7.8407906, 4.35189773, -2.37910717], from: -9, count: 12, speed: 1 },
  { at: [-4.6439639, -0.92335733, -5.67767803], from: -5, count: 9, speed: 1 },
];
const PERIOD = 26; // seconds for one slot
const LINKS = 7, PITCH = 0.25;
const TILES = [8, 4]; // the atlas: sixteen hashes, two walls each
const FADE_S = 1.6; // the still picture gives way in this time, and only then does anything move

const TIERS = [
  { ratio: 2, glass: 1, taps: 40, samples: 4 },
  { ratio: 1.35, glass: 0.6, taps: 28, samples: 4 },
  { ratio: 1, glass: 0.5, taps: 20, samples: 2 },
  { ratio: 0.8, glass: 0, taps: 14, samples: 0 },
];

const bits = (hash) => [...hash.replace(/^0x/, "")].map((c) => parseInt(c, 16).toString(2).padStart(4, "0")).join("");

// Red: the readable digits. Green: the reversed ones that the glass throws back beside them.
function digitAtlas(hashes, size) {
  const canvas = document.createElement("canvas");
  canvas.width = TILES[0] * size;
  canvas.height = TILES[1] * size;
  const c = canvas.getContext("2d");
  c.fillStyle = "#000";
  c.fillRect(0, 0, canvas.width, canvas.height);
  c.globalCompositeOperation = "lighter";
  c.textAlign = "center";
  c.textBaseline = "middle";
  const rows = 8, pitch = (size * 0.94) / rows;
  const digit = (d, x, y, w, colour, flip) => {
    c.save();
    c.translate(x, y);
    c.scale((flip ? -1 : 1) * w, 1);
    c.fillStyle = colour;
    c.fillText(d, 0, 0);
    c.strokeStyle = colour;
    c.lineWidth = size * 0.004;
    c.strokeText(d, 0, 0);
    c.restore();
  };
  for (let t = 0; t < TILES[0] * TILES[1]; t++) {
    const left = t % 2 === 0;
    const text = bits(hashes[(t >> 1) % hashes.length]);
    const x0 = (t % TILES[0]) * size, y0 = Math.floor(t / TILES[0]) * size;
    let n = left ? 0 : 128;
    c.font = `700 ${pitch * 1.05}px Arial, "Liberation Sans", Helvetica, sans-serif`;
    for (let r = 0; r < rows; r++) {
      const y = y0 + size * 0.05 + pitch * (r + 0.5);
      const [count, a, b] = left ? [9, 0.32, 0.92] : [11, 0.03, 0.54];
      const adv = ((b - a) * size) / count;
      for (let i = 0; i < count; i++) digit(text[n++ % 256], x0 + a * size + adv * (i + 0.5), y, left ? 0.86 : 0.62, "#f00");
      const [k, from, to] = left ? [3, 0.03, 0.2] : [5, 0.72, 0.97];
      const step = ((to - from) * size) / k;
      for (let i = 0; i < k; i++) digit(text[n++ % 256], x0 + from * size + step * (i + 0.5), y, left ? 0.76 : 0.64, "#0f0", true);
    }
  }
  const map = new CanvasTexture(canvas);
  map.minFilter = LinearMipmapLinearFilter;
  map.magFilter = LinearFilter;
  map.anisotropy = 8;
  return map;
}

// Soft boxes in a dark room, drawn once into an environment map. Nothing is downloaded.
function room(renderer) {
  const scene = new Scene();
  const add = (colour, power, size, at) => {
    const m = new Mesh(new BoxGeometry(...size), new MeshBasicMaterial({ color: new Color(colour).multiplyScalar(power) }));
    m.position.set(...at);
    m.lookAt(0, 0, 0);
    scene.add(m);
  };
  scene.add(new Mesh(new BoxGeometry(24, 24, 24), new MeshBasicMaterial({ color: "#03090c", side: BackSide })));
  add("#8be9f4", 5, [7, 1.2, 0.1], [2, 9, 3]);
  add("#26b6cb", 3, [0.4, 6, 0.1], [-9, 1, 4]);
  add("#c9f7ff", 9, [0.5, 6, 0.1], [9, 0, -3]);
  add("#1c7f9c", 3, [7, 0.8, 0.1], [0, -9, -2]);
  add("#5aa9ff", 5, [3, 0.5, 0.1], [6, 3, 9]);
  add("#0f5a70", 1, [6, 3, 0.1], [-4, 2, -10]);
  const maker = new PMREMGenerator(renderer);
  const target = maker.fromScene(scene, 0.015);
  maker.dispose();
  scene.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
  return target;
}

function linkGeometry(around, along) {
  const g = new TorusGeometry(0.078, 0.034, around, along);
  const p = g.attributes.position;
  for (let i = 0; i < p.count; i++) p.setX(i, p.getX(i) + Math.max(-1, Math.min(1, p.getX(i) * 40)) * 0.082); // a ring drawn out into a chain link
  return g;
}

const QUAD = new BufferGeometry();
QUAD.setAttribute("position", new BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));
const FULL = "varying vec2 vUv; void main() { vUv = position.xy * 0.5 + 0.5; gl_Position = vec4(position.xy, 0.0, 1.0); }";
const pass = (fragmentShader, uniforms, defines) => new ShaderMaterial({ vertexShader: FULL, fragmentShader, uniforms, defines: defines || {}, depthTest: false, depthWrite: false });
const u = (value) => ({ value });

const DEPTH = `
  uniform sampler2D tDepth; uniform vec2 uNearFar; uniform float uFocus, uBlur;
  float dist(vec2 p) { float d = texture2D(tDepth, p).x * 2.0 - 1.0; return 2.0 * uNearFar.x * uNearFar.y / (uNearFar.y + uNearFar.x - d * (uNearFar.y - uNearFar.x)); }
  // Signed circle of confusion in units of picture height. Negative is nearer than the sharp block.
  float coc(float z) { float k = (z - uFocus) / z; return sign(k) * min(max(abs(k) - 0.075, 0.0) * 0.0195, 0.0125) * uBlur; }`;

const HALF = `varying vec2 vUv; uniform sampler2D tScene; ${DEPTH}
  void main() { gl_FragColor = vec4(min(texture2D(tScene, vUv).rgb, vec3(9.0)), coc(dist(vUv))); }`;

// Each sample is spread over its own circle, so the sharp block never leaks into the soft background.
const BOKEH = `varying vec2 vUv; uniform sampler2D tHalf; uniform vec2 uAspect; uniform float uBlur;
  void main() {
    vec4 here = texture2D(tHalf, vUv);
    vec3 sum = here.rgb; float n = 1.0, front = 0.0;
    float a = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) * 0.9;
    for (int i = 0; i < TAPS; i++) {
      float f = sqrt((float(i) + 0.5) / float(TAPS)), r = f * 0.0125 * uBlur;
      vec4 s = texture2D(tHalf, vUv + vec2(cos(a), sin(a)) * r * uAspect);
      a += 2.39996323;
      float reach = s.a < 0.0 ? -s.a : min(s.a, max(here.a, 0.0) * 1.6);
      float w = smoothstep(r - 0.0014, r + 0.0006, reach);
      sum += s.rgb * w; n += w;
      if (s.a < 0.0) front += w;
    }
    gl_FragColor = vec4(sum / n, clamp(front / float(TAPS) * 2.2, 0.0, 1.0));
  }`;

const DOWN = `varying vec2 vUv; uniform sampler2D tMap; uniform vec2 uPx; uniform float uCut;
  void main() {
    vec3 c = texture2D(tMap, vUv).rgb * 4.0;
    c += texture2D(tMap, vUv + uPx).rgb + texture2D(tMap, vUv - uPx).rgb;
    c += texture2D(tMap, vUv + vec2(uPx.x, -uPx.y)).rgb + texture2D(tMap, vUv - vec2(uPx.x, -uPx.y)).rgb;
    c /= 8.0;
    float l = max(c.r, max(c.g, c.b));
    gl_FragColor = vec4(c * (uCut > 0.0 ? smoothstep(uCut, uCut * 3.0, l) : 1.0), 1.0);
  }`;
const UP = `varying vec2 vUv; uniform sampler2D tMap, tMore; uniform vec2 uPx; uniform float uMix;
  void main() {
    vec3 c = vec3(0.0);
    for (int x = -1; x <= 1; x++) for (int y = -1; y <= 1; y++) c += texture2D(tMore, vUv + vec2(float(x), float(y)) * uPx).rgb * (x == 0 ? 2.0 : 1.0) * (y == 0 ? 2.0 : 1.0);
    gl_FragColor = vec4(texture2D(tMap, vUv).rgb + c / 16.0 * uMix, 1.0);
  }`;

const FINAL = `varying vec2 vUv; uniform sampler2D tScene, tSoft, tGlow; uniform vec4 uView; ${DEPTH}
  void main() {
    vec4 soft = texture2D(tSoft, vUv);
    float c = abs(coc(dist(vUv)));
    vec3 col = mix(min(texture2D(tScene, vUv).rgb, vec3(9.0)), soft.rgb, max(smoothstep(0.0004, 0.0022, c), smoothstep(0.02, 0.45, soft.a)));
    col += texture2D(tGlow, vUv).rgb * vec3(0.022, 0.062, 0.070);
    col = 1.0 - exp(-col * 1.35);
    vec2 p = uView.xy + vec2(vUv.x, 1.0 - vUv.y) * uView.zw;
    col *= 1.0 - 0.34 * smoothstep(0.35, 0.8, length((p - 0.5) * vec2(1.0, 0.8)));
    col = mix(12.92 * col, 1.055 * pow(max(col, vec3(1e-4)), vec3(1.0 / 2.4)) - 0.055, step(0.0031308, col));
    col += (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0; // hides banding in the dark
    gl_FragColor = vec4(col, 1.0);
  }`;

const BACKDROP = `varying vec2 vUv; uniform vec4 uView;
  void main() {
    vec2 p = uView.xy + vec2(vUv.x, 1.0 - vUv.y) * uView.zw;
    float a = exp(-dot((p - vec2(0.37, 0.27)) * vec2(2.3, 2.4), (p - vec2(0.37, 0.27)) * vec2(2.3, 2.4)));
    float b = exp(-dot((p - vec2(0.36, 0.98)) * vec2(3.0, 3.4), (p - vec2(0.36, 0.98)) * vec2(3.0, 3.4)));
    gl_FragColor = vec4(vec3(0.0005, 0.0012, 0.0015) + vec3(0.0070, 0.0118, 0.0140) * (a + 0.55 * b), 1.0);
  }`;

const DIGITS_V = `attribute vec3 aTile; attribute vec4 aGain; varying vec2 vUv; varying vec4 vGain; varying float vNear;
  void main() {
    vNear = aTile.z;
    vUv = (aTile.xy + uv) / vec2(${TILES[0]}.0, ${TILES[1]}.0); vGain = aGain;
    gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0);
  }`;
const DIGITS_F = `varying vec2 vUv; varying vec4 vGain; varying float vNear; uniform sampler2D tMap;
  void main() {
    vec4 t = texture2D(tMap, vUv);
    vec3 main = vec3(mix(0.075, 0.28, vNear), 0.86, 1.0) * vGain.x * (1.0 + 0.8 * vGain.w);
    vec3 back = mix(vec3(0.06, 0.42, 0.66), vec3(0.02, 0.10, 0.11), vGain.z);
    gl_FragColor = vec4(t.r * main + t.g * back * vGain.y * (1.0 + vGain.w), 1.0);
  }`;

/**
 * canvas     already in the page, over the photo
 * hashes     real transaction hashes; their binary form fills the blocks
 * onReady    the first frame is on the canvas
 * onFail     the scene can't or shouldn't run here: keep the photo
 * Returns null when there is no usable WebGL 2.
 */
export function createHero(canvas, { hashes, phone = false, adaptive = true, onReady, onFail }) {
  const gl = canvas.getContext("webgl2", { antialias: false, alpha: false, depth: false, stencil: false, powerPreference: "high-performance", failIfMajorPerformanceCaveat: true });
  if (!gl) return null;
  const renderer = new WebGLRenderer({ canvas, context: gl, antialias: false, depth: false });
  renderer.toneMapping = NoToneMapping;
  renderer.autoClear = false;
  const trash = [renderer];
  const own = (x) => { trash.push(x); return x; };

  let tier = phone ? 1 : 0;
  const rows = phone ? ROWS.slice(0, 3) : ROWS;
  const scene = new Scene();
  const env = own(room(renderer));
  scene.environment = env.texture;
  const camera = new PerspectiveCamera(CAMERA.fov, PHOTO.w / PHOTO.h, 1.2, 60);
  const flat = new OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const view = u(new Vector4(0, 0, 1, 1));

  const backdrop = new Mesh(QUAD, own(pass(BACKDROP, { uView: view })));
  backdrop.frustumCulled = false;
  backdrop.renderOrder = -1;
  scene.add(backdrop);

  // Blocks. The first row is real transmissive glass; the soft rows use the same material without the refraction pass.
  const blocks = rows.flatMap((row, r) => Array.from({ length: row.count }, (_, k) => ({ row, r, k, m: new Matrix4(), a: new Vector3(), b: new Vector3(), glow: 0, show: 1 })));
  const nearCount = rows[0].count, farCount = blocks.length - nearCount;
  const box = own(new RoundedBoxGeometry(1, 1, 1, 3, 0.03));
  const lit = (material) => {
    material.onBeforeCompile = (s) => {
      s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nattribute float aGlow; varying float vGlow; varying float vBevel;")
        .replace("#include <begin_vertex>", "#include <begin_vertex>\nvGlow = aGlow; vBevel = 1.0 - max(abs(normal.x), max(abs(normal.y), abs(normal.z)));");
      s.fragmentShader = s.fragmentShader.replace("#include <common>", "#include <common>\nvarying float vGlow; varying float vBevel;")
        .replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>
          float rim = pow(1.0 - abs(dot(normalize(vNormal), normalize(vViewPosition))), 3.0);
          totalEmissiveRadiance += vec3(0.05, 0.42, 0.52) * (rim * (0.06 + 1.2 * vGlow) + 0.04 * vGlow) + vec3(0.10, 0.55, 0.72) * vBevel * (0.35 + 6.0 * vGlow);`);
    };
    return own(material);
  };
  const plain = { color: "#0a2a35", roughness: 0.06, metalness: 0, envMapIntensity: 0.62, ior: 1.45, specularIntensity: 1 };
  const glass = lit(new MeshPhysicalMaterial({ ...plain, color: "#e2f5f9", transmission: 1, thickness: 0.34, ior: 1.16, attenuationColor: new Color("#3aa3b8"), attenuationDistance: 1.5, envMapIntensity: 1.5 }));
  const cheap = lit(new MeshPhysicalMaterial({ ...plain, color: "#010608", transparent: true, opacity: 0.62, envMapIntensity: 0.55, specularColor: new Color("#3fc4dc") }));
  const instanced = (geometry, material, count) => {
    const mesh = new InstancedMesh(geometry, material, count);
    mesh.instanceMatrix.setUsage(DynamicDrawUsage);
    mesh.frustumCulled = false;
    scene.add(mesh);
    own(mesh);
    return mesh;
  };
  const glowOf = (geometry, count) => {
    const g = own(geometry.clone());
    g.setAttribute("aGlow", new InstancedBufferAttribute(new Float32Array(count), 1).setUsage(DynamicDrawUsage));
    return g;
  };
  const nearBox = instanced(glowOf(box, nearCount), glass, nearCount);
  const farBox = instanced(glowOf(box, farCount), cheap, farCount);

  // Digits: the front and the back wall of every block, and in the sharp row a faint second image and a reflection on the floor.
  const wall = (x, y, z, ry, rx, sx = 0.98, sy = 0.98) => new Matrix4().compose(new Vector3(x, y, z), new Quaternion().setFromAxisAngle(new Vector3(rx ? 1 : 0, rx ? 0 : 1, 0), rx || ry), new Vector3(sx, sy, 1));
  const HALF_PI = Math.PI / 2;
  const WALLS = [
    { m: wall(0, 0, 0.455, 0, 0), side: 0, gain: [6, 1.9, 0] },
    { m: wall(-0.1, 0, -0.42, 0, 0), side: 1, gain: [7, 1.5, 1] },
    { m: wall(0.13, -0.03, 0.12, 0, 0, 0.92), side: 0, gain: [0.07, 0, 0] },
    { m: wall(-0.42, 0, 0, HALF_PI, 0, 0.9), side: 1, gain: [0.1, 0.1, 1] },
    { m: wall(0, -0.485, 0, 0, -HALF_PI, 0.9, 0.86), side: 1, gain: [0.7, 0.6, 0] },
  ];
  const signs = blocks.flatMap((b) => WALLS.slice(0, b.row.near ? 5 : 2).map((w) => ({ b, w })));
  const sheet = own(new PlaneGeometry(1, 1));
  const tile = new Float32Array(signs.length * 3), gain = new InstancedBufferAttribute(new Float32Array(signs.length * 4), 4).setUsage(DynamicDrawUsage);
  signs.forEach(({ b, w }, i) => {
    const t = ((b.k * 3 + b.r * 5) % 16) * 2 + w.side;
    tile.set([t % TILES[0], TILES[1] - 1 - Math.floor(t / TILES[0]), b.row.near ? 1 : 0], i * 3);
  });
  sheet.setAttribute("aTile", new InstancedBufferAttribute(tile, 3));
  sheet.setAttribute("aGain", gain);
  const atlas = own(digitAtlas(hashes, phone ? 256 : 384));
  atlas.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  // Not flagged transparent, so the glass in front refracts them.
  const digits = instanced(sheet, own(new ShaderMaterial({ vertexShader: DIGITS_V, fragmentShader: DIGITS_F, uniforms: { tMap: u(atlas) }, side: DoubleSide, blending: AdditiveBlending, depthWrite: false })), signs.length);
  digits.renderOrder = 1;

  // Links.
  const chains = rows.flatMap((row, r) => Array.from({ length: row.count }, (_, k) => ({ row, r, from: k, to: (k + 1) % row.count })));
  const linkSkin = lit(new MeshPhysicalMaterial({ color: "#04323c", roughness: 0.14, metalness: 0, clearcoat: 1, clearcoatRoughness: 0.05, envMapIntensity: 0.9 }));
  const baseCompile = linkSkin.onBeforeCompile;
  linkSkin.onBeforeCompile = (s) => {
    baseCompile(s);
    s.fragmentShader = s.fragmentShader.replace("totalEmissiveRadiance += vec3(0.05, 0.42, 0.52) * (rim * (0.06 + 1.2 * vGlow) + 0.04 * vGlow) + vec3(0.10, 0.55, 0.72) * vBevel * (0.35 + 6.0 * vGlow);", `
      vec3 n = normalize(vNormal);
      float vein = 0.5 + 0.5 * sin(n.x * 7.0 + n.y * 5.0 + n.z * 3.0);
      float edge = pow(1.0 - abs(dot(n, normalize(vViewPosition))), 1.4);
      totalEmissiveRadiance += mix(vec3(0.004, 0.24, 0.32), vec3(0.55, 2.5, 2.8), pow(clamp(edge * 0.85 + vein * 0.5, 0.0, 1.0), 2.4)) * (1.0 + 3.0 * vGlow);`);
  };
  const nearLinks = instanced(glowOf(own(linkGeometry(14, 40)), nearCount * LINKS), linkSkin, nearCount * LINKS);
  const farLinks = instanced(glowOf(own(linkGeometry(7, 18)), farCount * LINKS), linkSkin, farCount * LINKS);

  // Targets and passes.
  const uniforms = { tDepth: u(null), uNearFar: u(new Vector2(camera.near, camera.far)), uFocus: u(FOCUS), uBlur: u(1) };
  const half = own(pass(HALF, { tScene: u(null), ...uniforms }));
  const bokeh = own(pass(BOKEH, { tHalf: u(null), uAspect: u(new Vector2(1, 1)), uBlur: uniforms.uBlur }, { TAPS: TIERS[tier].taps }));
  const down = own(pass(DOWN, { tMap: u(null), uPx: u(new Vector2()), uCut: u(0) }));
  const up = own(pass(UP, { tMap: u(null), tMore: u(null), uPx: u(new Vector2()), uMix: u(0.62) }));
  const final = own(pass(FINAL, { tScene: u(null), tSoft: u(null), tGlow: u(null), uView: view, ...uniforms }));
  const screen = new Mesh(QUAD, final);
  screen.frustumCulled = false;
  let targets = null;
  const run = (material, target) => {
    screen.material = material;
    renderer.setRenderTarget(target);
    renderer.render(screen, flat);
  };

  let size = [0, 0];
  const build = () => {
    const [w, h] = size;
    if (!w || !h) return;
    targets?.all.forEach((t) => { t.depthTexture?.dispose(); t.dispose(); });
    const t = TIERS[tier];
    const ratio = Math.min(window.devicePixelRatio || 1, t.ratio);
    renderer.setPixelRatio(ratio);
    renderer.setSize(w, h, false);
    const [W, H] = [Math.max(2, Math.floor(w * ratio)), Math.max(2, Math.floor(h * ratio))];
    const make = (x, y, extra) => new WebGLRenderTarget(Math.max(1, x), Math.max(1, y), { type: HalfFloatType, minFilter: LinearFilter, magFilter: LinearFilter, depthBuffer: false, ...extra });
    const main = make(W, H, { depthBuffer: true, samples: t.samples, depthTexture: new DepthTexture(W, H, UnsignedIntType) });
    const a = make(W >> 1, H >> 1), b = make(W >> 1, H >> 1);
    const chain = Array.from({ length: 6 }, (_, i) => [make(W >> (i + 2), H >> (i + 2)), make(W >> (i + 2), H >> (i + 2))]);
    targets = { main, a, b, chain, all: [main, a, b, ...chain.flat()] };
    if (t.glass) { nearBox.material = glass; renderer.transmissionResolutionScale = t.glass; } else nearBox.material = cheap;
    if (bokeh.defines.TAPS !== t.taps) { bokeh.defines.TAPS = t.taps; bokeh.needsUpdate = true; }
  };

  // The photo sits in a box with object-fit: cover. The camera shows the same part of the same picture.
  const frame = (w, h, posX, posY) => {
    const [cx, cy, cw, ch] = CROP[phone ? "phone" : "wide"];
    const s = Math.max(w / cw, h / ch);
    const x = cx * s + (cw * s - w) * posX, y = cy * s + (ch * s - h) * posY;
    camera.setViewOffset(PHOTO.w * s, PHOTO.h * s, x, y, w, h);
    camera.updateProjectionMatrix();
    view.value.set(x / (PHOTO.w * s), y / (PHOTO.h * s), w / (PHOTO.w * s), h / (PHOTO.h * s));
    bokeh.uniforms.uAspect.value.set((PHOTO.h * s) / w, (PHOTO.h * s) / h);
    if (size[0] !== w || size[1] !== h) { size = [w, h]; build(); }
  };

  const state = { t: 0, pointer: new Vector2(), eased: new Vector2(), scroll: 0, easedScroll: 0 };
  const turn = new Quaternion(...CAMERA.turn), eye = new Vector3(...CAMERA.at);
  const q = new Quaternion(), q2 = new Quaternion(), v = new Vector3(), v2 = new Vector3(), one = new Vector3(1, 1, 1), m = new Matrix4();
  const X = new Vector3(1, 0, 0), Y = new Vector3(0, 1, 0), Z = new Vector3(0, 0, 1);
  const right = new Vector3(1, 0, 0).applyQuaternion(turn), upward = new Vector3(0, 1, 0).applyQuaternion(turn);
  const smooth = (a, b, x) => { const k = Math.max(0, Math.min(1, (x - a) / (b - a))); return k * k * (3 - 2 * k); };

  // Where the light of a followed payment is, in slots of the row. It runs ahead of the blocks and lights each one it reaches.
  const pulseAt = (row, r, t) => {
    const n = row.count + 2, every = 6.4;
    return row.from - 1 + (((t + 3.1 + r * 1.7) / every) % 1) * n;
  };

  function pose(time) {
    const t = Math.max(0, time);
    const start = smooth(0, 3, t); // movement grows from the still picture
    for (const b of blocks) {
      const { row, r, k } = b;
      const go = Math.max(0, t - 0.6) * start / PERIOD;
      // The sharp row lingers with a block in the large position, then moves on to the next.
      const moved = row.near ? go - (Math.sin(go * 2 * Math.PI) / (2 * Math.PI)) * 0.9 : go;
      const slot = (k + moved * row.speed) % row.count;
      const at = row.from + slot;
      const ph = k * 1.9 + r * 2.7;
      b.at = at;
      b.show = smooth(0, 0.5, slot) * smooth(row.count, row.count - 0.35, slot);
      const pulse = pulseAt(row, r, t);
      b.glow = start * (Math.exp(-(((at - pulse) / (at > pulse ? 0.16 : 0.85)) ** 2)));
      v.set(row.at[0] + at * STEP, row.at[1] + start * 0.035 * Math.sin(t * 0.7 + ph), row.at[2] + start * 0.02 * Math.sin(t * 0.5 + ph * 1.3));
      q.setFromAxisAngle(Y, start * 0.13 * Math.sin(t * 0.38 + ph)).multiply(q2.setFromAxisAngle(X, start * 0.07 * Math.sin(t * 0.31 + ph * 0.7)));
      b.m.compose(v, q, v2.setScalar(Math.max(0.001, b.show)));
      b.a.set(-0.5, 0, 0).applyMatrix4(b.m);
      b.b.set(0.5, 0, 0).applyMatrix4(b.m);
    }
    blocks.forEach((b, i) => {
      const mesh = i < nearCount ? nearBox : farBox, j = i < nearCount ? i : i - nearCount;
      mesh.setMatrixAt(j, b.m);
      mesh.geometry.attributes.aGlow.array[j] = b.glow * b.show;
    });
    signs.forEach(({ b, w }, i) => {
      digits.setMatrixAt(i, m.multiplyMatrices(b.m, w.m));
      const dim = b.show * (b.row.near ? 1 : 0.95);
      gain.array.set([w.gain[0] * dim, w.gain[1] * dim, w.gain[2], b.glow], i * 4);
    });
    let base = 0;
    rows.forEach((row, r) => {
      const pulse = pulseAt(row, r, t);
      for (let k = 0; k < row.count; k++) {
        const from = blocks[base + k], to = blocks[base + ((k + 1) % row.count)];
        const joined = to.at > from.at; // the last block of a row has no next one until it comes round again
        const mesh = r === 0 ? nearLinks : farLinks, first = (r === 0 ? k : base - nearCount + k) * LINKS;
        const p0 = from.b, p1 = joined ? to.a : v2.copy(from.b).add(X.clone().multiplyScalar(STEP - 1));
        const len = p0.distanceTo(p1);
        for (let i = 0; i < LINKS; i++) {
          const f = 0.5 + ((i - (LINKS - 1) / 2) * PITCH) / len;
          const body = Math.sin(Math.PI * Math.max(0, Math.min(1, f)));
          v.lerpVectors(p0, p1, f);
          const lag = f * 1.9;
          v.y += body * (-0.018 + start * 0.032 * Math.sin(t * 0.9 - lag + k + r));
          v.z += body * start * 0.03 * Math.sin(t * 0.7 - lag * 1.2 + k * 2 + r);
          q.setFromUnitVectors(X, p1.clone().sub(p0).normalize());
          q.multiply(q2.setFromAxisAngle(X, (i % 2 ? HALF_PI : 0) + 0.72 + body * start * 0.2 * Math.sin(t * 0.6 - lag + k)));
          q.multiply(q2.setFromAxisAngle(Z, body * start * 0.05 * Math.sin(t * 0.9 - lag * 1.5 + k)));
          mesh.setMatrixAt(first + i, m.compose(v, q, one));
          const slot = from.at + 0.2 + f * 0.6;
          mesh.geometry.attributes.aGlow.array[first + i] = joined ? start * Math.exp(-(((slot - pulse) / 0.13) ** 2)) : 0;
        }
      }
      base += row.count;
    });
    [nearBox, farBox, nearLinks, farLinks].forEach((mesh) => { mesh.instanceMatrix.needsUpdate = true; mesh.geometry.attributes.aGlow.needsUpdate = true; });
    digits.instanceMatrix.needsUpdate = true;
    gain.needsUpdate = true;

    // The pointer moves the eye a little around the large block; scrolling lifts it and brings it closer.
    const { eased, easedScroll } = state;
    camera.position.copy(eye).addScaledVector(right, eased.x * 0.42 + start * 0.05 * Math.sin(t * 0.21)).addScaledVector(upward, eased.y * -0.3 + easedScroll * 0.9);
    camera.position.addScaledVector(v.copy(eye).normalize(), -easedScroll * 0.9);
    camera.quaternion.copy(turn)
      .multiply(q.setFromAxisAngle(Y, (eased.x * 0.42 * 0.8) / FOCUS))
      .multiply(q.setFromAxisAngle(X, ((eased.y * 0.3 - easedScroll * 0.9) * 0.8) / FOCUS));
    uniforms.uFocus.value = FOCUS - easedScroll * 0.9;
  }

  function draw() {
    const { main, a, b, chain } = targets;
    uniforms.tDepth.value = main.depthTexture;
    renderer.setRenderTarget(main);
    renderer.clear();
    renderer.render(scene, camera);
    half.uniforms.tScene.value = main.texture;
    run(half, a);
    bokeh.uniforms.tHalf.value = a.texture;
    run(bokeh, b);
    let from = b;
    chain.forEach(([target], i) => {
      down.uniforms.tMap.value = from.texture;
      down.uniforms.uPx.value.set(1 / from.width, 1 / from.height);
      down.uniforms.uCut.value = i ? 0 : 0.22;
      run(down, target);
      from = target;
    });
    let more = chain[chain.length - 1][0];
    for (let i = chain.length - 2; i >= 0; i--) {
      up.uniforms.tMap.value = chain[i][0].texture;
      up.uniforms.tMore.value = more.texture;
      up.uniforms.uPx.value.set(1 / more.width, 1 / more.height);
      run(up, chain[i][1]);
      more = chain[i][1];
    }
    final.uniforms.tScene.value = main.texture;
    final.uniforms.tSoft.value = b.texture;
    final.uniforms.tGlow.value = more.texture;
    run(final, null);
  }

  let raf = 0, last = 0, playing = false, ended = false, shown = false, count = 0, slow = 0;
  const stop = () => { cancelAnimationFrame(raf); raf = 0; last = 0; };
  // Forty frames at a time: when most of them are late, the next lighter setting is used. Past the lightest, the photo returns.
  const watch = (ms) => {
    if (!adaptive || state.t < 0.4) return;
    count += 1;
    if (ms > 21) slow += 1;
    if (count < 40) return;
    const late = slow / count, bad = ms > 70;
    count = 0; slow = 0;
    if (late < 0.5) return;
    if (tier < TIERS.length - 1) { tier += 1; build(); } else if (bad) { api.dispose(); onFail?.(); }
  };
  const tick = (now) => {
    raf = 0;
    if (!playing || ended) return;
    const ms = last ? now - last : 16;
    last = now;
    const dt = Math.min(0.05, ms / 1000);
    state.t += dt;
    const ease = 1 - Math.exp(-dt * 3.2);
    state.eased.lerp(state.pointer, ease);
    state.easedScroll += (state.scroll - state.easedScroll) * ease;
    pose(state.t);
    draw();
    watch(ms);
    if (playing && !ended) raf = requestAnimationFrame(tick);
  };
  const lost = (e) => { e.preventDefault(); api.dispose(); onFail?.(); };
  canvas.addEventListener("webglcontextlost", lost);

  const api = {
    frame,
    pointer: (x, y) => state.pointer.set(x, y),
    scroll: (s) => { state.scroll = Math.max(0, Math.min(1, s)); },
    play() { if (!playing && !ended) { playing = true; last = 0; if (!raf && shown) raf = requestAnimationFrame(tick); } },
    pause() { playing = false; stop(); },
    /** One still frame at `t` seconds. Used for the first frame and for comparing with the photo. */
    still(t) { state.t = t; pose(t); draw(); },
    dispose() {
      if (ended) return;
      ended = true;
      playing = false;
      stop();
      canvas.removeEventListener("webglcontextlost", lost);
      targets?.all.forEach((t) => { t.depthTexture?.dispose(); t.dispose(); });
      trash.reverse().forEach((x) => x.dispose());
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
  api.start = async () => {
    if (!targets) return;
    pose(0);
    await renderer.compileAsync(scene, camera);
    if (ended) return;
    api.still(0);
    shown = true;
    onReady?.();
    state.t = -FADE_S;
    if (playing && !raf) raf = requestAnimationFrame(tick);
  };
  return api;
}
