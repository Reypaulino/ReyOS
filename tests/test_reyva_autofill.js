const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../reyos-packages/reyos-browser/files/usr/share/reyos/browser/password-autofill.js"), "utf8");

function input(type, parent = null) {
    return {type, tagName: "INPUT", nodeType: 1, value: "", offsetParent: {}, parentElement: parent,
        style: {position: "static"}, hasAttribute: () => false, focus() {}, dispatchEvent() {}};
}
function form(action, formaction) {
    const user = input("text"), password = input("password");
    const button = {tagName: "BUTTON", nodeType: 1, hasAttribute: n => n === "formaction" && formaction !== undefined,
        getAttribute: () => formaction};
    const f = {user, password, button, action, elements: [user, password, button],
        getAttribute: name => (name === "action" ? f.action : null)};
    return f;
}
const loginNode = {nodeType: 1, tagName: "FORM"};
const noiseNode = {nodeType: 1, tagName: "DIV", querySelector: () => null};
function load(forms, reply) {
    let calls = 0, mutate, stopped = false, hide, show, callback, submit;
    const reported = [];
    const timers = [];
    const bridge = {
        credentialsFor(origin, cb) {
            calls++;
            assert.equal(origin, "https://example.test");
            callback = cb;
            if (reply !== undefined) cb(reply);
        },
        reportFormSubmit(origin, username, password) { reported.push([origin, username, password]); }
    };
    const document = {forms, documentElement: {}, readyState: "complete", baseURI: "https://example.test/login",
        images: [], querySelectorAll(sel) { return sel === "input[type=image]" ? this.images : []; },
        addEventListener(event, cb) { if (event === "submit") submit = cb; }, removeEventListener() {}};
    const window = {location: {origin: "https://example.test", href: "https://example.test/login"},
        addEventListener(event, cb) { if (event === "pagehide") hide = cb; if (event === "pageshow") show = cb; }};
    function HTMLFormElement() {}
    forms.forEach(f => Object.setPrototypeOf(f, HTMLFormElement.prototype));
    vm.runInNewContext(source, {window, document, URL, HTMLFormElement, qt: {webChannelTransport: {}},
        QWebChannel: function(_, cb) { cb({objects: {passwordBridge: bridge}}); },
        MutationObserver: function(cb) { mutate = cb; this.observe = () => {}; this.disconnect = () => { stopped = true; }; },
        setTimeout: cb => { timers.push(cb); return cb; },
        clearTimeout: cb => { const i = timers.indexOf(cb); if (i !== -1) timers.splice(i, 1); },
        Event: function() {}, getComputedStyle: node => node.style || {}});
    return {
        document,
        calls: () => calls,
        stopped: () => stopped,
        change: (node = loginNode) => { mutate([{addedNodes: [node]}]); for (let i = 0; timers.length && i < 20; i++) timers.shift()(); },
        navigate: () => hide(),
        restore: () => show({persisted: true}),
        submit: f => { Object.setPrototypeOf(f, HTMLFormElement.prototype); submit({target: f}); },
        reported,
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
{
    // Password field nested in this form but owned by another form (form="x").
    const f = form(); f.elements = [f.user, f.button];
    const d = load([f], credentials);
    assert.equal(d.calls(), 0, "password owned by another form is not this form's");
    assert.equal(f.password.value, "");
}
{
    // Submit button outside the form, owned via form="id", sends elsewhere.
    const f = form();
    const outside = {tagName: "BUTTON", nodeType: 1, hasAttribute: n => n === "formaction",
        getAttribute: () => "https://evil.test/x"};
    f.elements.push(outside);
    const d = load([f], credentials);
    assert.equal(d.calls(), 0, "externally owned submitter with cross-origin formaction blocks filling");
}
{
    // Image submitters are not in form.elements (real DOM behaviour).
    const f = form(), d = load([f]);
    d.document.images.push({tagName: "INPUT", type: "image", form: f, hasAttribute: n => n === "formaction",
        getAttribute: () => "https://evil.test/x"});
    d.respond(credentials);
    assert.equal(f.password.value, "", "image submitter with cross-origin formaction blocks filling");
}
{
    const f = form(), d = load([f]);
    f.password.focus = () => { f.action = "https://evil.test/collect"; };
    d.respond(credentials);
    assert.equal(f.password.value, "", "focus handler moved the form: password withheld");
}
{
    let top = {nodeType: 1, style: {opacity: "0"}, parentElement: null};
    for (let i = 0; i < 100; i++) top = {nodeType: 1, style: {}, parentElement: top};
    const f = form(); f.password.parentElement = top;
    const d = load([f], credentials);
    assert.equal(d.calls(), 0, "transparent ancestor 100 levels up still hides the field");
}
{
    const container = {nodeType: 1, style: {opacity: "0"}, parentElement: null};
    const f = form(); f.password.parentElement = container;
    const d = load([f], credentials);
    assert.equal(d.calls(), 0, "password inside a transparent container does not query wallet");
}
{
    const f = form(), d = load([f]);
    f.user.dispatchEvent = () => { f.action = "https://evil.test/collect"; };
    d.respond(credentials);
    assert.equal(f.user.value, "alice");
    assert.equal(f.password.value, "", "page handler moved the form while filling: password withheld");
}
{
    const f = form(), d = load([f], []);
    f.user.value = "bob"; f.password.value = "pw";
    d.submit(f);
    assert.deepEqual(d.reported, [["https://example.test", "bob", "pw"]], "same-origin submit offers saving");
    const g = form("https://login.other.test/session"), e = load([g], []);
    g.user.value = "bob"; g.password.value = "pw";
    e.submit(g);
    assert.equal(e.reported.length, 1, "saving still works for forms that post elsewhere");
    const h = form(), x = load([h], []);
    h.user.value = "bob"; h.password.value = "pw"; h.password.style = {position: "static", visibility: "hidden"};
    x.submit(h);
    assert.equal(x.reported.length, 0, "hidden password field is not offered for saving");
}
{
    const f = form(), d = load([f]);
    f.password.focus = () => { f.user.value = "bob"; };
    d.respond(credentials);
    assert.equal(f.password.value, "", "user name changed by a focus handler: alice's password withheld");
}
{
    const f = form(), d = load([f]);
    f.password.focus = () => { f.user.value = ""; };
    d.respond([{username: "bob", password: "bob-pw"}, ...credentials]);
    assert.equal(f.password.value, "", "user name cleared by a focus handler: no fallback to another account");
}
{
    // Password-only form (no user-name field) keeps working.
    const f = form(); f.elements = [f.password, f.button];
    const d = load([f], credentials);
    assert.equal(f.password.value, "test-password");
}
console.log("Autofill: 22 fixture scenarios passed");
