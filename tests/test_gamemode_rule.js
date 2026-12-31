// The polkit rule reyos-base ships for GameMode: who gets which helper.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const file = path.join(__dirname, "../reyos-packages/reyos-base/files/usr/share/polkit-1/rules.d/60-reyos-gamemode.rules");

const rules = [];
vm.runInNewContext(fs.readFileSync(file, "utf8"),
    {polkit: {addRule: f => rules.push(f), Result: {YES: "yes", NOT_HANDLED: null}}});
assert.equal(rules.length, 1);

const gm = "com.feralinteractive.GameMode.";
const sysctl = "/usr/lib/gamemode/procsysctl split_lock_mitigate ";
const ask = (helper, local, admin, command = "") =>
    rules[0]({id: gm + helper, lookup: k => (k === "command_line" ? command : undefined)},
        {local, active: true, isInGroup: g => admin && g === "wheel"});

// An administrator at the computer.
assert.equal(ask("governor-helper", true, true), "yes");
assert.equal(ask("procsys-helper", true, true, sysctl + "0"), "yes");
assert.equal(ask("procsys-helper", true, true, sysctl + "1"), "yes");
// Any other user: the governor, and split-lock mitigation on but not off.
assert.equal(ask("governor-helper", true, false), "yes");
assert.equal(ask("procsys-helper", true, false, sysctl + "1"), "yes");
assert.equal(ask("procsys-helper", true, false, sysctl + "0"), null);
assert.equal(ask("procsys-helper", true, false, sysctl + "10"), null);
assert.equal(ask("procsys-helper", true, false), null);
// Not at the computer, and GameMode's other helpers: left to the other rules.
for (const admin of [true, false]) {
    assert.equal(ask("governor-helper", false, admin), null);
    assert.equal(ask("procsys-helper", false, admin, sysctl + "1"), null);
    for (const helper of ["gpu-helper", "cpu-helper"])
        assert.equal(ask(helper, true, admin), null);
}
console.log("GameMode rule: OK");
