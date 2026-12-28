import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: appWindow
    title: "ReyOS Control Center"
    width: 1080
    height: 740
    minimumWidth: 900
    minimumHeight: 600

    globalDrawer: Kirigami.GlobalDrawer {
        id: drawer
        modal: false
        // Was collapsible: true -- its "Close Sidebar" footer button ate
        // vertical space that 12 nav items can't spare, and nothing else in
        // this app needs the collapsed (icon-only) drawer state.
        collapsible: false
        // Without an explicit width the drawer sized itself just narrow
        // enough that "Control Center" elided to "Control Ce..." once the
        // header icon got an explicit (larger) size -- pin it wide enough
        // for the title to fit comfortably.
        width: Kirigami.Units.gridUnit * 14

        // The default title/titleIcon header renders the icon at its
        // unconstrained natural size with no padding around it -- our
        // logo source rendered oversized and butted right up against the
        // drawer's top edge. Overriding header: with an explicit icon size
        // and anchors-based padding (not Layout.margins, which
        // HeaderFooterLayout's header slot doesn't respect) fixes both.
        header: Item {
            implicitHeight: headerRow.implicitHeight + Kirigami.Units.largeSpacing * 2
            RowLayout {
                id: headerRow
                anchors.fill: parent
                anchors.margins: Kirigami.Units.largeSpacing
                spacing: Kirigami.Units.largeSpacing
                Kirigami.Icon {
                    source: "file:///usr/share/reyos/control-center/assets/reyos-control-center-icon.png"
                    Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                    Layout.preferredHeight: Kirigami.Units.iconSizes.medium
                }
                Kirigami.Heading {
                    text: "Control Center"
                    level: 2
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
            }
        }

        // Grouped + searchable, matching real System Settings' own sidebar
        // (screenshotted live on the dev VM for reference) rather than the
        // flat 12-item list this used to be -- a category header per
        // cluster (Software, Personalization, Network, Storage, System,
        // Accounts) and a search field up top that filters both items and
        // groups live.
        property var navGroups: [
            { group: "", items: [
                { text: "Home", icon: "go-home", page: "SystemInfoPage.qml" }
            ]},
            { group: "Essentials", items: [
                { text: "Updates", icon: "system-software-update", page: "UpdatesPage.qml" },
                { text: "Security", icon: "security-high", page: "SecurityPage.qml" },
                { text: "Appearance", icon: "applications-graphics", page: "AppearancePage.qml" },
                { text: "Looks", icon: "games-config-tiles", page: "LooksPage.qml" },
                { text: "Default Apps", icon: "configure", page: "DefaultAppsPage.qml" },
                { text: "Backup", icon: "document-save", page: "BackupPage.qml" },
                { text: "Gaming", icon: "input-gaming", page: "GamingPage.qml" },
                { text: "Wi-Fi", icon: "network-wireless", page: "WifiPage.qml" },
                { text: "Network", icon: "network-wired", page: "NetworkPage.qml" },
                { text: "VPN", icon: "network-vpn", page: "VpnPage.qml" },
                { text: "Sound", icon: "audio-speakers", page: "SoundPage.qml" },
                { text: "Printers · Scanners", icon: "printer", page: "PrinterPage.qml" },
                { text: "Users", icon: "system-users", page: "UsersPage.qml" }
            ]},
            { group: "Advanced", items: [
                { text: "Flatpak", icon: "package-x-generic", page: "FlatpakPage.qml", keywords: "apps remote help rustdesk anydesk" },
                { text: "Bluetooth", icon: "network-bluetooth", page: "BluetoothPage.qml" },
                { text: "Mouse", icon: "input-mouse", page: "MousePage.qml" },
                { text: "Keyboard", icon: "input-keyboard", page: "KeyboardPage.qml", keywords: "shortcuts keybindings hotkeys keys layout" },
                { text: "Performance", icon: "speedometer", page: "PerformancePage.qml" },
                { text: "System Health", icon: "utilities-system-monitor", page: "SystemHealthPage.qml", keywords: "diagnostics memory leak package integrity driver health report" },
                { text: "Drivers", icon: "video-display", page: "DriversPage.qml" },
                { text: "Firewall", icon: "security-medium", page: "FirewallPage.qml" },
                { text: "Disk", icon: "drive-harddisk", page: "DiskPage.qml" },
                { text: "Boot & Recovery", icon: "system-reboot", page: "RecoveryPage.qml", keywords: "partition EFI UEFI Limine GRUB Ubuntu disk busy filesystem repair" },
                { text: "Date · Time", icon: "chronometer", page: "DateTimePage.qml" },
                { text: "Services", icon: "system-run", page: "ServicesPage.qml" },
                { text: "Startup Apps", icon: "system-run-symbolic", page: "StartupPage.qml" },
                { text: "Permissions", icon: "object-locked", page: "PermissionsPage.qml" }
            ]}
        ]
        // The page the window opened on (it isn't always Home), so the
        // sidebar highlights the right row from the start.
        property string currentPage: initialPage

        // Strips everything but letters/digits before comparing, so "wifi"
        // still matches "Wi-Fi" (a plain substring match doesn't) and "date
        // time" / "datetime" still matches "Date & Time" -- confirmed live
        // that stripping only whitespace/hyphens left "&" in place, silently
        // failing to match on real-world phrasing of that item's name.
        function normalize(s) {
            return s.toLowerCase().replace(/[^a-z0-9]/g, "")
        }
        function itemMatches(item) {
            return searchField.text.length === 0
                || drawer.normalize(item.text + " " + (item.keywords || "")).includes(drawer.normalize(searchField.text))
        }
        function groupHasMatch(group) {
            if (searchField.text.length === 0) return true
            for (var i = 0; i < group.items.length; i++) {
                // Must be drawer.itemMatches, not a bare call -- confirmed
                // live (journalctl) that an unqualified call to a sibling
                // function defined on the same Item throws
                // "ReferenceError: ... is not defined" from this nested
                // delegate context, silently breaking the binding (QML
                // swallows the error into the log, not visible in the UI --
                // it just leaves the group header stuck non-visible). Every
                // other call site in this file already used the qualified
                // form; this was the one that didn't.
                if (drawer.itemMatches(group.items[i])) return true
            }
            return false
        }

        // Flattened, pre-filtered list -- replaces the old nested
        // Repeater-in-Repeater-in-ColumnLayout with per-item visible:
        // toggling. That scheme relied on ColumnLayout excluding invisible
        // children from layout to shrink the list down to just the matches;
        // confirmed live (by reordering navGroups and watching the failure
        // follow a group's array *index*, not its content) that it wasn't
        // actually doing that -- non-matching rows kept reserving their
        // original layout space, so anything originally positioned past
        // group index 6 stayed pinned below the drawer's visible height no
        // matter how few results a search actually matched, with no
        // scrollbar to reach it. A ListView bound to a flat array containing
        // only the rows that should currently show sidesteps the ambiguity
        // entirely -- there's no invisible-collapse behavior to depend on,
        // since non-matching rows never become delegates in the first place.
        function flatNavModel() {
            var result = []
            for (var g = 0; g < drawer.navGroups.length; g++) {
                var grp = drawer.navGroups[g]
                if (!drawer.groupHasMatch(grp)) continue
                if (grp.group.length > 0) {
                    result.push({ isHeader: true, text: grp.group, icon: "", page: "" })
                }
                for (var i = 0; i < grp.items.length; i++) {
                    if (drawer.itemMatches(grp.items[i])) {
                        result.push({ isHeader: false, text: grp.items[i].text,
                                       icon: grp.items[i].icon, page: grp.items[i].page })
                    }
                }
            }
            return result
        }

        // GlobalDrawer.actions rows have zero spacing between them and the
        // separator row's own height collapses to ~1px, so any attempt at
        // breathing room between rows (plain separators, spacer actions
        // before/after) either looked cramped or wildly oversized -- there's
        // no clean middle ground through that API. Built the nav list by
        // hand instead via `content:`, which keeps GlobalDrawer itself (a
        // fully custom sidebar replacing GlobalDrawer entirely was tried
        // previously and broke Heading text color app-wide for reasons
        // never root-caused) but gives real control over row spacing.
        content: [
            ColumnLayout {
                Layout.fillWidth: true
                // fillHeight: true so the ListView below always has real
                // vertical space to claim and scroll within -- GlobalDrawer's
                // mainContent vertically centers a fillHeight:true child
                // that has room to spare, but the ListView now always
                // reports the full remaining drawer height as its own size
                // regardless of how many rows are currently in its model,
                // so there's never leftover space left for mainContent to
                // center into.
                Layout.fillHeight: true
                Layout.alignment: Qt.AlignTop
                Layout.topMargin: Kirigami.Units.smallSpacing
                Layout.leftMargin: Kirigami.Units.smallSpacing
                Layout.rightMargin: Kirigami.Units.smallSpacing
                spacing: Kirigami.Units.smallSpacing

                Kirigami.SearchField {
                    id: searchField
                    Layout.fillWidth: true
                    Layout.bottomMargin: Kirigami.Units.smallSpacing
                    placeholderText: "Search…"
                }

                // GlobalDrawer's content area doesn't scroll on its own --
                // with 10 groups/18 items the unfiltered list is taller than
                // the drawer itself, so this needs to be a real Flickable
                // (ListView already is one) rather than a plain ColumnLayout,
                // or anything past the visible height is simply unreachable.
                ListView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 0
                    model: drawer.flatNavModel()

                    delegate: Item {
                        width: ListView.view.width
                        height: modelData.isHeader ? Kirigami.Units.gridUnit * 1.8 : Kirigami.Units.gridUnit * 2.1

                        Controls.Label {
                            visible: modelData.isHeader
                            text: modelData.text
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.leftMargin: Kirigami.Units.smallSpacing
                            anchors.bottomMargin: Kirigami.Units.smallSpacing
                            font.bold: true
                            font.pointSize: Kirigami.Theme.smallFont.pointSize
                            opacity: 0.6
                        }

                        Controls.ItemDelegate {
                            visible: !modelData.isHeader
                            anchors.fill: parent
                            // "&"/"&&" both went through two rounds of
                            // "verified live" here (bare "&" drew a stray
                            // mnemonic underline; the "&&" escape meant to
                            // fix that then rendered as a literal double
                            // ampersand on a real install instead) --
                            // whether this control parses mnemonics isn't
                            // consistent across builds/styles. Sidestepped
                            // for good: "Date & Time"/"Printers & Scanners"
                            // now use "·" (middle dot, already ReyOS's own
                            // separator elsewhere) instead of "&" in
                            // navGroups above, so there's no ampersand here
                            // for any style to possibly mis-parse.
                            text: modelData.isHeader ? "" : modelData.text
                            icon.name: modelData.isHeader ? "" : modelData.icon
                            highlighted: !modelData.isHeader && drawer.currentPage === modelData.page
                            onClicked: {
                                if (modelData.isHeader) return
                                drawer.currentPage = modelData.page
                                pageStack.replace(Qt.resolvedUrl(modelData.page))
                            }
                        }
                    }
                }
            }
        ]
    }

    function openReyosPage(page) { drawer.currentPage = page; pageStack.replace(Qt.resolvedUrl(page)) }

    Connections { target: backend; function onPageRequested(page) { appWindow.openReyosPage(page) } }

    // App-wide action feedback. Pages still show their own inline status,
    // but that line often sits below the fold (or a page has none), so a
    // click could look like it did nothing. Every backend action now also
    // shows a "Working..." bar while it runs, a toast when it succeeds, and
    // a dialog when it fails -- whichever page it came from.
    property int runningActions: 0

    // A popup at the top of the window whenever something changes; pages
    // call applicationWindow().notify("...") for changes that don't go
    // through a backend action (switches, drop-downs).
    function notify(message, ok) { changePopup.show(message, ok) }

    ReyOSChangePopup { id: changePopup }

    function reportResult(ok, message) {
        if (!message || message.length === 0) return
        if (ok) {
            changePopup.show(message, true)
        } else {
            errorDialog.message = message
            errorDialog.open()
        }
    }

    Connections {
        target: backend
        function onActionStarted() { appWindow.runningActions++ }
        function onActionFinished(ok, message) {
            appWindow.runningActions = Math.max(0, appWindow.runningActions - 1)
            appWindow.reportResult(ok, message)
        }
        function onPkgFinished(ok, message) { appWindow.reportResult(ok, message) }
        function onGamingFinished(ok, message) { appWindow.reportResult(ok, message) }
    }

    // "Updates are ready": ReyOS's own apps and Flatpak apps (Reyva,
    // emulators) in one list, installed together with one button.
    Timer {
        interval: 3000
        running: true
        onTriggered: backend.checkUpdateOffer()
    }

    Connections {
        target: backend
        function onUpdateOfferReady(offer) {
            if (backend.pkgActionRunning()) return
            if (offer.reyos.length + offer.flatpaks.length + offer.system === 0) {
                // Nothing else to offer, but say the ReyOS check failed
                // instead of implying everything is up to date.
                if (offer.reyosError) changePopup.show("Couldn't check ReyOS app versions. Try Updates later.", false)
                return
            }
            updateOffer.reyosError = offer.reyosError === true
            updateOffer.reyosItems = offer.reyos
            updateOffer.flatpakItems = offer.flatpaks
            updateOffer.systemCount = offer.system
            updateOffer.open()
        }
        function onPkgProgress(line) { if (updateOffer.installing && line.trim().length) updateOffer.lastLine = line }
        function onPkgFinished(ok, message) { if (updateOffer.installing) { updateOffer.installing = false; updateOffer.close() } }
        // The Updates page shows its own restart dialog; elsewhere (the
        // "Updates are ready" dialog) say it in the popup instead.
        function onRestartRecommended() {
            if (drawer.currentPage === "UpdatesPage.qml") return
            var k = backend.kernelRestart()
            if (k.needed) {
                kernelRestartDialog.modulesMissing = k.modulesMissing
                kernelRestartDialog.open()
            } else {
                changePopup.show("Updates installed. Restart your computer to finish updating.", true)
            }
        }
    }

    // A new kernel only runs after a restart; say so plainly instead of a
    // popup that disappears.
    Controls.Dialog {
        id: kernelRestartDialog
        property bool modulesMissing: false
        title: "Restart needed"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(appWindow.width * 0.85, 480)
        footer: Controls.DialogButtonBox {
            Controls.Button {
                text: "Restart now"
                highlighted: true
                Controls.DialogButtonBox.buttonRole: Controls.DialogButtonBox.AcceptRole
                onClicked: { kernelRestartDialog.close(); backend.restartNow() }
            }
            Controls.Button {
                text: "Later"
                Controls.DialogButtonBox.buttonRole: Controls.DialogButtonBox.RejectRole
                onClicked: kernelRestartDialog.close()
            }
        }
        Controls.Label {
            width: kernelRestartDialog.availableWidth
            wrapMode: Text.Wrap
            text: (kernelRestartDialog.modulesMissing
                   ? "A new Linux kernel was installed. Restart now: until you do, Bluetooth and USB devices you connect (game controllers, USB drives) may not work."
                   : "A new Linux kernel was installed. Restart your computer to start using it.")
                  + " Save any open work first."
        }
    }

    Controls.Dialog {
        id: updateOffer
        property var reyosItems: []
        property var flatpakItems: []
        property int systemCount: 0
        property bool reyosError: false
        property bool installing: false
        property string lastLine: ""
        readonly property int count: reyosItems.length + flatpakItems.length + systemCount
        title: count === 1 ? "1 update available" : count + " updates available"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(appWindow.width * 0.85, 480)
        closePolicy: installing ? Controls.Popup.NoAutoClose : Controls.Popup.CloseOnEscape
        footer: Controls.DialogButtonBox {
            Controls.Button {
                text: "Update all"
                icon.name: "update-none"
                highlighted: true
                enabled: !updateOffer.installing
                onClicked: {
                    updateOffer.installing = true
                    updateOffer.lastLine = "Starting…"
                    backend.runPkgAction("apps")
                }
            }
            Controls.Button {
                text: "Later"
                enabled: !updateOffer.installing
                onClicked: updateOffer.close()
            }
        }
        ColumnLayout {
            width: parent.width
            spacing: Kirigami.Units.largeSpacing
            Controls.Label {
                visible: updateOffer.reyosItems.length > 0
                text: "ReyOS apps"
                font.bold: true
            }
            Repeater {
                model: updateOffer.reyosItems
                Controls.Label { Layout.fillWidth: true; Layout.leftMargin: Kirigami.Units.largeSpacing; text: modelData.text; wrapMode: Text.Wrap }
            }
            Controls.Label {
                visible: updateOffer.reyosError
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "ReyOS app versions couldn't be checked; \"Update all\" still checks them again."
            }
            Controls.Label {
                visible: updateOffer.flatpakItems.length > 0
                text: "Flatpak apps"
                font.bold: true
            }
            Repeater {
                model: updateOffer.flatpakItems
                Controls.Label { Layout.fillWidth: true; Layout.leftMargin: Kirigami.Units.largeSpacing; text: modelData.text; wrapMode: Text.Wrap }
            }
            Controls.Label {
                visible: updateOffer.systemCount > 0
                text: "System"
                font.bold: true
            }
            Controls.Label {
                visible: updateOffer.systemCount > 0
                Layout.leftMargin: Kirigami.Units.largeSpacing
                text: updateOffer.systemCount === 1 ? "1 package update" : updateOffer.systemCount + " package updates"
            }
            Controls.Label {
                Layout.fillWidth: true
                visible: !updateOffer.installing
                opacity: 0.7
                wrapMode: Text.Wrap
                text: "Everything is updated together, so the system stays consistent. Restart afterwards if asked."
            }
            RowLayout {
                visible: updateOffer.installing
                Layout.fillWidth: true
                Controls.BusyIndicator { running: updateOffer.installing; Layout.preferredWidth: Kirigami.Units.iconSizes.medium; Layout.preferredHeight: Kirigami.Units.iconSizes.medium }
                Controls.Label { Layout.fillWidth: true; text: updateOffer.lastLine; elide: Text.ElideRight }
            }
        }
    }

    Controls.Dialog {
        id: errorDialog
        property string message: ""
        title: "Something went wrong"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(appWindow.width * 0.8, 460)
        standardButtons: Controls.Dialog.Ok
        Controls.Label {
            width: parent.width
            text: errorDialog.message
            wrapMode: Text.Wrap
        }
    }

    footer: Controls.ToolBar {
        visible: appWindow.runningActions > 0
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.largeSpacing
            Controls.BusyIndicator {
                running: parent.parent.visible
                Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                Layout.preferredHeight: Kirigami.Units.iconSizes.medium
            }
            Controls.Label { text: "Working…"; Layout.fillWidth: true }
        }
    }

    pageStack.initialPage: Qt.resolvedUrl(initialPage)
    // Titles bar (not None like Welcome's wizard) -- this is a persistent
    // multi-page app, each page needs its own header/back-context, unlike
    // Welcome's single linear flow.
    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.Titles
    pageStack.columnView.columnResizeMode: Kirigami.ColumnView.SingleColumn
}
