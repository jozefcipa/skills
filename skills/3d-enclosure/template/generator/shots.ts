// Screenshots of the preview in headless Chrome into shots/, to look at the result: npm run shots
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { log } from './kit.ts'

const chrome = [process.env.CHROME, '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome', '/usr/bin/chromium']
  .find((p) => p && existsSync(p))
if (!chrome) {
  throw new Error('Chrome not found, set CHROME to its path')
}
const views = { section: '', whole: 'cut=off', mono: 'mono&cut=off', exploded: 'cut=off&explode=15', assembly: 'cut=off&step=2.5', leds: 'mono&leds&cut=off', 'leds-section': 'leds' }
mkdirSync('shots', { recursive: true })
const profile = mkdtempSync(join(tmpdir(), 'enclosure-shots-'))
for (const [name, hash] of Object.entries(views)) {
  execFileSync(chrome, [
    '--headless=new', `--user-data-dir=${profile}`, '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--allow-file-access-from-files',
    '--window-size=1300,900', '--virtual-time-budget=15000', `--screenshot=${resolve('shots', `${name}.png`)}`, `${pathToFileURL('preview.html')}#${hash}`,
  ], { stdio: 'ignore', timeout: 60_000 })
  log.info(`shots/${name}.png`)
}
