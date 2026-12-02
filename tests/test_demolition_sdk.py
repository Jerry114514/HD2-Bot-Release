"""Cross-check the two public SDK endpoints with fictional game table entries."""
from pathlib import Path
import subprocess
import unittest


class DemolitionDistanceTests(unittest.TestCase):
    def test_every_reported_maximum_is_inclusive(self):
        sdk_dir = Path(__file__).resolve().parents[1] / "plugins/astrbot_plugin_hd2_btk/sdk"
        source = """
const assert = require('node:assert/strict');
const sdk = require('./index.js');
function nextFloat(value) {
  const buffer = Buffer.alloc(8);
  buffer.writeDoubleLE(value);
  buffer.writeBigUInt64LE(buffer.readBigUInt64LE() + 1n);
  return buffer.readDoubleLE();
}
for (const giant of [false, true]) {
  const blast = { name: 'simulation-field-' + giant, df: 40, r1: 2, r2: 10, giant, explosive: true };
  sdk.blasts.push(blast);
  assert.equal(sdk.demolitionAt(blast.name, 0), 40);
  assert.equal(sdk.demolitionAt(blast.name, 10), 0);
  for (let need = 1; need <= 40; need++) {
    const tile = {name: 'simulation-tile-' + giant + '-' + need, df: need};
    sdk.structures.push(tile);
    const {ok, maxDistance} = sdk.demolition(blast.name, tile.name);
    assert.ok(ok);
    assert.equal(sdk.demolitionAt(blast.name, maxDistance), need);
    assert.ok(sdk.demolitionAt(blast.name, nextFloat(maxDistance)) < need);
  }
}
"""
        subprocess.run(["node", "-e", source], cwd=sdk_dir, check=True, capture_output=True, text=True)
