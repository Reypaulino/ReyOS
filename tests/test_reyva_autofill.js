const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../reyos-packages/reyos-browser/files/usr/share/reyos/browser/password-autofill.js"), "utf8");

function form() {
    const input = type => ({type, value: "", offsetParent: {}, focus() {}, dispatchEvent() {}});
    const user = input("text"), password = input("password");
    return {user, password, querySelectorAll: () => [user, password]};
}
function load(forms, reply) {
    let calls = 0, mutate, stopped = false, hide, callback;
    const timers = [];
    const bridge = {
        credentialsFor(origin, cb) {
            calls++;
            assert.equal(origin, "https://example.test");
            callback = cb;
            if (reply !== undefined) cb(reply);
        },
        reportFormSubmit() {}
    };
    const document = {forms, documentElement: {}, readyState: "complete", addEventListener() {}, removeEventListener() {}};
    const window = {location: {origin: "https://example.test"}, addEventListener(event, cb) { if (event === "pagehide") hide = cb; }};
    vm.runInNewContext(source, {window, document, qt: {webChannelTransport: {}},
        QWebChannel: function(_, cb) { cb({objects: {passwordBridge: bridge}}); },
        MutationObserver: function(cb) { mutate = cb; this.observe = () => {}; this.disconnect = () => { stopped = true; }; },
        setTimeout: cb => { timers.push(cb); return cb; },
        clearTimeout: cb => { const i = timers.indexOf(cb); if (i !== -1) timers.splice(i, 1); },
        Event: function() {}, getComputedStyle: () => ({position: "static"})});
    return {
        calls: () => calls,
        stopped: () => stopped,
        change: () => { mutate(); for (let i = 0; timers.length && i < 20; i++) timers.shift()(); },
        navigate: () => hide(),
        respond: v => callback(v)
    };
}
const credentials = [{username: "alice", password: "test-password"}];
{
    const forms = [], d = load(forms, credentials);
    d.change();
    assert.equal(d.calls(), 0, "regular pages do not contact the wallet");
    const f = form(); forms.push(f); d.change();
    assert.equal(d.calls(), 1); assert.equal(f.password.value, "test-password");
    d.change(); assert.equal(d.calls(), 1, "already filled form does not query again");
    const g = form(); forms.push(g); d.change();
    assert.equal(d.calls(), 2, "new dynamic form gets a fresh request");
}
{
    const forms = [form()], d = load(forms, []);
    forms.push(form()); d.change();
    assert.equal(d.calls(), 1, "empty or locked wallet must not be queried repeatedly");
    assert.equal(d.stopped(), true);
}
{
    const f = form(), d = load([f]);
    d.navigate();
    d.respond(credentials);
    assert.equal(f.password.value, "", "late callback after navigation must not fill");
}
{
    const forms = [form()]; forms[0].password.offsetParent = null;
    const d = load(forms, credentials);
    assert.equal(d.calls(), 0, "hidden password field does not query wallet");
}
console.log("Autofill: 4 fixture scenarios passed");
