// The Building page's 3D view (docs/building-3d.md): the building's model, traced from its plans,
// with each flat coloured as the floor plan colours it. Loaded only when 3D is chosen. The view keeps
// its canvas between the page's redraws (live updates) and only recolours; it draws when something
// changes (turning it, a new colour), never in a loop, so it costs nothing while it sits there.
import * as THREE from './vendor/three/three.module.js';
import { OrbitControls } from './vendor/three/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from './vendor/three/CSS2DRenderer.js';

const PAL = {
  light: { slab: '#E6DFD2', slabEdge: '#CFC6B5', corridor: '#F4F0E9', core: '#D3CBBD', plant: '#DCD4C6', bunk: '#E2E9F2',
    wall: '#FBFAF7', edge: '#9C927F', ghost: '#F6F3EE', ghostEdge: '#D6CDBD', sel: '#BA9947', surface: '#FFFFFF', none: '#F1EDE5',
    tone: { ok: '#BFE0CB', look: '#F3C49C', urgent: '#E2827D', void: '#DEDAD2', away: '#B9D1F0', offline: '#D2CEC6', calm: '#F4F1EA', in: '#E6D3A0', voidin: '#F3C49C' },
    temp: ['#2F6BB0', '#7FB0EA', '#D8E3D3', '#E9CF8E', '#C77A3A'] },
  dark: { slab: '#1B1B1B', slabEdge: '#3A3833', corridor: '#202020', core: '#4A4740', plant: '#38352F', bunk: '#2F3F52',
    wall: '#45423B', edge: '#6A655B', ghost: '#242424', ghostEdge: '#3A3833', sel: '#D0B067', surface: '#1E1E1E', none: '#2A2A2A',
    tone: { ok: '#2F5A40', look: '#6E4523', urgent: '#8E2E2E', void: '#2B2B2B', away: '#26446C', offline: '#333333', calm: '#3A3A3A', in: '#6B5622', voidin: '#6E4523' },
    temp: ['#1E3A5C', '#2E4D70', '#3C4A3A', '#6B5A2C', '#7A4420'] },
};
const ACCENT = new THREE.Color('#BA9947');
const WALL = 0.9;

// A flat's colour: its tone (alerts and occupancy), or its band of the chosen reading
function colourFor(p, c) {
  if (!c) return p.ghost;
  if (c.tone) return p.tone[c.tone] || p.tone.offline;
  if (c.band == null) return p.none;
  if (c.temp) return p.temp[c.band] || p.none;
  return '#' + new THREE.Color(p.surface).lerp(ACCENT, [0, 0.14, 0.26, 0.38, 0.5][c.band] || 0).getHexString();
}

const centre = (poly) => poly.reduce((c, [x, z]) => [c[0] + x / poly.length, c[1] + z / poly.length], [0, 0]);

function shape(poly) {
  const s = new THREE.Shape();
  poly.forEach(([x, z], i) => (i ? s.lineTo(x, -z) : s.moveTo(x, -z)));
  return s;
}
function prism(poly, depth, material, y = 0) {
  const g = new THREE.ExtrudeGeometry(shape(poly), { depth, bevelEnabled: false });
  g.rotateX(-Math.PI / 2);
  const m = new THREE.Mesh(g, material);
  m.position.y = y;
  return m;
}

// mount(host, opts): opts = { model, dark, level (id or ''), sel (flat or ''), colour(flat) →
// {tone}|{band, temp}|null, label(flat) → {tone, text, sub}, onPick(flat) }
export function mount(host, opts) {
  const p = opts.dark ? PAL.dark : PAL.light;
  const model = opts.model;
  const focus = opts.level ? model.levels.find((l) => l.id === opts.level) : null;
  const el = document.createElement('div');
  el.className = 'b3d__stage';
  host.appendChild(el);
  const W = () => Math.max(1, el.clientWidth), H = () => Math.max(1, el.clientHeight);
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  } catch (e) {
    el.remove();
    return null;   // no 3D on this computer: the app says so and keeps the floor plan
  }
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.setSize(W(), H());
  renderer.domElement.setAttribute('aria-hidden', 'true');
  el.appendChild(renderer.domElement);
  const labels = new CSS2DRenderer();
  labels.setSize(W(), H());
  labels.domElement.className = 'b3d__labels';
  el.appendChild(labels.domElement);

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, opts.dark ? 0x303030 : 0xa8a8a8, opts.dark ? 1.7 : 2.3));
  const sun = new THREE.DirectionalLight(0xffffff, opts.dark ? 1.4 : 1.6);
  sun.position.set(18, 30, 12);
  scene.add(sun);

  const mats = new Map();
  const mat = (kind, c, o = 1) => {
    const k = kind + c + o;
    if (!mats.has(k)) mats.set(k, kind === 'line' ? new THREE.LineBasicMaterial({ color: c, transparent: o < 1, opacity: o })
      : kind === 'basic' ? new THREE.MeshBasicMaterial({ color: c, transparent: o < 1, opacity: o })
        : new THREE.MeshLambertMaterial({ color: c, transparent: o < 1, opacity: o }));
    return mats.get(k);
  };
  const flatMeshes = [];   // {mesh, flat, edges, level}
  const tags = [];         // {obj, flat}
  const base = Math.min(...model.levels.map((l) => l.ffl));
  const model3 = new THREE.Group();
  scene.add(model3);

  const tag = (flat, x, y, z, group) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.flat = flat;
    b.className = 'b3d__tag';
    b.addEventListener('click', (e) => { e.stopPropagation(); opts.onPick(flat); });
    const o = new CSS2DObject(b);
    o.position.set(x, y, z);
    group.add(o);
    tags.push({ obj: o, el: b, flat });
  };
  const levelTag = (text, ghost, x, y, z, group) => {
    const d = document.createElement('div');
    d.className = 'b3d__level' + (ghost ? ' is-ghost' : '');
    d.textContent = text;
    const o = new CSS2DObject(d);
    o.position.set(x, y, z);
    group.add(o);
  };
  const nextAbove = (l) => model.levels.filter((x) => x.block === l.block && x.ffl > l.ffl && !x.deck).sort((a, b) => a.ffl - b.ffl)[0];
  const outline = (b) => (model.blocks.find((x) => x.id === b) || {}).outline;

  for (const L of model.levels) {
    const g = new THREE.Group();
    g.position.y = L.ffl - base;
    const same = focus && Math.abs(L.ffl - focus.ffl) < 0.01;
    g.userData.focus = !focus || same;
    model3.add(g);
    const known = L.plan !== false;
    if (!focus) {
      // The whole building: every room a block its floor's height, flats in their colour
      if (L.deck) continue;
      const above = nextAbove(L);
      const h = (above ? above.ffl : L.ffl + 2.85) - L.ffl - 0.28;
      for (const r of L.rooms) {
        const flat = r.flat != null && known ? String(r.flat) : null;
        const plain = { corridor: p.corridor, core: p.core, plant: p.plant }[r.kind] || p.ghost;
        const m = prism(r.poly, h, mat('lambert', plain));
        g.add(m);
        const e = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 30), mat('line', p.edge, 0.7));
        g.add(e);
        if (flat && (r.kind === 'studio' || r.kind === 'bunk')) {
          flatMeshes.push({ mesh: m, flat, edges: e, solid: true });
          const [cx, cz] = centre(r.poly);
          tag(flat, cx, h + 0.1, cz, g);
        }
      }
      const ol = outline(L.block) || L.rooms[0].poly;
      const xs = ol.map((q) => q[0]), zs = ol.map((q) => q[1]);
      levelTag((model.blocks.length > 1 ? L.block : '') + (L.short || L.name), !known, Math.min(...xs) - 0.6, h / 2, Math.max(...zs) + 0.4, g);
      continue;
    }
    // A chosen floor: the floors above lifted off, the ones below just their outline
    if (L.ffl > focus.ffl + 0.01) { g.visible = false; continue; }
    if (!same) {
      if (!L.deck && outline(L.block)) g.add(prism(outline(L.block), 0.22, mat('lambert', p.ghost, 0.5), -0.22));
      continue;
    }
    if (!L.deck && outline(L.block)) {
      g.add(prism(outline(L.block), 0.22, mat('lambert', p.slab), -0.22));
      g.add(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(outline(L.block).map(([x, z]) => new THREE.Vector3(x, 0.001, z))), mat('line', p.slabEdge)));
    }
    for (const r of L.rooms) {
      const flat = r.flat != null && known ? String(r.flat) : null;
      const plain = { corridor: p.corridor, core: p.core, plant: p.plant, bunk: p.bunk }[r.kind] || p.ghost;
      const tile = prism(r.poly, 0.05, mat('basic', plain));
      g.add(tile);
      const h = r.kind === 'bunk' ? 0.35 : r.kind === 'core' ? WALL * 1.15 : WALL;
      if (r.kind !== 'corridor') {
        r.poly.forEach((a, i) => {
          const b = r.poly[(i + 1) % r.poly.length];
          const dx = b[0] - a[0], dz = b[1] - a[1], len = Math.hypot(dx, dz);
          const box = new THREE.BoxGeometry(len + 0.09, h, 0.09);
          const w = new THREE.Mesh(box, mat('lambert', p.wall, known ? 1 : 0.35));
          w.position.set((a[0] + b[0]) / 2, h / 2, (a[1] + b[1]) / 2);
          w.rotation.y = -Math.atan2(dz, dx);
          g.add(w);
          const e = new THREE.LineSegments(new THREE.EdgesGeometry(box), mat('line', known ? p.edge : p.ghostEdge, 0.55));
          e.position.copy(w.position); e.rotation.copy(w.rotation);
          g.add(e);
        });
      }
      if (flat && (r.kind === 'studio' || r.kind === 'bunk')) {
        const ring = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(r.poly.map(([x, z]) => new THREE.Vector3(x, h + 0.02, z))), mat('line', p.sel));
        ring.visible = false;
        g.add(ring);
        flatMeshes.push({ mesh: tile, flat, edges: ring, solid: false });
        if (r.kind === 'studio') {
          const [cx, cz] = centre(r.poly);
          tag(flat, cx, h + 0.3, cz, g);
        }
      }
    }
  }

  // The camera: from the south-east, the whole of what's shown in view
  const box = new THREE.Box3();
  model3.children.forEach((g) => { if (g.userData.focus && g.visible) box.expandByObject(g); });
  const mid = box.getCenter(new THREE.Vector3());
  const sphere = box.getBoundingSphere(new THREE.Sphere());
  const camera = new THREE.PerspectiveCamera(28, W() / H(), 0.5, 1000);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.maxPolarAngle = Math.PI * 0.48;
  // Every corner of what's shown inside the view, with a margin, whatever the building's shape
  const corners = [];
  for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) corners.push(new THREE.Vector3(x, y, z));
  const home = () => {
    const az = focus ? 0.5 : 0.85, elv = focus ? 1.0 : 0.55;
    const dir = new THREE.Vector3(Math.cos(elv) * Math.sin(az), Math.sin(elv), Math.cos(elv) * Math.cos(az));
    camera.aspect = W() / H();
    let dist = sphere.radius * 0.8;
    for (let i = 0; i < 60; i++) {
      camera.position.copy(mid).addScaledVector(dir, dist);
      camera.lookAt(mid);
      camera.updateMatrixWorld();
      camera.updateProjectionMatrix();
      if (corners.every((c) => { const v = c.clone().project(camera); return Math.abs(v.x) < 0.88 && Math.abs(v.y) < 0.86 && v.z < 1; })) break;
      dist *= 1.06;
    }
    controls.target.copy(mid);
    controls.update();
  };
  home();

  let queued = false;
  const draw = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; renderer.render(scene, camera); labels.render(scene, camera); });
  };
  controls.addEventListener('change', draw);

  // Clicking a flat chooses it
  const ray = new THREE.Raycaster(), ptr = new THREE.Vector2();
  let down = null;
  renderer.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener('click', (e) => {
    if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return;   // a drag to turn it
    const r = renderer.domElement.getBoundingClientRect();
    ptr.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ptr, camera);
    const hit = ray.intersectObjects(flatMeshes.map((f) => f.mesh))[0];
    if (hit) opts.onPick(flatMeshes.find((f) => f.mesh === hit.object).flat);
  });
  const resize = new ResizeObserver(() => { camera.aspect = W() / H(); camera.updateProjectionMatrix(); renderer.setSize(W(), H()); labels.setSize(W(), H()); draw(); });
  resize.observe(el);

  const view = {
    el,
    // New colours and labels, as the flats change; the camera stays where it was
    recolour(colour, label, sel) {
      for (const f of flatMeshes) {
        const c = colourFor(p, colour(f.flat));
        f.mesh.material = f.solid ? mat('lambert', c) : mat('basic', c);
        if (f.solid) f.edges.material = mat('line', f.flat === sel ? p.sel : p.edge, f.flat === sel ? 1 : 0.7);
        else f.edges.visible = f.flat === sel;
      }
      for (const t of tags) {
        const l = label(t.flat);
        // The whole building names only flats that need someone, and the chosen one
        const shown = focus || ['urgent', 'look'].includes(l.tone) || t.flat === sel;
        t.obj.visible = Boolean(shown);
        t.el.className = `b3d__tag b3d__tag--${l.tone}${t.flat === sel ? ' is-sel' : ''}`;
        t.el.setAttribute('aria-label', l.aria);
        t.el.setAttribute('aria-pressed', String(t.flat === sel));
        t.el.innerHTML = focus && l.sub ? `<b>${l.text}</b><span>${l.sub}</span>` : `<b>${l.text}</b>`;
      }
      draw();
    },
    zoom(f) { camera.position.lerp(controls.target, f); controls.update(); },
    home() { home(); draw(); },
    destroy() {
      resize.disconnect();
      controls.dispose();
      scene.traverse((o) => { if (o.geometry) o.geometry.dispose(); });
      mats.forEach((m) => m.dispose());
      renderer.dispose();
      el.remove();
    },
  };
  return view;
}
