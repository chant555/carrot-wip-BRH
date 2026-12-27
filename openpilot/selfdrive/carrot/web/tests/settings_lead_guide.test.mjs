import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("../js/pages/setting.js", import.meta.url), "utf8");
const catalog = JSON.parse(readFileSync(new URL("../../../carrot_settings.json", import.meta.url), "utf8"));
const item = catalog.params.find(p => p.name === "LeadNeuralPredictFusion");
const loader = source.match(/^function loadSettingDocumentationPanel\([\s\S]*?^}/m)[0];

for (const LANG of ["ko", "en", "zh"]) {
  test(`first lead guide renders offline in ${LANG}`, () => {
    let content;
    const panel = { setContent(id, node) { assert.equal(id, "description"); content = node; } };
    runInNewContext(loader + "\nloadSettingDocumentationPanel(panel, name, 1);", {
      panel, LANG, name: item.name,
      findSettingItemByName: name => name === item.name ? { item } : null,
      document: { createElement: () => ({ children: [], appendChild(node) { this.children.push(node); } }) },
    });
    assert.deepEqual(content.children.map(p => p.textContent), item.guide[LANG]);
  });
}
