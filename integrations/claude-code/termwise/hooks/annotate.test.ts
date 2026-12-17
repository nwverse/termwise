import { expect, test } from 'bun:test'

import { annotate } from './annotate'

const dict = new Map([['ephemeral', '短暂']])

test('tilde fences stay untouched and prose is still annotated', () => {
  expect(annotate('~~~text\nephemeral\n~~~\nephemeral in prose.', dict))
    .toBe('~~~text\nephemeral\n~~~\nephemeral（短暂） in prose.')
})

test('double-backtick spans stay untouched and prose is still annotated', () => {
  expect(annotate('``ephemeral``\nephemeral in prose.', dict))
    .toBe('``ephemeral``\nephemeral（短暂） in prose.')
})

test('longer backtick runs may contain shorter runs', () => {
  expect(annotate('``ephemeral ` nested`` and ephemeral outside.', dict))
    .toBe('``ephemeral ` nested`` and ephemeral（短暂） outside.')
})

test('an unclosed backtick run is prose', () => {
  expect(annotate('An `ephemeral note.', dict)).toBe('An `ephemeral（短暂） note.')
})

test('a code span may continue across a soft line break', () => {
  expect(annotate('A `ephemeral\nnote` then ephemeral outside.', dict))
    .toBe('A `ephemeral\nnote` then ephemeral（短暂） outside.')
})

test('an unmatched backtick does not span into a following list item', () => {
  // Review on #44: a stray opener in one bullet must not pair with a
  // backtick in the next bullet; a list item starts a new block and ends
  // the paragraph, so the continuation check must stop at the block boundary.
  expect(annotate('- run `npm\n- ephemeral `bar` here', dict))
    .toBe('- run `npm\n- ephemeral（短暂） `bar` here')
})

test('an unmatched backtick does not span into a following heading', () => {
  // Review on #44: the same cross-block pairing across an ATX heading.
  expect(annotate('Use `x\n# ephemeral title `y`', dict))
    .toBe('Use `x\n# ephemeral（短暂） title `y`')
})

test('block boundaries stop span continuation for ordered lists and quotes', () => {
  const cases: Array<[string, string]> = [
    ['Run `npm\n1. ephemeral `bar`', 'Run `npm\n1. ephemeral（短暂） `bar`'],
    ['Run `npm\n> ephemeral `bar`', 'Run `npm\n> ephemeral（短暂） `bar`'],
    ['Run `npm\n  - ephemeral `bar`', 'Run `npm\n  - ephemeral（短暂） `bar`'],
  ]
  for (const [input, expected] of cases) {
    expect(annotate(input, dict)).toBe(expected)
  }
})

test('CRLF fenced blocks close and following prose is annotated', () => {
  expect(annotate('~~~text\r\nephemeral\r\n~~~\r\nephemeral outside.', dict))
    .toBe('~~~text\r\nephemeral\r\n~~~\r\nephemeral（短暂） outside.')
})

test('each fenced block is protected independently', () => {
  expect(annotate('```\nephemeral\n```\nprose ephemeral\n~~~\nephemeral\n~~~\nephemeral last', dict))
    .toBe('```\nephemeral\n```\nprose ephemeral（短暂）\n~~~\nephemeral\n~~~\nephemeral last')
})

test('list-indented fences stay intact across blank lines and deeper markers', () => {
  const fence = '```'
  for (const indent of ['    ', '        ', '\t']) {
    const code = `- Item\n${indent}${fence}python\n${indent}    ${fence}\n\n${indent}ephemeral inside\n${indent}${fence}\n`
    expect(annotate(code + 'ephemeral outside.', dict)).toBe(code + 'ephemeral（短暂） outside.')
  }
})

// #47: prose "word/word" slash juxtapositions must annotate both sides, matching termwise.textproc.
// annotate glosses only the first prose occurrence per dictionary key within one call, so each case uses fresh
// keys/calls; the slash itself must not glue the adjacent words into the noise ranges.
test('slash-juxtaposed prose words are annotated on both sides (#47)', () => {
  const d1 = new Map<string, string>([['idempotent', '幂等'], ['stateless', '无状态']])
  expect(annotate('idempotent/stateless', d1)).toBe('idempotent（幂等）/stateless（无状态）')
  const d2 = new Map<string, string>([['synchronous', '同步'], ['asynchronous', '异步']])
  expect(annotate('Use synchronous/asynchronous calls.', d2))
    .toBe('Use synchronous（同步）/asynchronous（异步） calls.')
  const d3 = new Map<string, string>([['client', '客户端'], ['server', '服务端']])
  expect(annotate('client/server and read/write.', d3))
    .toBe('client（客户端）/server（服务端） and read/write.')
  // A sentence-final period must not be read as a dotted path extension (#48 review).
  const d4 = new Map<string, string>([['idempotent', '幂等'], ['stateless', '无状态']])
  expect(annotate('The design is idempotent/stateless.', d4))
    .toBe('The design is idempotent（幂等）/stateless（无状态）.')
  const d5 = new Map<string, string>([['synchronous', '同步'], ['asynchronous', '异步']])
  expect(annotate('Prefer synchronous/asynchronous.', d5))
    .toBe('Prefer synchronous（同步）/asynchronous（异步）.')
})

// #47: code-like paths (extension, digit, multiple segments) stay one noise span; a bare two-segment pure-letter
// path is split into words by both entries (documented in the issue's suggested behavior).
test('code-like relative paths stay noise and bare letter paths split (#47)', () => {
  const d = new Map<string, string>([['src', '源码'], ['latency', '延迟'], ['server', '服务端']])
  expect(annotate('see src/latency.rs here', d)).toBe('see src/latency.rs here')
  expect(annotate('path a/b/c and v2/api', d)).toBe('path a/b/c and v2/api')
  expect(annotate('see src/server here', d)).toBe('see src（源码）/server（服务端） here')
})

// #48 review: letters-only npm scoped packages stay one code span (no gloss inside the name).
test('npm scoped packages stay noise (#48 review)', () => {
  const d = new Map<string, string>([['angular', '动画'], ['animations', '动画'], ['emotion', '风格'],
    ['styled', '样式'], ['prisma', '数据库'], ['client', '客户端']])
  expect(annotate('Add @angular/animations to imports.', d)).toBe('Add @angular/animations to imports.')
  expect(annotate('Use @emotion/styled for theming.', d)).toBe('Use @emotion/styled for theming.')
  expect(annotate('Install @prisma/client now.', d)).toBe('Install @prisma/client now.')
  // E-mail must not match the scope rule: the address stays prose, so the word after "/" is
  // still glossed. `host` directly after "@" stays untouched (as for @mentions on main; the
  // Python extractor splits it out of the token and keeps both words).
  const email = new Map<string, string>([['contact', '联系']])
  expect(annotate('mail user@host/contact now', email))
    .toBe('mail user@host/contact（联系） now')
})

// #47: a pure a-f 7+ letter hash-shaped word is ordinary prose (the Python SKIP_RE hash rule now requires a digit).
test('pure letter hash-shaped words remain annotatable (#47)', () => {
  const d = new Map<string, string>([['defaced', '被篡改'], ['effaced', '抹去']])
  expect(annotate('The page was defaced and effaced.', d))
    .toBe('The page was defaced（被篡改） and effaced（抹去）.')
})
