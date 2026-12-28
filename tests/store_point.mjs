import assert from 'node:assert/strict'
import { located } from '../prototype/src/storePoint.js'
for (const [latitude, longitude, expected] of [
  [0, 0, false], [0, 15, true], [40, 0, true], [41, -81, true],
  [null, -81, false], [20, Infinity, false], [91, -81, false], [41, -181, false]
]) {
  assert.equal(located({ latitude, longitude }), expected)
}
