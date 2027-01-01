import { expect, test } from 'claude-code/testing'

declare const setTimeout: (done: (value: unknown) => void, ms: number) => void

const TOOLS = ['check_coverage', 'add_method', 'record_coverage', 'study_plan', 'error_log', 'create_set', 'create_doc', 'read_doc', 'course_overview', 'course_create', 'course_save_research', 'course_save_plan', 'course_save_syllabus', 'course_save_sources', 'course_section', 'course_placement', 'library_overview', 'library_search', 'library_read', 'library_pending', 'library_save_index', 'library_set_topic', 'system_check', 'open_worksheet']

test('a session registers /worksheet and every tool, and starts no server by itself', async ($, on) => {
  const commands: string[] = []
  const tools: string[] = []
  let spawned = 0
  on('command.register', (_, e) => {
    commands.push(e.name)

    return { value: { command: e.name } }
  })
  on('tool.register', (_, e) => {
    tools.push(e.name)

    return { value: { tool: `mcp__math-worksheet__${e.name}` } }
  })
  on('process.spawn', async function* () {
    spawned += 1
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })

  expect(commands).toEqual(['worksheet'])
  expect(tools).toEqual(TOOLS)
  expect(spawned).toBe(0)
})

test('a request from the page becomes a prompt, and a refused one is reported back', async ($, on) => {
  const submitted: string[] = []
  const reported: unknown[] = []
  let refuse = false
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('tool.register', (_, e) => ({ value: { tool: `mcp__math-worksheet__${e.name}` } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('env.get', () => ({ value: '/home/student' }))
  on('fs.stat', () => ({ value: { isFile: true } }) as never)
  // Every file exists, so the runtime looks out of date; its rebuild just succeeds.
  on('process.run', () => ({ value: { exitCode: 0, stdout: '', stderr: '' } }) as never)
  on('fs.write', () => ({ value: undefined }) as never)
  on('ui.status', () => ({ value: undefined }) as never)
  on('clock.after', () => new Promise(() => {}) as never)
  on('prompt.submit', (_, e) => {
    submitted.push(e.text)

    return refuse ? { drop: 'A hook refused it.' } : { text: e.text }
  })
  on('process.spawn', async function* () {
    yield { stream: 'stdout', text: '{"event":"ready","port":1,"token":"t","url":"http://127.0.0.1:1/?token=t"}\n' }
    yield { stream: 'stdout', text: '{"event":"prompt","id":"one","text":"make a set"}\n' }
    await new Promise(done => setTimeout(done, 5))
    refuse = true
    yield { stream: 'stdout', text: '{"event":"prompt","id":"two","text":"make another"}\n' }
    await new Promise(done => setTimeout(done, 5))

    return { value: { code: 0, signal: null } }
  } as never)
  on('http.fetch', (_, e) => {
    if (e.url.endsWith('/internal/request_failed')) reported.push(JSON.parse(String(e.init?.body)))

    return { value: { ok: true, status: 200, text: '{"opened":"librewolf"}' } } as never
  })

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const opened = await $.command.run({ command: 'worksheet', args: '' } as never)
  await new Promise(done => setTimeout(done, 30))

  expect(JSON.stringify(opened)).toContain('Opened the worksheet')
  expect(submitted).toEqual(['make a set', 'make another'])
  expect(reported).toEqual([{ id: 'two', reason: 'A hook refused it.' }])
})

// newEnough: the Pythons that pass the 3.10 check; any other answers it like an older one.
// texts: the contents of files read and written, by path.
function setUp(on: any, nixWorks: boolean, ran: string[][], files: Set<string>, newEnough = ['python3'],
               texts = new Map<string, string>()) {
  on('command.register', (_: unknown, e: { name: string }) => ({ value: { command: e.name } }))
  on('tool.register', (_: unknown, e: { name: string }) => ({ value: { tool: `mcp__math-worksheet__${e.name}` } }))
  on('session.start', (_: unknown, e: { cwd: string }) => ({ cwd: e.cwd }))
  on('env.get', (_: unknown, e: { name?: string }) => ({ value: '/home/student' }))
  on('ui.status', () => ({ value: undefined }))
  on('clock.after', () => new Promise(() => {}))
  on('fs.stat', (_: unknown, e: { path: string }) => {
    if (files.has(e.path)) return { value: { isFile: true } }
    return { deny: 'missing' }
  })
  on('fs.read', (_: unknown, e: { path: string }) => {
    if (texts.has(e.path)) return { value: texts.get(e.path) }
    return { deny: 'missing' }
  })
  on('fs.write', (_: unknown, e: { path: string; text: string }) => {
    texts.set(e.path, e.text)
    return { value: undefined }
  })
  on('process.run', (_: unknown, e: { argv: string[] }) => {
    ran.push([...e.argv])
    const [program] = e.argv
    if (program === 'nix' && !nixWorks) return { deny: 'not found' }
    if (e.argv.includes('-c') && !newEnough.includes(program)) return { value: { exitCode: 1, stdout: '', stderr: '' } }
    if (e.argv.includes('venv')) files.add('/home/student/.local/share/math-worksheet/python-env/bin/python')
    if (e.argv.includes('pip')) files.add('/home/student/.local/share/math-worksheet/python-env/bin/python3')
    return { value: { exitCode: 0, stdout: '', stderr: '' } }
  })
  on('process.spawn', async function* (_: unknown, e: { argv: string[] }) {
    ran.push([...e.argv])
    yield { stream: 'stdout', text: '{"event":"ready","port":1,"token":"t","url":"http://127.0.0.1:1/?token=t"}\n' }
    await new Promise(done => setTimeout(done, 5))

    return { value: { code: 0, signal: null } }
  })
  on('http.fetch', () => ({ value: { ok: true, status: 200, text: '{"opened":"your default browser"}' } }))
}

test('someone without Nix gets a virtual environment with the packages, in a neutral folder', async ($, on) => {
  const ran: string[][] = []
  setUp(on, false, ran, new Set())
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const opened = await $.command.run({ command: 'worksheet', args: '' } as never)
  await new Promise(done => setTimeout(done, 20))

  expect(JSON.stringify(opened)).toContain('Opened the worksheet')
  const env = '/home/student/.local/share/math-worksheet/python-env'
  expect(ran.some(c => c.join(' ') === `python3 -m venv ${env}`)).toBe(true)
  expect(ran.some(c => c[0] === `${env}/bin/python` && c.includes('sympy==1.14.0'))).toBe(true)
  expect(ran.some(c => c[0] === `${env}/bin/python3` && c.some(a => a.endsWith('server/server.py')))).toBe(true)
})

test('a virtual environment made before a package was added gets it once, then is left alone', async ($, on) => {
  const ran: string[][] = []
  const env = '/home/student/.local/share/math-worksheet/python-env'
  const texts = new Map<string, string>()
  setUp(on, false, ran, new Set([`${env}/pyvenv.cfg`, `${env}/bin/python3`]), ['python3'], texts)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const opened = await $.command.run({ command: 'worksheet', args: '' } as never)
  await new Promise(done => setTimeout(done, 20))

  expect(JSON.stringify(opened)).toContain('Opened the worksheet')
  expect(ran.some(c => c[0] === `${env}/bin/python` && c.includes('pip') && c.includes('certifi'))).toBe(true)
  expect(ran.some(c => c.includes('venv'))).toBe(false)
  expect(texts.get(`${env}.packages`)).toContain('certifi')
})

test('a virtual environment with every package is not reinstalled', async ($, on) => {
  const ran: string[][] = []
  const env = '/home/student/.local/share/math-worksheet/python-env'
  const texts = new Map([[`${env}.packages`, 'sympy==1.14.0 mpmath>=1.3,<2 certifi']])
  setUp(on, false, ran, new Set([`${env}/pyvenv.cfg`, `${env}/bin/python3`]), ['python3'], texts)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const opened = await $.command.run({ command: 'worksheet', args: '' } as never)
  await new Promise(done => setTimeout(done, 20))

  expect(JSON.stringify(opened)).toContain('Opened the worksheet')
  expect(ran.some(c => c.includes('pip'))).toBe(false)
})

test("a Mac whose own python3 is too old uses Homebrew's, even off the PATH", async ($, on) => {
  const ran: string[][] = []
  const brew = '/opt/homebrew/bin/python3'
  setUp(on, false, ran, new Set([brew]), [brew])
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const opened = await $.command.run({ command: 'worksheet', args: '' } as never)
  await new Promise(done => setTimeout(done, 20))

  expect(JSON.stringify(opened)).toContain('Opened the worksheet')
  expect(ran.some(c => c.join(' ') === `${brew} -m venv /home/student/.local/share/math-worksheet/python-env`)).toBe(true)
  expect(ran.some(c => c[0] === 'python3' && c.includes('venv'))).toBe(false)
})

test('with no Python 3.10 anywhere, it says how to get one', async ($, on) => {
  const ran: string[][] = []
  setUp(on, false, ran, new Set(), [])
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const opened = await $.command.run({ command: 'worksheet', args: '' } as never)

  expect(JSON.stringify(opened)).toContain('Python 3.10 or newer')
  expect(ran.some(c => c.includes('venv'))).toBe(false)
})

test('an existing install keeps its data folder and builds nothing', async ($, on) => {
  const ran: string[][] = []
  const env = '/home/student/.local/share/mae692-worksheets'
  setUp(on, true, ran, new Set([env, `${env}/python-env/bin/python3`]))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run({ command: 'worksheet', args: '' } as never)
  await new Promise(done => setTimeout(done, 20))

  expect(ran.some(c => c[0] === 'nix' || c.includes('venv'))).toBe(false)
  expect(ran.some(c => c[0] === `${env}/python-env/bin/python3`)).toBe(true)
})
