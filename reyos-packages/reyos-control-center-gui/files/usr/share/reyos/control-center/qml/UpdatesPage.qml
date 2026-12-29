import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page
    title: "Updates"

    // Reopening the page mid-update must keep the buttons locked.
    property bool running: backend.pkgActionRunning()
    property string logText: running ? "A package operation started earlier is still running...\n" : ""
    // Why the last update failed, shown above the log so it isn't lost in pacman's output.
    property string pkgError: ""
    property bool historyVisible: false
    property bool historyLoading: false
    property var historyData: ({available: false, limited: false, entries: []})

    function refreshHistory() {
        historyLoading = true
        backend.refreshUpdateHistory()
    }

    function appendLog(line) {
        logText += line + "\n"
    }

    Connections {
        target: backend
        function onPkgProgress(line) {
            appendLog(line)
        }
        function onPkgFinished(ok, message) {
            running = false
            channelInfo = backend.updateChannel()
            kernelInfo = backend.kernelRestart()
            appendLog(ok ? "\n✓ " + message : "\n✗ " + message)
            pkgError = ok ? "" : message
            if (historyVisible) page.refreshHistory()
        }
        function onUpdateHistoryReady(data) {
            historyData = data
            historyLoading = false
        }
        function onOrphansListed(list) {
            orphansLabel.text = list.length > 0
                ? list.length + " orphaned package(s): " + list.join(", ")
                : "No orphaned packages."
        }
        function onPackagesFound(list) {
            pkgModel.clear()
            for (var i = 0; i < list.length; i++) pkgModel.append(list[i])
        }
        function onActionFinished(ok, message) {
            running = false
            pkgStatusLabel.text = ok ? "" : message  // success is shown by Main.qml's toast
            pkgStatusLabel.color = Kirigami.Theme.negativeTextColor
            if (ok) backend.searchPackages(pkgSearchField.text)
        }
        function onPackageInfoReady(name, info) {
            pkgInfoDialog.pendingName = name
            pkgInfoText.text = info
            pkgInfoDialog.open()
        }
        function onSecurityUpdatesReady(list) {
            securityChecked = true
            secUpdatesModel.clear()
            for (var i = 0; i < list.length; i++) secUpdatesModel.append(list[i])
        }
    }

    property bool securityChecked: false
    property bool moreOptions: false
    property var channelInfo: backend.updateChannel()
    // A kernel update only takes effect after a restart (Arch replaces the
    // running kernel's files in place).
    property var kernelInfo: backend.kernelRestart()
    readonly property string kernelText: kernelInfo.modulesMissing
        ? "A new Linux kernel was installed. Restart now: until you do, Bluetooth and USB devices you connect (game controllers, USB drives) may not work."
        : "A new Linux kernel was installed. Restart your computer to start using it."

    ListModel { id: pkgModel }
    ListModel { id: secUpdatesModel }

    Controls.Dialog {
        id: restartDialog
        title: kernelInfo.needed ? "Restart needed" : "Restart to finish updating"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: 480

        footer: Controls.DialogButtonBox {
            Controls.Button {
                text: "Restart now"
                highlighted: true
                Controls.DialogButtonBox.buttonRole: Controls.DialogButtonBox.AcceptRole
                onClicked: { restartDialog.close(); backend.restartNow() }
            }
            Controls.Button {
                text: "Refresh desktop"
                Controls.DialogButtonBox.buttonRole: Controls.DialogButtonBox.ActionRole
                onClicked: { restartDialog.close(); backend.refreshDesktop() }
            }
            Controls.Button {
                text: "Later"
                Controls.DialogButtonBox.buttonRole: Controls.DialogButtonBox.RejectRole
                onClicked: restartDialog.close()
            }
        }

        Controls.Label {
            width: restartDialog.availableWidth
            text: (kernelInfo.needed ? kernelText + " Save any open work first."
                                     : "Updates were installed. Restart your computer so the desktop and your apps start using the new versions. Save any open work first.")
                  + "\n\nNo time now? Refresh desktop shows new icons and themes right away; apps update when you next open them."
            wrapMode: Text.Wrap
        }
    }

    Connections {
        target: backend
        function onRestartRecommended() { kernelInfo = backend.kernelRestart(); restartDialog.open() }
    }

    Controls.Dialog {
        id: confirmChannel
        title: target === "stable" ? "Switch to the Stable channel" : "Switch to the Rolling channel"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: 480
        standardButtons: Controls.Dialog.Yes | Controls.Dialog.No
        property string target: ""
        onAccepted: { running = true; logText = ""; backend.runPkgAction("channel-" + target) }
        Controls.Label {
            width: confirmChannel.availableWidth
            wrapMode: Text.Wrap
            text: confirmChannel.target === "stable"
                ? "Your system will update from the tested snapshot. Packages that are newer than the snapshot go back to the tested versions. This can take a while; restart afterwards."
                : "Your system will update to the newest Arch Linux packages right away. Newer apps and drivers sooner, but an update can occasionally break things until Arch finishes a rebuild."
        }
    }

    Controls.Dialog {
        id: confirmRemovePkg
        title: "Remove package"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        standardButtons: Controls.Dialog.Yes | Controls.Dialog.No
        property string pendingName: ""
        onAccepted: { running = true; backend.removePackage(pendingName) }
        Controls.Label {
            text: "Remove " + confirmRemovePkg.pendingName + "? This may also remove packages that depend on it."
            wrapMode: Text.Wrap
        }
    }

    Controls.Dialog {
        id: pkgInfoDialog
        title: "Package: " + pendingName
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(parent ? parent.width * 0.8 : 600, 700)
        height: Math.min(parent ? parent.height * 0.8 : 500, 560)
        property string pendingName: ""

        footer: Controls.DialogButtonBox {
            Controls.Button {
                text: "Remove"
                Controls.DialogButtonBox.buttonRole: Controls.DialogButtonBox.DestructiveRole
                onClicked: {
                    pkgInfoDialog.close()
                    confirmRemovePkg.pendingName = pkgInfoDialog.pendingName
                    confirmRemovePkg.open()
                }
            }
            Controls.Button {
                text: "Close"
                Controls.DialogButtonBox.buttonRole: Controls.DialogButtonBox.RejectRole
                onClicked: pkgInfoDialog.close()
            }
        }

        Controls.ScrollView {
            anchors.fill: parent
            Controls.TextArea {
                id: pkgInfoText
                readOnly: true
                wrapMode: TextEdit.Wrap
                font.family: "monospace"
                font.pointSize: 9
            }
        }
    }

    ColumnLayout {
        x: Kirigami.Units.gridUnit
        y: Kirigami.Units.gridUnit
        width: parent.width - Kirigami.Units.gridUnit * 2
        spacing: Kirigami.Units.gridUnit

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: kernelInfo.needed
            type: kernelInfo.modulesMissing ? Kirigami.MessageType.Warning : Kirigami.MessageType.Information
            text: kernelText
            actions: [
                Kirigami.Action {
                    text: "Restart now"
                    icon.name: "system-reboot"
                    enabled: !running
                    onTriggered: backend.restartNow()
                }
            ]
        }

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: pkgError !== "" && !running
            type: Kirigami.MessageType.Error
            text: pkgError
            actions: [
                Kirigami.Action {
                    text: "Show log"
                    icon.name: "view-list-text"
                    onTriggered: logDialog.open()
                }
            ]
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.largeSpacing

            // Two choices up front; the narrower ones live under "More options".
            Controls.Button {
                text: "Check for updates"
                icon.name: "view-refresh"
                enabled: !running
                onClicked: { running = true; logText = ""; backend.runPkgAction("check") }
            }
            Controls.Button {
                text: "Update everything"
                icon.name: "system-software-update"
                highlighted: true
                enabled: !running
                onClicked: { running = true; logText = ""; backend.runPkgAction("full") }
                Controls.ToolTip.visible: hovered
                Controls.ToolTip.text: "Updates ReyOS and your apps (Flatpak too), then clears out files that are no longer needed."
            }
            Item { Layout.fillWidth: true }
            Controls.Button {
                text: moreOptions ? "Fewer options" : "More options"
                flat: true
                icon.name: moreOptions ? "arrow-up" : "arrow-down"
                onClicked: moreOptions = !moreOptions
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.largeSpacing
            visible: moreOptions

            Controls.Button {
                text: "System packages"
                enabled: !running
                onClicked: { running = true; logText = ""; backend.runPkgAction("upgrade") }
                Controls.ToolTip.visible: hovered
                Controls.ToolTip.text: "Updates system and native ReyOS packages through the selected channel, without Flatpak or cleanup."
            }
            Controls.Button {
                text: "ReyOS apps only"
                icon.name: "system-software-update"
                enabled: !running
                onClicked: { running = true; logText = ""; backend.runPkgAction("reyos") }
            }
            Controls.Button {
                text: "Flatpak only"
                icon.name: "system-software-update"
                enabled: !running
                onClicked: { running = true; logText = ""; backend.runPkgAction("flatpak") }
            }
        }
        Controls.Label {
            Layout.fillWidth: true
            visible: moreOptions
            wrapMode: Text.Wrap
            opacity: 0.7
            text: "ReyOS apps only uses the guarded application updater. If system dependencies are needed, it stops and asks you to update everything. Flatpak only does not update native packages."
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            visible: channelInfo.available === true
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                Kirigami.Heading { text: "Update channel"; level: 3 }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: channelInfo.channel === "rolling"
                        ? "Rolling: the newest Arch Linux packages as soon as they are released. An update can occasionally break apps until Arch finishes a rebuild."
                        : "Stable (recommended): updates come from a snapshot of Arch Linux that ReyOS has tested, currently from " + channelInfo.snapshot + ". It moves forward about once a week."
                }
                Controls.Button {
                    text: channelInfo.channel === "rolling" ? "Switch to Stable" : "Switch to Rolling"
                    enabled: !running
                    Layout.alignment: Qt.AlignLeft
                    onClicked: {
                        confirmChannel.target = channelInfo.channel === "rolling" ? "stable" : "rolling"
                        confirmChannel.open()
                    }
                }
            }
        }

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: true  // InlineMessage starts hidden
            type: Kirigami.MessageType.Information
            text: "To free disk space: More options → Remove unused packages and old downloads. It also removes Flatpak parts no app uses any more. The downloads of the versions installed now are kept for repairs."
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.largeSpacing
            visible: moreOptions

            Controls.Button {
                text: "Show unused packages"
                enabled: !running
                onClicked: backend.listOrphans()
            }
            Controls.Button {
                text: "Remove unused packages and old downloads"
                enabled: !running
                Controls.ToolTip.visible: hovered
                Controls.ToolTip.text: "Removes packages nothing needs, old versions of downloaded updates, and Flatpak runtimes no app uses (plus what's left of Flatpak updates that didn't finish). Your apps and files stay."
                onClicked: { running = true; logText = ""; backend.runPkgAction("clean") }
            }
        }

        Controls.Label {
            id: orphansLabel
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            visible: text.length > 0
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                RowLayout {
                    Layout.fillWidth: true
                    Kirigami.Heading { text: "Update history"; level: 3; Layout.fillWidth: true }
                    Controls.Button {
                        text: page.historyVisible ? "Hide history" : "Show history"
                        icon.name: "view-history"
                        onClicked: {
                            page.historyVisible = !page.historyVisible
                            if (page.historyVisible) page.refreshHistory()
                        }
                    }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: "Recent pacman package changes, including previous and installed versions. Flatpak history is not included."
                    opacity: 0.7
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: page.historyVisible
                    Controls.Button {
                        text: "Refresh history"
                        icon.name: "view-refresh"
                        enabled: !page.historyLoading
                        onClicked: page.refreshHistory()
                    }
                    Controls.BusyIndicator { running: page.historyLoading; visible: running }
                    Controls.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        visible: !page.historyLoading
                        text: !page.historyData.available ? "Package history unavailable."
                            : page.historyData.entries.length === 0 ? "No package changes in the available log."
                            : page.historyData.entries.length + " recent package changes" + (page.historyData.limited ? " (limited to recent log records)" : "")
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: page.historyVisible && !page.historyLoading && page.historyData.available
                    Repeater {
                        model: page.historyVisible && page.historyData.available ? page.historyData.entries : []
                        delegate: ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Kirigami.Units.smallSpacing
                            Controls.Label {
                                Layout.fillWidth: true
                                text: modelData.package + " · " + modelData.action
                                textFormat: Text.PlainText
                                wrapMode: Text.WrapAnywhere
                                font.bold: true
                            }
                            Controls.Label {
                                Layout.fillWidth: true
                                text: (modelData.previous && modelData.version && modelData.previous !== modelData.version
                                      ? modelData.previous + " → " + modelData.version
                                      : modelData.version || modelData.previous) + " · " + modelData.time
                                textFormat: Text.PlainText
                                opacity: 0.7
                                wrapMode: Text.WrapAnywhere
                            }
                            Kirigami.Separator { Layout.fillWidth: true }
                        }
                    }
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                Kirigami.Heading { text: "Security updates"; level: 3 }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    opacity: 0.7
                    text: "Cross-checks pending updates against the Arch Security Team's known-vulnerability data (via arch-audit)."
                }
                Controls.Button {
                    text: "Check for security updates"
                    enabled: !running
                    Layout.alignment: Qt.AlignLeft
                    onClicked: backend.refreshSecurityUpdates()
                }
                Repeater {
                    model: secUpdatesModel
                    delegate: RowLayout {
                        Layout.fillWidth: true
                        Controls.Label {
                            text: severity
                            font.bold: true
                            color: (severity === "High" || severity === "Critical") ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.neutralTextColor
                            Layout.preferredWidth: 90
                        }
                        Controls.Label { text: name; Layout.preferredWidth: 200; elide: Text.ElideRight }
                        Controls.Label { text: "→ " + fixedVersion; opacity: 0.7; Layout.preferredWidth: 160; elide: Text.ElideRight }
                        Controls.Label { text: cves; opacity: 0.6; Layout.fillWidth: true; elide: Text.ElideRight; font.pointSize: 9 }
                    }
                }
                Controls.Label {
                    visible: securityChecked && secUpdatesModel.count === 0
                    text: "No known security issues in pending updates."
                    color: Kirigami.Theme.positiveTextColor
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            visible: moreOptions
            padding: Kirigami.Units.gridUnit
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                Kirigami.Heading { text: "Installed packages"; level: 3 }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.largeSpacing
                    Controls.TextField {
                        id: pkgSearchField
                        Layout.fillWidth: true
                        placeholderText: "Search installed packages, e.g. reyos-browser"
                        enabled: !running
                        onAccepted: backend.searchPackages(text)
                    }
                    Controls.Button {
                        text: "Search"
                        enabled: !running && pkgSearchField.text.length > 0
                        onClicked: backend.searchPackages(pkgSearchField.text)
                    }
                }
                Repeater {
                    model: pkgModel
                    delegate: RowLayout {
                        Layout.fillWidth: true
                        Controls.Label { text: name; Layout.preferredWidth: 220; elide: Text.ElideRight }
                        Controls.Label { text: version; opacity: 0.7; Layout.fillWidth: true; elide: Text.ElideRight }
                        Controls.Button {
                            text: "Info"
                            enabled: !running
                            onClicked: backend.getPackageInfo(name)
                        }
                        Controls.Button {
                            text: "Remove"
                            enabled: !running
                            onClicked: { confirmRemovePkg.pendingName = name; confirmRemovePkg.open() }
                        }
                    }
                }
                Controls.Label {
                    visible: pkgModel.count === 0 && pkgSearchField.text.length > 0
                    text: "No matches."
                    opacity: 0.7
                }
                Controls.Label {
                    id: pkgStatusLabel
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                }
            }
        }

        ReyOSProgressBar {
            Layout.fillWidth: true
            indeterminate: running
            visible: running
        }

        RowLayout {
            Layout.fillWidth: true
            Kirigami.Heading { text: "Log"; level: 4; Layout.fillWidth: true }
            Controls.Button {
                text: "Expand"
                icon.name: "view-fullscreen"
                onClicked: logDialog.open()
            }
        }

        // Fill the rest of the window instead of a fixed 320 px that ran past
        // its bottom edge; at least ~8 lines when the cards above are tall.
        Controls.ScrollView {
            id: logScroll
            Layout.fillWidth: true
            // Column offset (y: gridUnit) + a gridUnit margin below + the page's padding.
            Layout.preferredHeight: Math.max(Kirigami.Units.gridUnit * 8,
                page.flickable.height - logScroll.y - Kirigami.Units.gridUnit * 2
                - page.topPadding - page.bottomPadding)
            Controls.TextArea {
                id: logArea
                text: logText
                readOnly: true
                wrapMode: TextEdit.Wrap
                font.family: "monospace"
                font.pointSize: 9
                onTextChanged: cursorPosition = text.length
            }
        }
    }

    Controls.Dialog {
        id: logDialog
        title: "Update log"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(parent ? parent.width * 0.9 : 800, 900)
        height: Math.min(parent ? parent.height * 0.9 : 700, 750)
        standardButtons: Controls.Dialog.Close

        Controls.ScrollView {
            anchors.fill: parent
            Controls.TextArea {
                id: expandedLogArea
                text: logText
                readOnly: true
                wrapMode: TextEdit.Wrap
                font.family: "monospace"
                font.pointSize: 9
                onTextChanged: cursorPosition = text.length
            }
        }
    }
}
