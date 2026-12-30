import { createHash } from 'node:crypto'
import { readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const here = import.meta.dirname

// Saves a code made from the source, so a test can tell when built/ is out of date.
const sourceCode = {
  name: 'source-code',
  apply: 'build',
  closeBundle() {
    const files = readdirSync(join(here, 'src'), { recursive: true, withFileTypes: true })
      .filter((entry) => entry.isFile())
      .map((entry) => join(entry.parentPath, entry.name).replaceAll('\\', '/'))
      .sort()
    const text = [join(here, 'index.html'), ...files].map((f) => readFileSync(f, 'utf8')).join('')
    const code = createHash('sha256').update(text.replaceAll('\r\n', '\n')).digest('hex')
    writeFileSync(join(here, 'built', 'source-code.txt'), code + '\n')
  },
}

export default defineConfig({
  plugins: [react(), sourceCode],
  build: { outDir: 'built', license: { fileName: 'licences.md' } },
  server: { proxy: { '/api': 'http://127.0.0.1:8010' } },
  test: { environment: 'jsdom', include: ['src/**/*.test.jsx'] },
})
