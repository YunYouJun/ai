import { spawnSync } from 'node:child_process'
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, join } from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

const script = fileURLToPath(new URL('../plugins/ai-coding/skills/codex-review/scripts/codex-review.sh', import.meta.url))
let directory: string
let argumentsFile: string
let output: string

beforeEach(() => {
  directory = mkdtempSync(join(tmpdir(), 'codex-review-test-'))
  argumentsFile = join(directory, 'arguments.json')
  output = join(directory, 'review with spaces.md')
  writeFileSync(join(directory, 'codex'), String.raw`#!/usr/bin/env node
const { readFileSync, writeFileSync } = require('node:fs')
const args = process.argv.slice(2)
writeFileSync(process.env.REVIEW_TEST_ARGS, JSON.stringify(args))
const plan = args.at(-1).match(/Read the implementation plan at '([^']+)'/)
if (plan) writeFileSync(process.env.REVIEW_TEST_PLAN, readFileSync(plan[1]))
if (process.env.REVIEW_TEST_FAIL) process.exit(3)
writeFileSync(args[args.indexOf('-o') + 1], 'Review output\n')
`, { mode: 0o700 })
})

afterEach(() => {
  rmSync(directory, { recursive: true, force: true })
})

function run(args: string[], overrides: NodeJS.ProcessEnv = {}, input?: string) {
  const result = spawnSync('bash', [script, ...args], {
    cwd: directory,
    encoding: 'utf8',
    input,
    env: {
      ...process.env,
      PATH: [directory, process.env.PATH].join(delimiter),
      TMPDIR: directory,
      CODEX_REVIEW_MODEL: '',
      CODEX_REVIEW_EFFORT: '',
      CODEX_REVIEW_OUT: output,
      REVIEW_TEST_ARGS: argumentsFile,
      REVIEW_TEST_PLAN: join(directory, 'plan-copy.md'),
      REVIEW_TEST_FAIL: '',
      ...overrides,
    },
  })
  if (result.error)
    throw result.error
  return result
}

function capturedArguments(): string[] {
  return JSON.parse(readFileSync(argumentsFile, 'utf8'))
}

describe('codex-review wrapper', () => {
  it.each([
    { input: [], selector: ['--uncommitted'] },
    { input: ['--base', 'main'], selector: ['--base', 'main'] },
    { input: ['--commit=HEAD'], selector: ['--commit', 'HEAD'] },
  ])('uses the native review selector $selector with fixed execution settings', ({ input, selector }) => {
    const result = run(['code', ...input])
    expect(result.stderr).toBe('')
    expect(result.status).toBe(0)
    expect(capturedArguments()).toEqual([
      'exec',
      '-s',
      'read-only',
      '--ephemeral',
      '-c',
      'approval_policy="never"',
      '-c',
      'model_reasoning_effort="xhigh"',
      '-o',
      output,
      'review',
      ...selector,
    ])
    expect(readFileSync(output, 'utf8')).toBe('Review output\n')
  })

  it.each([
    { args: ['--base'] },
    { args: ['--commit', ''] },
    { args: ['--base', '--ephemeral'] },
    { args: ['--uncommitted', '--base', 'main'] },
    { args: ['--uncommitted', '-c', 'sandbox_mode="workspace-write"'] },
  ])('rejects invalid selectors before calling Codex ($args)', ({ args }) => {
    expect(run(['code', ...args]).status).toBe(1)
    expect(existsSync(argumentsFile)).toBe(false)
  })

  it('passes an explicit model and custom prompt as literal arguments', () => {
    const prompt = '-- focus on concurrent edits'
    expect(run(['custom', prompt], { CODEX_REVIEW_MODEL: 'review-model', CODEX_REVIEW_EFFORT: 'high' }).status).toBe(0)
    expect(capturedArguments().slice(-4)).toEqual(['-m', 'review-model', '--', prompt])
    expect(capturedArguments()).toContain('model_reasoning_effort="high"')
  })

  it.each([0, 3])('makes stdin readable during plan review and removes it afterward (exit %s)', (status) => {
    const plan = 'Review this plan.\n'
    const result = run(['plan', '-', 'Check state handling.'], { REVIEW_TEST_FAIL: status ? '1' : '' }, plan)
    expect(result.status).toBe(status)
    expect(capturedArguments()).toContain('read-only')
    expect(capturedArguments().at(-1)).toContain('Check state handling.')
    expect(readFileSync(join(directory, 'plan-copy.md'), 'utf8')).toBe(plan)
    expect(readdirSync(directory).filter(name => name.startsWith('codex-plan.'))).toEqual([])
  })

  it('reports a missing plan before calling Codex', () => {
    expect(run(['plan', 'missing.md']).stderr).toContain('cannot read plan file')
    expect(existsSync(argumentsFile)).toBe(false)
  })
})
