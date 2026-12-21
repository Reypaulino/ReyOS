const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../reyos-packages/reyos-browser/files/usr/share/reyos/browser/password-autofill.js"), "utf8");

function form(action, formaction) {
    const input = type => ({type, value: "", offsetParent: {}, style: {position: "static"}, focus() {}, dispatchEvent() {}});
    const user = input("text"), password = input("password");
    const button = {getAttribute: () => formaction};
    const f = {user, password, button, action,
        getAttribute: name => (name === "action" ? f.action : null),
        querySelectorAll: sel => (sel === "input" ? [user, password] : (f.button.formactionSet ? [f.button] : []))};
    if (formaction !== undefined) button.formactionSet = true;
    return f;
}
const loginNode = {nodeType: 1, tagName: "FORM"};
const noiseNode = {nodeType: 1, tagName: "DIV", querySelector: () => null};
function load(forms, reply) {
    let calls = 0, mutate, stopped = false, hide, show, callback;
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
    const document = {forms, documentElement: {}, readyState: "complete", baseURI: "https://example.test/login",
        addEventListener() {}, removeEventListener() {}};
    const window = {location: {origin: "https://example.test", href: "https://example.test/login"},
        addEventListener(event, cb) { if (event === "pagehide") hide = cb; if (event === "pageshow") show = cb; }};
    vm.runInNewContext(source, {window, document, URL, qt: {webChannelTransport: {}},
        QWebChannel: function(_, cb) { cb({objects: {passwordBridge: bridge}}); },
        MutationObserver: function(cb) { mutate = cb; this.observe = () => {}; this.disconnect = () => { stopped = true; }; },
        setTimeout: cb => { timers.push(cb); return cb; },
        clearTimeout: cb => { const i = timers.indexOf(cb); if (i !== -1) timers.splice(i, 1); },
        Event: function() {}, getComputedStyle: input => input.style});
    return {
        calls: () => calls,
        stopped: () => stopped,
        change: (node = loginNode) => { mutate([{addedNodes: [node]}]); for (let i = 0; timers.length && i < 20; i++) timers.shift()(); },
        navigate: () => hide(),
        restore: () => show({persisted: true}),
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
{
    const f = form("https://evil.test/collect"), d = load([f], credentials);
    assert.equal(d.calls(), 0, "form posting to another origin is not filled");
    assert.equal(f.password.value, "");
}
{
    const f = form("/session", "https://evil.test/x"), d = load([f], credentials);
    assert.equal(d.calls(), 0, "submit button formaction to another origin is not filled");
}
{
    const f = form("/session"), d = load([f], credentials);
    assert.equal(f.password.value, "test-password", "same-origin relative action is filled");
}
{
    const f = form(), d = load([f]);
    f.action = "https://evil.test/collect";
    d.respond(credentials);
    assert.equal(f.password.value, "", "destination changed while waiting for the wallet: not filled");
}
{
    const f = form(); f.password.style = {position: "static", opacity: "0"};
    const d = load([f], credentials);
    assert.equal(d.calls(), 0, "transparent password field does not query wallet");
    const g = form(); g.password.style = {position: "static", visibility: "hidden"};
    const e = load([g], credentials);
    assert.equal(e.calls(), 0, "visibility:hidden password field does not query wallet");
}
{
    const forms = [], d = load(forms, credentials);
    const f = form(); forms.push(f);
    d.change(noiseNode);
    assert.equal(d.calls(), 0, "unrelated DOM changes don't trigger a scan");
    d.change(loginNode);
    assert.equal(d.calls(), 1);
}
{
    const forms = [], d = load(forms, credentials);
    for (let i = 0; i < 60; i++) d.change();
    assert.equal(d.stopped(), true, "full-document scans are capped");
}
{
    const forms = [], d = load(forms, credentials);
    d.navigate();
    const g = form(); forms.push(g);
    d.restore();
    assert.equal(g.password.value, "test-password", "back/forward restore watches again");
}
console.log("Autofill: 11 fixture scenarios passed");
