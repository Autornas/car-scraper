// npm run gen:api — refresh the API types from the Python code.
//
// 1. scripts/export_openapi.py writes src/api/openapi.json from web/api.py.
// 2. openapi-typescript turns it into src/api/schema.d.ts.
//
// openapi-typescript needs TypeScript 5's compiler API, which TypeScript 7
// (this project's compiler) no longer has, so it runs through npx with its
// own TypeScript 5 instead of being a dependency here.
import { execFileSync, execSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const root = path.resolve(frontend, '..')
const venvPython = process.platform === 'win32'
  ? path.join(root, '.venv', 'Scripts', 'python.exe')
  : path.join(root, '.venv', 'bin', 'python')
const python = existsSync(venvPython) ? venvPython : 'python'

execFileSync(python, [path.join(root, 'scripts', 'export_openapi.py')], { stdio: 'inherit' })
execSync(
  'npx -y -p openapi-typescript@7.13.0 -p typescript@5.9 ' +
    'openapi-typescript src/api/openapi.json -o src/api/schema.d.ts',
  { stdio: 'inherit', cwd: frontend },
)
