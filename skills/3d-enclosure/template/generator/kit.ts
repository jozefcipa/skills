// Enclosure kit: shape helpers, STL export and the real-life checks. Project geometry lives in enclosure.ts.
// All units mm, z up, z = 0 is the table. Everything is modelled in its final, assembled position.
import Module from 'manifold-3d'
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import pino from 'pino'

const wasm = await Module()
wasm.setup()
// always import these from here: solids from a second manifold instance can not be combined with the ones in this file
export const { Manifold, CrossSection } = wasm
export type M = InstanceType<typeof Manifold>
export type Vec3 = [number, number, number]

export const log = pino(process.env.NODE_ENV === 'production' ? {} : {
  transport: { target: 'pino-pretty', options: { ignore: 'pid,hostname,time' } },
})

// ---------------------------------------------------------------- model description

export type Part = {
  name: string // file name
  label: string
  kind: 'printable' | 'mockup' // mockup = bought part, only modelled for the checks and the preview
  color: number
  solid: M
  translucent?: boolean // printed in clear filament: keeps its colour in the one-colour view and lights up with the LEDs
  explode?: Vec3 // direction (and relative distance) in the exploded view
  print?: Vec3 // euler rotation in degrees into the print orientation
  held?: string // how the part is kept in place when it's not by shape alone: 'glued', 'M2 self-tapping thread', ...
}
// One piece of a movement, always described from the seated position OUTWARDS (the way you take it apart).
// turn = degrees around `axis` (default: the move direction) through `at` (default: origin).
// Unscrewing a right-handed thread upwards: { move: [0, 0, h], turn: (360 * h) / pitch }
export type Segment = { move?: Vec3, turn?: number, axis?: Vec3, at?: Vec3 }
export type Step = {
  parts: string[] // parts that move together in this step (e.g. a board already glued to its holder)
  path?: Segment[] // required for every step but the first. Must end completely outside of what is already assembled
  on?: string[] // prepared separately, e.g. a light glued into a lid before the lid goes on: only these parts are there yet. A later step moves all of them together
  tools?: M[] // solids that need free space while the part is seated: screwdriver, fingers, soldering iron
  play?: number // sideways wobble the path has to survive, default 0.1. Set 0 only for an intended press fit
}
export type Model = {
  title: string
  parts: Part[]
  assembly: Step[] // in the real order, the first step is the part everything goes into
  access?: { what: string, solid: M }[] // space that has to stay free when finished: USB plug, finger on a button
  uses?: { what: string, parts: string[], path: Segment[] }[] // movement during use: button press, switch travel, hinge
  clearances?: { parts: [string, string], min: number, why: string }[] // parts that must never touch, e.g. something that floats on a sensor
  screws?: { what: string, d: number, len: number, clamped: number, hole: number, min?: number }[] // clamped = length inside the loose part, hole = depth of the threaded hole. Thread engagement has to be at least `min` (default 2 * d)
  allow?: { parts: [string, string], max: number, why: string }[] // intended overlap in mm3, e.g. a self-tapping screw in its pilot hole
  reviewed?: { warning: string, upTo: number, why: string }[] // a warning that was looked at and is fine, comes back when it grows above upTo
  extras?: { name: string, solid: M, print?: Vec3 }[] // print-only: variants to try, or a small cut-out of a part to test a fit first
  leds?: { part: string, at: Vec3, dir?: Vec3, size?: Vec3, turn?: number, color?: string }[] // at = centre of the LED's base
  section?: { angle?: number, at?: Vec3 } // default section plane: contains z and the direction `angle`, goes through `at`
  mono?: { label: string, color: number } // real filament colour, default black
  printer?: { bed?: Vec3, minWall?: number }
}

// ---------------------------------------------------------------- shapes

export const SEG = 128
export const cyl = (h: number, r: number, z = 0, r2 = r) => Manifold.cylinder(h, r, r2, SEG).translate([0, 0, z])
export const box = (x: number, y: number, z: number, cx = 0, cy = 0, z0 = 0) =>
  Manifold.cube([x, y, z], true).translate([cx, cy, z0 + z / 2])
export const revolve = (pts: [number, number][]) => Manifold.revolve(new CrossSection([pts], 'EvenOdd'), SEG)
export const union = (ms: M[]) => Manifold.union(ms)

// Right-handed single start thread with 45 deg flanks, as a solid cylinder with root radius `root` and crest root + depth.
// For the nut subtract the same thread with root + ~0.35 clearance. Bolt and nut mesh when their z0 differ by k * pitch.
export function thread(root: number, depth: number, pitch: number, z0: number, z1: number): M {
  const flat = (pitch - 2 * depth) / 2
  if (flat <= 0) {
    throw new Error('thread: pitch must be more than 2 * depth')
  }
  const tooth = (u: number) => {
    u = ((u % pitch) + pitch) % pitch
    return Math.max(0, Math.min(depth, u - flat, pitch - u))
  }
  // A grid of points around the cylinder whose radius follows the tooth. A twisted extrusion would be shorter to write,
  // but it makes long slivers that leave ~0.25 mm steps in the flanks
  const n = 128
  const rows = Math.max(1, Math.ceil(((z1 - z0) / pitch) * 20))
  const verts: number[] = []
  for (let k = 0; k <= rows; k++) {
    const z = z0 + ((z1 - z0) * k) / rows
    for (let i = 0; i < n; i++) {
      const t = (2 * Math.PI * i) / n
      const r = root + tooth(z - z0 - (pitch * i) / n)
      verts.push(r * Math.cos(t), r * Math.sin(t), z)
    }
  }
  const [bottom, top] = [(rows + 1) * n, (rows + 1) * n + 1]
  verts.push(0, 0, z0, 0, 0, z1)
  const tris: number[] = []
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n
    for (let k = 0; k < rows; k++) {
      const [a, b, c, d] = [k * n + i, k * n + j, (k + 1) * n + j, (k + 1) * n + i]
      tris.push(a, b, c, a, c, d)
    }
    tris.push(bottom, j, i, top, rows * n + i, rows * n + j)
  }
  return Manifold.ofMesh(new wasm.Mesh({ numProp: 3, vertProperties: new Float32Array(verts), triVerts: new Uint32Array(tris) }))
}

// ---------------------------------------------------------------- checks

const EPS = 0.01 // mm3, below this it's mesh noise of touching faces
const STEP = 0.25 // mm between checked positions (or 30 deg when screwing, 5 deg when only turning). ponytail: sampled, not a true sweep - ribs thinner than this could be skipped
const NUDGE = 1 // a part that can move this far in the finished assembly counts as loose

const norm = (v: Vec3) => Math.hypot(...v)
const unit = (v: Vec3): Vec3 => v.map((x) => x / norm(v)) as Vec3
const cross = (a: Vec3, b: Vec3): Vec3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]

// rotate around the axis k through `at` (Rodrigues), then move. Column-major 4x4
function pose(k: Vec3, deg: number, at: Vec3, move: Vec3): number[] {
  const a = (deg * Math.PI) / 180
  const [c, s, v] = [Math.cos(a), Math.sin(a), 1 - Math.cos(a)]
  const [x, y, z] = k
  const r = [
    [c + x * x * v, x * y * v - z * s, x * z * v + y * s],
    [y * x * v + z * s, c + y * y * v, y * z * v - x * s],
    [z * x * v - y * s, z * y * v + x * s, c + z * z * v],
  ]
  const t = r.map((row, i) => at[i] + move[i] - row.reduce((sum, q, j) => sum + q * at[j], 0))
  return [r[0][0], r[1][0], r[2][0], 0, r[0][1], r[1][1], r[2][1], 0, r[0][2], r[1][2], r[2][2], 0, t[0], t[1], t[2], 1]
}

const apart = (a: M, b: M) => {
  const [p, q] = [a.boundingBox(), b.boundingBox()]
  return [0, 1, 2].some((i) => p.max[i] <= q.min[i] || q.max[i] <= p.min[i])
}

// overlap volume and where it is
function overlap(a: M, b: M): { vol: number, at: string } {
  if (apart(a, b)) {
    return { vol: 0, at: '' }
  }
  const hit = a.intersect(b)
  const vol = hit.isEmpty() ? 0 : hit.volume()
  const bb = hit.boundingBox()
  const at = vol > 0 ? `x ${((bb.min[0] + bb.max[0]) / 2).toFixed(1)} y ${((bb.min[1] + bb.max[1]) / 2).toFixed(1)} z ${((bb.min[2] + bb.max[2]) / 2).toFixed(1)}` : ''
  hit.delete()
  return { vol, at }
}

export type Warning = { id: string, size: number, text: string }
export function check(model: Model): { errors: string[], warnings: Warning[] } {
  const errors: string[] = []
  const warnings: Warning[] = []
  const warn = (id: string, size: number, text: string) => {
    if (!model.reviewed?.some((x) => x.warning === id && size <= x.upTo)) {
      warnings.push({ id, size, text })
    }
  }
  const byName = new Map(model.parts.map((p) => [p.name, p]))
  const get = (name: string) => {
    const p = byName.get(name)
    if (!p) {
      throw new Error(`unknown part "${name}"`)
    }
    return p
  }
  const allowed = (a: string, b: string) =>
    model.allow?.find((x) => x.parts.includes(a) && x.parts.includes(b))?.max ?? 0
  for (const a of model.allow ?? []) {
    a.parts.forEach(get)
  }
  if (byName.size !== model.parts.length) {
    throw new Error('part names must be unique')
  }

  // 0. solids are sane. Printables are one piece - a floating bit would fall off the print
  for (const p of model.parts) {
    if (p.solid.isEmpty() || p.solid.status() !== 'NoError') {
      throw new Error(`${p.name}: empty or broken solid (${p.solid.status()})`)
    }
    const pieces = p.solid.decompose()
    if (p.kind === 'printable' && pieces.length > 1) {
      errors.push(`${p.name}: falls apart into ${pieces.length} loose pieces`)
    }
    pieces.forEach((x) => x.delete())
  }

  // 1. nothing overlaps in the final position, every pair
  for (const [i, a] of model.parts.entries()) {
    for (const b of model.parts.slice(i + 1)) {
      const { vol, at } = overlap(a.solid, b.solid)
      if (vol > allowed(a.name, b.name) + EPS) {
        errors.push(`final position: ${a.name} overlaps ${b.name} by ${vol.toFixed(2)} mm3 at ${at}`)
      }
    }
  }

  // moves `parts` along the path, returns the parts in their end position
  const walk = (what: string, parts: string[], path: Segment[], others: string[], play: number): M[] => {
    if (!parts.length) {
      throw new Error(`${what}: no parts to move`)
    }
    let done: { seg: Segment, f: number }[] = []
    const reported = new Set<string>()
    const at = (name: string, segs: { seg: Segment, f: number }[], shift: Vec3) => {
      let m = get(name).solid
      for (const { seg, f } of segs) {
        const move = (seg.move ?? [0, 0, 0]).map((x) => x * f) as Vec3
        const axis = unit(seg.axis ?? (seg.move && norm(seg.move) > 0 ? seg.move : [0, 0, 1]))
        m = m.transform(pose(axis, (seg.turn ?? 0) * f, seg.at ?? [0, 0, 0], move) as never)
      }
      return m.translate(shift)
    }
    for (const seg of path) {
      const len = norm(seg.move ?? [0, 0, 0])
      if (len === 0 && !seg.turn) {
        throw new Error(`${what}: path segment without move or turn`)
      }
      const n = Math.max(1, Math.ceil(len / STEP), Math.ceil(Math.abs(seg.turn ?? 0) / (len > 0 ? 30 : 5)))
      const wobbleEvery = Math.max(1, Math.round(n / Math.max(len, Math.abs(len > 0 ? 0 : seg.turn!) / 20))) // the play is tried about once per mm
      const dir = unit(len > 0 ? seg.move! : seg.axis ?? [0, 0, 1])
      const side = unit(cross(dir, Math.abs(dir[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0]))
      const side2 = cross(dir, side)
      const shifts: Vec3[] = [[0, 0, 0]]
      if (play > 0) {
        for (const s of [side, side2]) {
          shifts.push(s.map((x) => x * play) as Vec3, s.map((x) => -x * play) as Vec3)
        }
      }
      for (let i = 1; i <= n; i++) {
        if (reported.size === parts.length * others.length) {
          break // everything already collided, no news to come
        }
        const roomy = new Set<string>() // pairs with more room than the play here, no need to try the wobble
        for (const name of parts) {
          for (const [k, shift] of shifts.entries()) {
            if (k > 0 && i % wobbleEvery !== 0 && i !== 1) {
              continue
            }
            const m = at(name, [...done, { seg, f: i / n }], shift)
            for (const o of others) {
              const key = `${name}|${o}`
              if (reported.has(key) || (k > 0 && roomy.has(key))) {
                continue
              }
              if (k === 0) {
                // the distance query is ~200x faster than an intersection when the parts are apart
                const other = get(o).solid
                const gap = apart(m, other) ? Infinity : m.minGap(other, Math.max(play, 0.01))
                if (gap >= Math.max(play, 0.01) * 0.999 && gap !== Infinity) {
                  roomy.add(key)
                }
                if (gap > 0) {
                  continue
                }
              }
              const { vol, at: where } = overlap(m, get(o).solid)
              if (vol > allowed(name, o) + EPS) {
                reported.add(key)
                const dist = (len * i) / n
                errors.push(`${what}: ${name} hits ${o} ${dist.toFixed(2)} mm${seg.turn ? ` / ${((seg.turn * i) / n).toFixed(0)} deg` : ''} along segment ${path.indexOf(seg) + 1}`
                  + `${k > 0 ? `, only with ${play} mm play - too tight` : ''} (${vol.toFixed(2)} mm3 at ${where})`)
              }
            }
            m.delete()
          }
        }
      }
      done = [...done, { seg, f: 1 }]
    }
    return parts.map((p) => at(p, done, [0, 0, 0]))
  }

  // 2. the real assembly, step by step: every part can travel to its place past everything that is already there
  const placed: string[] = []
  for (const [i, step] of model.assembly.entries()) {
    const what = `assembly step ${i + 1} (${step.parts.join(' + ')})`
    for (const p of step.parts) {
      get(p)
      if (placed.includes(p)) {
        throw new Error(`${what}: ${p} is already assembled`)
      }
    }
    const there = step.on ?? placed
    for (const p of step.on ?? []) {
      get(p)
      const joins = model.assembly.findIndex((s) => !s.on && s.parts.includes(p))
      if (joins < i || step.parts.some((x) => !model.assembly[joins].parts.includes(x))) {
        errors.push(`${what}: has to come with ${p} in one later step`)
      }
    }
    if (i > 0 || step.on) {
      if (!step.path?.length) {
        throw new Error(`${what}: needs a path`)
      }
      const ends = walk(what, step.parts, step.path, there, step.play ?? 0.1)
      for (const [j, end] of ends.entries()) {
        const inside = there.filter((o) => !apart(end, get(o).solid))
        if (inside.length) {
          errors.push(`${what}: the path of ${step.parts[j]} ends while still inside ${inside.join(', ')} - make it longer, so the whole way out is checked`)
        }
      }
    }
    if (!step.tools?.length && step.parts.some((p) => /screw|bolt|nut/i.test(p) && !model.assembly.slice(0, i).some((s) => s.parts.includes(p)))) {
      warn(`tool:${step.parts[0]}`, 0, `${what}: no tool modelled, so nobody checked that a screwdriver gets there`)
    }
    for (const tool of step.tools ?? []) {
      for (const o of there) {
        const { vol, at } = overlap(tool, get(o).solid)
        if (vol > EPS) {
          errors.push(`${what}: no room for the tool, ${o} is in the way (${vol.toFixed(2)} mm3 at ${at})`)
        }
      }
    }
    if (!step.on) {
      placed.push(...step.parts)
    }
  }
  const missing = model.parts.filter((p) => !placed.includes(p.name))
  if (missing.length) {
    errors.push(`never assembled: ${missing.map((p) => p.name).join(', ')}`)
  }

  // 3. finished: plugs and fingers get where they have to, moving parts move
  for (const { what, solid } of model.access ?? []) {
    for (const p of model.parts) {
      const { vol, at } = overlap(solid, p.solid)
      if (vol > EPS) {
        errors.push(`access, ${what}: ${p.name} is in the way (${vol.toFixed(2)} mm3 at ${at})`)
      }
    }
  }
  for (const u of model.uses ?? []) {
    walk(`use, ${u.what}`, u.parts, u.path, model.parts.map((p) => p.name).filter((n) => !u.parts.includes(n)), 0)
  }

  for (const { parts: [a, b], min, why } of model.clearances ?? []) {
    const gap = get(a).solid.minGap(get(b).solid, min + 1)
    if (gap < min - 0.001) {
      errors.push(`clearance: ${a} is only ${gap.toFixed(2)} mm from ${b}, needs ${min} (${why})`)
    }
  }
  for (const x of model.screws ?? []) {
    const engaged = x.len - x.clamped
    const min = x.min ?? 2 * x.d
    if (engaged < min || engaged > x.hole) {
      errors.push(`screw, ${x.what}: ${engaged.toFixed(1)} mm of thread, needs ${min.toFixed(1)}..${x.hole.toFixed(1)} - ${engaged < min ? 'longer' : 'shorter'} screw`)
    }
  }

  // 4. nothing is loose: pushed 1 mm any way, every part has to run into something (or say how it is held).
  // The base part is the reference the others are held against
  for (const p of model.parts) {
    if (p.held || p.name === model.assembly[0].parts[0]) {
      continue
    }
    const free = (['x', 'y', 'z'] as const).flatMap((axis, i) => [1, -1].flatMap((s) => {
      const d: Vec3 = [0, 0, 0]
      d[i] = s * NUDGE
      const m = p.solid.translate(d)
      const blocked = model.parts.some((o) => o !== p && !apart(m, o.solid) && m.minGap(o.solid, 0.01) === 0
        && overlap(m, o.solid).vol > overlap(p.solid, o.solid).vol + EPS)
      m.delete()
      return blocked ? [] : [`${s > 0 ? '+' : '-'}${axis}`]
    }))
    if (free.length) {
      errors.push(`${p.name} is loose, nothing stops it towards ${free.join(', ')} - hold it, or set \`held\` to how it is fixed`)
    }
  }

  // 5. printability, in the print orientation
  const bed = model.printer?.bed ?? [220, 220, 220]
  const minWall = model.printer?.minWall ?? 0.8
  for (const p of [...model.parts.filter((x) => x.kind === 'printable'), ...model.extras ?? []]) {
    const m = onBed(p)
    const { max, min } = m.boundingBox()
    if ([0, 1, 2].some((i) => max[i] - min[i] > bed[i])) {
      errors.push(`${p.name}: ${[0, 1, 2].map((i) => (max[i] - min[i]).toFixed(0)).join(' x ')} mm doesn't fit the ${bed.join(' x ')} bed`)
    }
    const foot = m.slice(0.05).area()
    if (foot < 30) {
      warn(`bed:${p.name}`, 30 - foot, `${p.name}: only ${foot.toFixed(0)} mm2 touches the bed - other orientation or a brim`)
    }
    const over = overhang(m)
    if (over.area > 1) {
      warn(`overhang:${p.name}`, over.area, `${p.name}: ${over.area.toFixed(0)} mm2 of overhang steeper than 50 deg, most of it at z ${over.z.toFixed(1)} (print orientation) - fine only if it is a short bridge`)
    }
    let thin = { area: 0, z: 0 }
    for (let z = 0.25; z < max[2]; z += 0.5) {
      const s = m.slice(z)
      const rest = s.subtract(s.offset(-minWall / 2 + 0.01, 'Round').offset(minWall / 2 + 0.02, 'Round')).decompose()
      const area = Math.max(0, ...rest.map((r) => r.area()))
      if (area > thin.area) {
        thin = { area, z }
      }
    }
    if (thin.area > minWall ** 2) {
      warn(`thin:${p.name}`, thin.area, `${p.name}: wall thinner than ${minWall} mm, worst at z ${thin.z.toFixed(1)} (print orientation)`)
    }
  }
  return { errors, warnings }
}

// ---------------------------------------------------------------- export

function onBed(p: { solid: M, print?: Vec3 }): M {
  const m = p.print ? p.solid.rotate(p.print) : p.solid
  const bb = m.boundingBox()
  return m.translate([-(bb.min[0] + bb.max[0]) / 2, -(bb.min[1] + bb.max[1]) / 2, -bb.min[2]])
}

function* triangles(m: M): Generator<{ p: number[][], n: number[], area: number }> {
  const { vertProperties: v, triVerts: t, numProp } = m.getMesh()
  for (let i = 0; i < t.length; i += 3) {
    const p = [0, 1, 2].map((k) => [0, 1, 2].map((c) => v[t[i + k] * numProp + c]))
    const n = cross(p[1].map((x, c) => x - p[0][c]) as Vec3, p[2].map((x, c) => x - p[0][c]) as Vec3)
    const len = norm(n) || 1
    yield { p, n: n.map((x) => x / len), area: len / 2 }
  }
}

function overhang(m: M): { area: number, z: number } {
  let [area, z, biggest] = [0, 0, 0]
  const layers = new Map<number, number>()
  for (const t of triangles(m)) {
    const mid = (t.p[0][2] + t.p[1][2] + t.p[2][2]) / 3
    if (t.n[2] < -0.77 && mid > 0.05) {
      area += t.area
      const layer = Math.round(mid * 2) / 2
      const sum = (layers.get(layer) ?? 0) + t.area
      layers.set(layer, sum)
      if (sum > biggest) {
        [biggest, z] = [sum, layer]
      }
    }
  }
  return { area, z }
}

export function toSTL(m: M): Buffer {
  const tris = [...triangles(m)]
  const buf = Buffer.alloc(84 + tris.length * 50)
  buf.writeUInt32LE(tris.length, 80)
  tris.forEach(({ p, n }, i) => [...n, ...p.flat()].forEach((x, k) => buf.writeFloatLE(x, 84 + i * 50 + k * 4)))
  return buf
}

// Estimated dimensions are marked with a MEASURE comment, they are listed until somebody measures them
const guesses = () => readdirSync(import.meta.dirname)
  .filter((f) => f.endsWith('.ts') && !/^(kit|shots)\b/.test(f))
  .flatMap((f) => readFileSync(join(import.meta.dirname, f), 'utf8').split('\n').flatMap((line, i) => /\/\/.*\bMEASURE\b/.test(line) ? [`${f}:${i + 1} ${line.trim()}`] : []))

// build:  stl/ + preview, always written, so a failure can be looked at
// export: print/ as well, but only when the design is verified
// check:  writes nothing, also fails when print/ isn't what this design would export
export function run(model: Model, mode: 'build' | 'export' | 'check') {
  const root = join(import.meta.dirname, '..')
  const [stlDir, printDir] = [join(root, 'stl'), join(root, 'print')]
  const result = check(model)
  const { errors, warnings } = result
  for (const a of model.allow ?? []) {
    log.info(`accepted overlap: ${a.parts.join(' / ')} - ${a.why}`)
  }
  for (const p of model.parts.filter((x) => x.held)) {
    log.info(`not checked for being loose: ${p.name} - ${p.held}`)
  }
  for (const r of model.reviewed ?? []) {
    log.info(`reviewed: ${r.warning} up to ${r.upTo} - ${r.why}`)
  }

  if (mode !== 'check') {
    const clean = (dir: string) => {
      mkdirSync(dir, { recursive: true })
      readdirSync(dir).filter((f) => f.endsWith('.stl')).forEach((f) => rmSync(join(dir, f)))
    }
    clean(stlDir)
    const parts = model.parts.map((p) => {
      const stl = toSTL(p.solid)
      writeFileSync(join(stlDir, `${p.name}.stl`), stl)
      const { min, max } = p.solid.boundingBox()
      log.info(`${p.name.padEnd(14)} ${[0, 1, 2].map((i) => (max[i] - min[i]).toFixed(1)).join(' x ')} mm, z ${min[2].toFixed(1)}..${max[2].toFixed(1)}`)
      return { name: p.name, label: p.label, kind: p.kind, color: p.color, translucent: p.translucent, explode: p.explode ?? [0, 0, 0], stl: stl.toString('base64') }
    })
    const data = {
      title: model.title,
      parts,
      assembly: model.assembly.map(({ parts, path, on }) => ({ parts, path: path ?? [], on })),
      leds: model.leds ?? [],
      section: model.section ?? {},
      mono: model.mono ?? { label: 'Black', color: 0x17181a },
      problems: [...errors, ...warnings.map((w) => w.text)],
      failed: errors.length > 0,
    }
    // a .js file instead of fetch(), so the preview also works from file:// and on hosts that only serve web types
    writeFileSync(join(import.meta.dirname, 'preview-data.js'), `window.MODEL = ${JSON.stringify(data)}\n`)
    if (mode === 'export') {
      clean(printDir)
    }
  }

  if (mode !== 'check') {
    const { artifact } = JSON.parse(readFileSync(join(import.meta.dirname, 'package.json'), 'utf8'))
    log.info(artifact ? `shared preview, update it with this build: ${artifact}` : 'no shared preview yet, "artifact" in generator/package.json is empty')
  }

  warnings.forEach((w) => log.warn(`${w.text} [${w.id}, size ${Math.ceil(w.size)}]`))
  errors.forEach((e) => log.error(e))
  const guessed = guesses()
  if (guessed.length) {
    log.warn(`${guessed.length} dimension(s) are still estimates:\n  ${guessed.join('\n  ')}`)
  }
  const fail = (why: string) => {
    log.error(why)
    process.exitCode = 1
  }
  if (errors.length) {
    return fail(`NOT BUILDABLE: ${errors.length} problem(s)`)
  }
  if (mode === 'build') {
    return log.info(`design is free of conflicts${warnings.length ? `, ${warnings.length} warning(s) to review` : ''}. Run the export for the print files`)
  }
  if (warnings.length) {
    return fail(`NOT FINAL: fix the ${warnings.length} warning(s), or add them to \`reviewed\` with the reason why they are fine`)
  }

  const files = new Map<string, Buffer>([
    ...model.parts.filter((p) => p.kind === 'printable').map((p) => [`${p.name}${p.translucent ? '-translucent' : ''}.stl`, toSTL(onBed(p))] as const),
    ...(model.extras ?? []).map((p) => [`${p.name}.stl`, toSTL(onBed(p))] as const),
  ])
  if (mode === 'export') {
    files.forEach((stl, f) => writeFileSync(join(printDir, f), stl))
    return log.info(`VERIFIED: ${model.assembly.length} assembly steps, ready to print: ${[...files.keys()].map((f) => `print/${f}`).join(', ')}`)
  }
  const onDisk = existsSync(printDir) ? readdirSync(printDir).filter((f) => f.endsWith('.stl')) : []
  const stale = [
    ...[...files].filter(([f, stl]) => !onDisk.includes(f) || !readFileSync(join(printDir, f)).equals(stl)).map(([f]) => f),
    ...onDisk.filter((f) => !files.has(f)),
  ]
  if (stale.length) {
    return fail(`print/ doesn't match the design, export it again: ${stale.join(', ')}`)
  }
  log.info('VERIFIED: the design is free of conflicts and print/ is up to date')
}

// node enclosure.ts [build | export | check]
export function main(model: Model) {
  const mode = process.argv[2] ?? 'build'
  if (mode !== 'build' && mode !== 'export' && mode !== 'check') {
    throw new Error(`unknown mode "${mode}", use build, export or check`)
  }
  run(model, mode)
}
