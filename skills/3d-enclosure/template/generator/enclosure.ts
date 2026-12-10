// EXAMPLE to replace: a box with a screwed lid for a small board with an LED and a USB port.
// Commands: run `just` one folder up
import { pathToFileURL } from 'node:url'
import { box, cyl, main, union, type Model, type M } from './kit.ts'

// All dimensions in mm. Measure the real parts and tweak these.
export const P = {
  wall: 2,
  floor: 2,
  fit: 0.3, // gap around bought parts, per side
  inner: { x: 66, y: 30.6, z: 14 },
  board: { x: 50, y: 30, t: 1.6, z: 6 }, // z = underside
  usb: { w: 9, h: 3.2, d: 7, plugW: 12, plugH: 7 }, // plug = the moulded part of the cable, not only the metal tip
  boss: { x: 28.9, r: 3.5, pilot: 1.6, depth: 8 },
  screw: { d: 2, len: 8, head: 3.8, headH: 1.3, hole: 2.4 }, // M2x8 self-tapping
  led: { size: 5, h: 1.6, window: 8 },
}

export function model(): Model {
  const { inner: I, board: B, boss, screw, usb } = P
  const top = P.floor + I.z
  const boardTop = B.z + B.t
  const [ox, oy] = [I.x + 2 * P.wall, I.y + 2 * P.wall]
  const lidTop = top + P.wall
  const bossXs = [-boss.x, boss.x]
  const corners = [[-22, -12], [22, -12], [-22, 12], [22, 12]]
  const usbZ = boardTop + usb.h / 2

  const tray = box(ox, oy, top)
    .subtract(box(I.x, I.y, I.z + 1, 0, 0, P.floor))
    .add(union(bossXs.map((x) => cyl(top - P.floor + 0.5, boss.r, P.floor - 0.5).translate([x, 0, 0]))))
    .add(union(corners.map(([x, y]) => box(4, 4, B.z - P.floor + 0.5, x, y, P.floor - 0.5)))) // standoffs
    .subtract(union(bossXs.map((x) => cyl(boss.depth + 1, boss.pilot / 2, top - boss.depth).translate([x, 0, 0]))))
    .subtract(box(usb.plugW + 1, P.wall * 2, usb.plugH + 1, 0, oy / 2, usbZ - (usb.plugH + 1) / 2))

  const lid = box(ox, oy, P.wall, 0, 0, top)
    .add(union(corners.map(([x, y]) => box(3, 3, top - boardTop + 0.5, x, y, boardTop)))) // posts that press the board down
    .subtract(cyl(P.wall + 2, P.led.window / 2, top - 1))
    .subtract(union(bossXs.map((x) => cyl(P.wall + 2, screw.hole / 2, top - 1).translate([x, 0, 0]))))

  const board = box(B.x, B.y, B.t, 0, 0, B.z)
    .add(box(usb.w, usb.d, usb.h, 0, B.y / 2 - usb.d / 2, boardTop - 0.01))
    .add(box(P.led.size, P.led.size, P.led.h, 0, 0, boardTop - 0.01).subtract(box(20, 20, 20, 0, 0, boardTop))) // the preview draws the LED itself

  const screwAt = (x: number) => cyl(screw.headH, screw.head / 2, lidTop).add(cyl(screw.len + 0.01, screw.d / 2, lidTop - screw.len)).translate([x, 0, 0])
  const driver = (x: number): M => cyl(100, 3, lidTop + screw.headH).translate([x, 0, 0])
  const up = (h: number) => [{ move: [0, 0, h] as [number, number, number] }]

  return {
    title: 'Example Enclosure',
    parts: [
      { name: 'tray', label: 'Tray', kind: 'printable', color: 0x3f74c4, solid: tray },
      { name: 'lid', label: 'Lid', kind: 'printable', color: 0xf0a020, solid: lid, explode: [0, 0, 1], print: [180, 0, 0] },
      { name: 'board', label: 'Board', kind: 'mockup', color: 0x1f7a4a, solid: board, explode: [0, 0, 0.5] },
      ...bossXs.map((x, i) => ({
        name: `screw-${i + 1}`, label: `M2x8 screw ${i + 1}`, kind: 'mockup' as const, color: 0xb8bec6, solid: screwAt(x), explode: [0, 0, 1.6] as [number, number, number],
        held: 'self-tapping thread in the boss',
      })),
    ],
    assembly: [
      { parts: ['tray'] },
      { parts: ['board'], path: up(30) },
      { parts: ['lid'], path: up(30) },
      { parts: ['screw-1'], path: up(30), tools: [driver(-boss.x)] },
      { parts: ['screw-2'], path: up(30), tools: [driver(boss.x)] },
    ],
    screws: [{ what: `M2x${screw.len} in the bosses`, d: screw.d, len: screw.len, clamped: P.wall, hole: boss.depth }],
    reviewed: [{ warning: 'overhang:tray', upTo: 26, why: 'top edge of the USB opening, a 13 mm bridge' }],
    access: [{ what: 'USB plug', solid: box(usb.plugW, 30, usb.plugH, 0, B.y / 2 + 0.01 + 15, usbZ - usb.plugH / 2) }],
    allow: [1, 2].map((i) => ({ parts: [`screw-${i}`, 'tray'] as [string, string], max: 8, why: 'M2 thread cuts into the 1.6 mm pilot hole' })),
    leds: [{ part: 'board', at: [0, 0, boardTop] }],
    section: { angle: 0 },
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  main(model())
}
