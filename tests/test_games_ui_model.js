/* Run with node tests/test_games_ui_model.js from ReyOS root.
 * Exercises the actual GameLibraryPage JS model with 10,000 synthetic entries,
 * not the QML renderer or Linux emulator backends.
 */
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const qmlPath = process.argv[2] ||
    "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center/qml/GameLibraryPage.qml";
const source = fs.readFileSync(qmlPath, "utf8");
function qmlFunction(name) {
    const match = source.match(new RegExp("^    function " + name + "\\([\\s\\S]*?^    }", "m"));
    assert.ok(match, name);
    return match[0].trim();
}
const count = 10000;
const allGames = Array.from({ length: count }, (_, i) => ({
    path: "/games/" + i, title: "Game " + i, systemId: i % 2 ? "ps2" : "pc",
    system: i % 2 ? "PlayStation 2" : "Windows games", short: i % 2 ? "PS2" : "PC",
    playable: true,
}));
const rows = [], requests = [];
const gameModel = {
    get count() { return rows.length; },
    get(i) { return rows[i]; },
    clear() { rows.length = 0; },
    append(row) { rows.push(row); }
};
const grid = { currentIndex: 0, activeFocus: false, forceLayout() {}, contentY: 0, originY: 0, contentHeight: 1000, height: 300,
    positionViewAtBeginning() { this.contentY = 0; } };
const context = {
    allGames, gamesByPath: Object.fromEntries(allGames.map(g => [g.path, g])),
    recentPaths: [], viewMode: "library", pageSize: 48, pageIndex: 0, filteredCount: 0,
    gameFilter: "", gameSearch: "", viewReady: true, filteredGames: [], featuredGame: null,
    hasRecentGames: false, boxart: true, gameModel, grid,
    get totalPages() { return Math.max(1, Math.ceil(this.filteredCount / this.pageSize)); },
    backend: { fetchCoversFor(paths) { requests.push(Array.from(paths)); } },
};
vm.createContext(context);
for (const name of ["requestCovers", "applyFilter", "fillGrid", "showPage", "turnPage"])
    vm.runInContext(qmlFunction(name), context);
vm.runInContext("applyFilter(true)", context);
assert.equal(context.filteredCount, count);
assert.equal(rows.length, 48);
assert.equal(requests.at(-1).length, 48);
vm.runInContext("turnPage(208)", context);
assert.equal(context.pageIndex, 208);
assert.equal(rows.length, 16);
assert.equal(rows.at(-1).path, "/games/9999");
context.gameSearch = "Game 9999";
vm.runInContext("applyFilter(true)", context);
assert.equal(context.pageIndex, 0);
assert.equal(rows.length, 1);
assert.equal(rows[0].path, "/games/9999");
context.gameSearch = ""; context.gameFilter = "ps2";
vm.runInContext("applyFilter(true)", context);
assert.equal(context.filteredCount, 5000);
assert.ok(rows.every(g => g.systemId === "ps2"));
context.gameFilter = "emu";
vm.runInContext("applyFilter(true)", context);
assert.equal(context.filteredCount, 5000);
context.viewMode = "home"; context.recentPaths = ["/missing","/games/7000","/games/6000"];
vm.runInContext("applyFilter(true)", context);
assert.equal(context.featuredGame.path, "/games/7000");
assert.ok(context.hasRecentGames);
assert.equal(rows.length, 6);
assert.ok(!rows.some(g => g.path === context.featuredGame.path));
assert.equal(requests.at(-1).length, 7);
context.allGames = []; context.gamesByPath = {}; context.recentPaths = [];
vm.runInContext("applyFilter(true)", context);
assert.equal(context.featuredGame, null);
assert.equal(rows.length, 0);
console.log("PASS: 10,000-game pagination, console filters, global search, bounded cover requests, recent Home and empty library.");
