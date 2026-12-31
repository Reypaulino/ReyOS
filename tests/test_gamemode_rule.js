// The polkit rule reyos-base ships for GameMode: who gets which helper.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const file = path.join(__dirname, "../reyos-packages/reyos-base/files/usr/share/polkit-1/rules.d/60-reyos-gamemode.rules");

const rules = [];
vm.runInNewContext(fs.readFileSync(file, "utf8"),
    {polkit: {addRule: f => rules.push(f), Result: {YES: "yes"}}});
assert.equal(rules.length, 1);

const gm = "com.feralinteractive.GameMode.";
const ask = (id, local, active) => rules[0]({id}, {local, active, isInGroup: () => false});

for (const helper of ["governor-helper", "procsys-helper"]) {
    assert.equal(ask(gm + helper, true, true), "yes");
    assert.equal(ask(gm + helper, true, false), "yes");       // switched away: must be able to restore
    assert.equal(ask(gm + helper, false, true), undefined);   // SSH
    assert.equal(ask(gm + helper, false, false), undefined);
}
// Everything else is left to the other rules.
for (const id of [gm + "gpu-helper", gm + "cpu-helper", "org.freedesktop.policykit.exec"])
    assert.equal(ask(id, true, true), undefined);
console.log("GameMode rule: OK");
