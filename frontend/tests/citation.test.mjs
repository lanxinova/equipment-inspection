import test from 'node:test'
import assert from 'node:assert/strict'
import { parseCitation } from '../src/utils/citation.ts'

const citation = { document_id: 'TRAIN', version: '1', clause_id: 'A', page: 2, text: '虚构培训条款' }
test('accepts askdoc export with all five fields', () => {
  assert.deepEqual(parseCitation(JSON.stringify(citation)), citation)
})
test('rejects incomplete references and invalid pages', () => {
  for (const change of [{version: ' '}, {page: 0}, {page: 1.5}, {text: null}]) {
    assert.throws(() => parseCitation(JSON.stringify({...citation, ...change})))
  }
})
