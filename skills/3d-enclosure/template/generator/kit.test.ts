// The checks have to catch what goes wrong in real life, so each test breaks one thing. Doesn't depend on enclosure.ts.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { box, check, cyl, thread, type M, type Model, type Part, type Segment, type Vec3 } from './kit.ts'

const part = (name: string, solid: M, more: Partial<Part> = {}): Part => ({ name, label: name, kind: 'printable', color: 0, solid, held: 'test', ...more })
const up = (h: number): Segment[] => [{ move: [0, 0, h] }]
const two = (a: M, b: M, path: Segment[], more: Partial<Model> = {}): Model => ({
  title: 't', parts: [part('a', a), part('b', b)], assembly: [{ parts: ['a'] }, { parts: ['b'], path }], ...more,
})
const cup = box(30, 30, 20).subtract(box(20, 20, 20, 0, 0, 2))
const fails = (m: Model, re: RegExp) => assert.match(check(m).errors.join('\n'), re)
const passes = (m: Model) => assert.deepEqual(check(m).errors, [])

test('a block drops into a cup', () => passes(two(cup, box(19, 19, 10, 0, 0, 2), up(30))))
test('overlap in the final position', () => fails(two(cup, box(21, 19, 10, 0, 0, 2), up(30)), /final position: a overlaps b/))
test('fits when seated, but can not get there past a lip', () => {
  const lipped = cup.add(box(30, 30, 2, 0, 0, 18).subtract(box(16, 16, 4, 0, 0, 17)))
  fails(two(lipped, box(19, 19, 10, 0, 0, 2), up(30)), /^assembly step 2 \(b\): b hits a/m)
})
test('a two part path goes around the lip', () => {
  const side = cup.subtract(box(20, 20, 13, 20, 0, 1.9)).add(box(30, 30, 2, 0, 0, 18))
  passes(two(side, box(19, 19, 10, 0, 0, 2), [{ move: [0, 0, 1] }, { move: [40, 0, 0] }]))
})
test('path that stops too early', () => fails(two(cup, box(19, 19, 10, 0, 0, 2), up(5)), /still inside a/))
test('zero clearance is too tight', () => fails(two(cup, box(19.9, 19.9, 10, 0, 0, 2), up(30)), /too tight/))
test('no room for the screwdriver', () => {
  const m = two(cup, box(5, 5, 5, 0, 0, 2), up(30))
  m.assembly[1].tools = [cyl(50, 12, 7)]
  fails(m, /no room for the tool/)
})
test('blocked plug', () => fails(two(cup, box(5, 5, 5, 0, 0, 2), up(30), { access: [{ what: 'plug', solid: box(40, 4, 4, 30, 0, 5) }] }), /access, plug: a/))
test('button that can not be pressed', () => {
  const uses = [{ what: 'press', parts: ['b'], path: [{ move: [0, 0, -2] as Vec3 }] }]
  fails(two(cup, box(5, 5, 5, 0, 0, 3), up(30), { uses }), /use, press: b hits a/)
  passes(two(cup, box(5, 5, 5, 0, 0, 5), up(30), { uses }))
})
test('loose part', () => {
  const m = two(cup, box(19, 19, 10, 0, 0, 2), up(30))
  m.parts[1].held = undefined
  fails(m, /b is loose, nothing stops it towards \+z/)
})
test('floating piece, forgotten part', () => {
  fails(two(cup.add(box(1, 1, 1, 50)), box(5, 5, 5, 0, 0, 2), up(30)), /2 loose pieces/)
  const m = two(cup, box(5, 5, 5, 0, 0, 2), up(30))
  m.assembly.pop()
  fails(m, /never assembled: b/)
})
test('a nut screws off its thread, but does not pull off or turn the wrong way', () => {
  const bolt = thread(10, 1, 2.5, 0, 5).add(cyl(2, 14, -2))
  const nut = cyl(4, 15, 0.5).subtract(thread(10.35, 1, 2.5, -2.5, 5))
  const off = (turn: number): Segment[] => [{ move: [0, 0, 5], turn }]
  const turns = check(two(bolt, nut, off((360 * 5) / 2.5)))
  assert.deepEqual(turns.errors, [])
  assert.doesNotMatch(turns.warnings.map((w) => w.text).join('\n'), /a: .*overhang/) // smooth 45 deg flanks
  fails(two(bolt, nut, off(0)), /b hits a/)
  fails(two(bolt, nut, off((-360 * 5) / 2.5)), /b hits a/)
})
test('tilting around a hinge', () => {
  const path: Segment[] = [{ turn: 90, axis: [0, -1, 0], at: [-10, 0, 2] }, { move: [-30, 0, 0] }]
  const m = two(box(20, 20, 2), box(20, 20, 2, 0, 0, 2), path)
  m.assembly[1].play = 0 // it pivots on the edge it touches
  passes(m)
  path[0].turn = -90
  fails(two(box(20, 20, 2), box(20, 20, 2, 0, 0, 2), path), /b hits a/)
})
test('thin walls and overhangs are reported', () => {
  const warnings = check(two(cup.add(box(0.5, 10, 10, 0, 0, 1)), box(30, 30, 2, 0, 0, 22).add(box(5, 5, 3, 0, 0, 20)), up(30))).warnings.map((w) => w.text)
  assert.match(warnings.join('\n'), /a: wall thinner/)
  assert.match(warnings.join('\n'), /b: .*overhang/)
})
test('parts that must not touch', () => {
  const clearances = [{ parts: ['a', 'b'] as [string, string], min: 1, why: 'b floats' }]
  fails(two(cup, box(19, 19, 10, 0, 0, 3), up(30), { clearances }), /a is only 0.50 mm from b/)
  passes(two(cup, box(17, 17, 10, 0, 0, 4), up(30), { clearances }))
})
test('screw too short, too long, right', () => {
  const screws = (len: number) => two(cup, box(5, 5, 5, 0, 0, 2), up(30), { screws: [{ what: 'M3', d: 3, len, clamped: 2, hole: 10 }] })
  fails(screws(6), /longer screw/)
  fails(screws(16), /shorter screw/)
  passes(screws(10))
})
test('a reviewed warning comes back when it gets worse', () => {
  const m = two(cup, box(30, 30, 2, 0, 0, 22).add(box(5, 5, 3, 0, 0, 20)), up(30), { reviewed: [{ warning: 'overhang:b', upTo: 900, why: 'test' }] })
  assert.doesNotMatch(check(m).warnings.map((w) => w.id).join(), /overhang:b/)
  m.reviewed![0].upTo = 100
  assert.match(check(m).warnings.map((w) => w.id).join(), /overhang:b/)
})
test('parts prepared on the bench only meet each other, then travel together', () => {
  const wall = box(2, 30, 60, 20, 0, 2) // in the way of b's path, but not there yet on the bench
  const lid = box(10, 10, 4, 0, 0, 10)
  const m = (together: string[]): Model => ({
    title: 't',
    parts: [part('a', box(50, 50, 2)), part('wall', wall), part('lid', lid), part('b', box(4, 4, 4, 7, 0, 10))],
    assembly: [{ parts: ['a', 'wall'] }, { parts: ['b'], on: ['lid'], path: [{ move: [40, 0, 0] }] }, { parts: together, path: up(80) }],
  })
  passes(m(['lid', 'b']))
  fails(m(['lid']), /has to come with lid/)
  const direct = m(['lid', 'b'])
  direct.assembly = [{ parts: ['a', 'wall'] }, { parts: ['lid'], path: up(80) }, { parts: ['b'], path: [{ move: [40, 0, 0] }] }]
  fails(direct, /b hits wall/)
})
