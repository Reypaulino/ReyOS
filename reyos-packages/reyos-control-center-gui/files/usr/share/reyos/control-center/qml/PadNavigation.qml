import QtQuick
import QtQuick.Controls as Controls

// Moves the keyboard focus with a controller (backend.padAction): to the
// nearest button in the pressed direction, inside the front dialog if one is
// open. Menus and drop-down lists get the matching key instead.
Item {
    id: nav
    required property var page
    required property var grid
    required property var targetWindow
    // Shows the button hints once a controller was used here.
    property bool used: false

    Connections {
        target: backend
        function onPadAction(action) { nav.handle(action) }
    }

    function typeOf(item) { return String(item).split("_QML")[0].split("(")[0] }

    // Every control the focus can go to. Not text and number fields: they
    // need a keyboard, and would take the D-pad for themselves.
    function collect(item, out) {
        if (!item || !item.visible || !item.enabled) return out
        if (item === grid) {
            if (grid.count > 0) out.push(grid)
            return out
        }
        var type = typeOf(item)
        if (/TextField|SearchField|SpinBox|ScrollBar|TextArea/.test(type)) return out
        if (!/TabBar|ScrollView|Dialog|Page|Frame|ToolBar/.test(type)
                && item.focusPolicy !== undefined && (item.focusPolicy & Qt.TabFocus)) {
            out.push(item)
            return out
        }
        for (var i = 0; i < item.children.length; i++) collect(item.children[i], out)
        return out
    }

    function contains(item, test) {
        if (!item || !item.visible) return false
        if (test(item)) return true
        for (var i = 0; i < item.children.length; i++)
            if (contains(item.children[i], test)) return true
        return false
    }

    // What the controller works on: {menu: true}, or {root, items}.
    function scope() {
        var overlay = nav.Controls.Overlay.overlay
        for (var i = overlay ? overlay.children.length - 1 : -1; i >= 0; i--) {
            var layer = overlay.children[i]
            if (!layer.visible) continue
            if (contains(layer, function (c) { return /^(MenuItem|ItemDelegate)/.test(typeOf(c)) })
                    && !contains(layer, function (c) { return /DialogButtonBox|DialogHeader/.test(typeOf(c)) }))
                return { menu: true, items: [] }
            var found = collect(layer, [])
            if (found.length) return { menu: false, dialog: true, place: layer, items: found }
        }
        return { menu: false, dialog: false, place: page.viewMode, items: collect(page, []) }
    }

    function box(item) {
        var from = item, target = item
        if (item === grid && grid.currentItem) target = grid.currentItem
        var p = target.mapToItem(null, 0, 0)
        return { left: p.x, top: p.y, right: p.x + target.width, bottom: p.y + target.height,
                 x: p.x + target.width / 2, y: p.y + target.height / 2 }
    }
    function wholeBox(item) {
        var p = item.mapToItem(null, 0, 0)
        return { left: p.x, top: p.y, right: p.x + item.width, bottom: p.y + item.height,
                 x: p.x + item.width / 2, y: p.y + item.height / 2 }
    }

    function nearest(from, items, current, direction) {
        var best = null, bestScore = Infinity
        for (var i = 0; i < items.length; i++) {
            if (items[i] === current) continue
            var b = wholeBox(items[i]), ahead, aside
            if (direction === "up" || direction === "down") {
                ahead = direction === "down" ? b.top - from.bottom : from.top - b.bottom
                aside = Math.max(0, b.left - from.right, from.left - b.right)
            } else {
                ahead = direction === "right" ? b.left - from.right : from.left - b.right
                aside = Math.max(0, b.top - from.bottom, from.top - b.bottom)
                if (aside > 0) continue  // sideways stays in its row
            }
            if (ahead < -2) continue
            var centre = direction === "up" || direction === "down" ? Math.abs(b.x - from.x) : Math.abs(b.y - from.y)
            var score = Math.max(0, ahead) + aside * 2 + centre * 0.05
            if (score < bestScore) { bestScore = score; best = items[i] }
        }
        return best
    }

    function focusOn(item) {
        if (item === grid && grid.currentIndex < 0) grid.currentIndex = 0
        item.forceActiveFocus(Qt.TabFocusReason)
        if (item === grid) { grid.positionViewAtIndex(grid.currentIndex, GridView.Contain); return }
        // Scroll it into view.
        for (var p = item.parent; p; p = p.parent) {
            if (p === grid || p.contentY === undefined || p.contentHeight === undefined || p.contentHeight <= p.height) continue
            var y = item.mapToItem(p.contentItem, 0, 0).y, margin = 24
            var to = p.contentY
            if (y - margin < to) to = y - margin
            else if (y + item.height + margin > to + p.height) to = y + item.height + margin - p.height
            p.contentY = Math.max(0, Math.min(to, p.contentHeight - p.height))
            break
        }
        var b = wholeBox(item)
        spot = { x: b.x, y: b.y, place: scope().place }
    }

    function focusDefault(items) {
        if (!items.length) return
        if (items.indexOf(grid) >= 0) { focusOn(grid); return }
        for (var i = 0; i < items.length; i++)
            if (typeOf(items[i]).indexOf("TabButton") < 0) { focusOn(items[i]); return }
        focusOn(items[0])
    }

    // Where the focus was, to go on from there when a list is rebuilt (after
    // picking a button in a game's controller window, for example).
    property var spot: null
    function lost(s) {
        if (!spot || spot.place !== s.place) return null
        for (var i = 0; i < s.items.length; i++) {
            var b = wholeBox(s.items[i])
            if (s.items[i] !== grid && Math.abs(b.x - spot.x) < 12 && Math.abs(b.y - spot.y) < 12) return s.items[i]
        }
        return null
    }

    // A dialog's focused item can be inside a control (a list's row).
    function focused(items) {
        for (var f = targetWindow.activeFocusItem; f; f = f.parent) {
            var at = items.indexOf(f)
            if (at >= 0) return items[at]
        }
        return null
    }

    function moveInGrid(direction) {
        var i = grid.currentIndex, columns = grid.columns
        var lastRow = Math.floor((grid.count - 1) / columns), row = Math.floor(i / columns)
        if (i < 0) { grid.currentIndex = 0; return true }
        if (direction === "left") { if (i % columns > 0) grid.currentIndex = i - 1; return true }
        if (direction === "right") { if (i % columns < columns - 1 && i + 1 < grid.count) grid.currentIndex = i + 1; return true }
        if (direction === "up" && row > 0) { grid.currentIndex = i - columns; return true }
        if (direction === "down" && row < lastRow) { grid.currentIndex = Math.min(i + columns, grid.count - 1); return true }
        return false
    }

    function switchTab(step) {
        var modes = page.viewModes
        page.goTo(modes[(modes.indexOf(page.viewMode) + step + modes.length) % modes.length])
        Qt.callLater(function () { focusDefault(scope().items) })
    }

    function handle(action) {
        used = true
        var s = scope()
        // A menu in a window of its own (Wayland) isn't in the overlay.
        if (s.menu || backend.padMenuOpen()) {
            if (action === "menu" || action === "back") backend.padKey("back")
            else if (action !== "previous" && action !== "next") backend.padKey(action)
            return
        }
        if (action === "back") {
            if (s.dialog) backend.padKey("back")
            else if (page.viewMode !== "home") {
                page.goTo("home")
                Qt.callLater(function () { focusDefault(scope().items) })
            }
            return
        }
        if (action === "previous" || action === "next") {
            if (!s.dialog) switchTab(action === "next" ? 1 : -1)
            return
        }
        var current = focused(s.items)
        if (!current) {
            current = lost(s)
            // Not pressed unseen: something else may be in that spot now.
            if (current && (action === "accept" || action === "menu")) { focusOn(current); return }
        }
        if (!current) {
            // Nothing chosen yet: the first press only shows where you are.
            focusDefault(s.items)
            return
        }
        if (action === "menu") {
            if (current === grid && grid.currentItem) grid.currentItem.openMenu(false)
            return
        }
        if (action === "accept") {
            if (current === grid) grid.launchCurrent()
            else backend.padKey("press")
            return
        }
        if (current === grid && moveInGrid(action)) return
        var next = nearest(box(current), s.items, current, action)
        if (next) focusOn(next)
    }
}
