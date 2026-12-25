import { expect, test } from 'bun:test'

import { annotate } from './annotate'

const dict = new Map([['ephemeral', '短暂']])

test('tilde fences stay untouched and prose is still annotated', () => {
  expect(annotate('~~~text\nephemeral\n~~~\nephemeral in prose.', dict))
    .toBe('~~~text\nephemeral\n~~~\nephemeral（短暂） in prose.')
})

test('a URL stops at adjacent CJK text and fullwidth punctuation (#54)', () => {
  const cases: Array<[string, string]> = [
    ['见 https://example.com/a，其中ephemeral状态', '见 https://example.com/a，其中ephemeral（短暂）状态'],
    ['（详见 https://example.com/a）这里ephemeral是关键', '（详见 https://example.com/a）这里ephemeral（短暂）是关键'],
    ['见 https://example.com/a——ephemeral状态', '见 https://example.com/a——ephemeral（短暂）状态'],
    ["https://a.com的'ephemeral'", "https://a.com的'ephemeral（短暂）'"],
    ["v2.0.1的'ephemeral'状态", "v2.0.1的'ephemeral（短暂）'状态"],
    ['see https://example.com/a, ephemeral', 'see https://example.com/a, ephemeral（短暂）'],
  ]
  for (const [input, expected] of cases) expect(annotate(input, dict)).toBe(expected)
})

test('the URL itself stays untouched (#54)', () => {
  for (const url of ['https://example.com/ephemeral?ephemeral=1#ephemeral', 'https://example.com/caf\u00e9-ephemeral']) {
    expect(annotate(`见 ${url}，完`, dict)).toBe(`见 ${url}，完`)
  }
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
