import QtQuick
import QtQuick.Window
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: appWindow
    title: "ReyOS Shortcuts"
    width: 760
    height: 680
    minimumWidth: 480
    minimumHeight: 420

    // Qt.Popup made the window auto-dismiss instantly on this compositor
    // (confirmed live: process exited within 3s of launch, no crash logged)
    // -- a plain window that just opens centered is the reliable version.
    color: ReyOSStyle.bg

    property var entries: []
    property string message: ""
    property bool showUnset: false
    readonly property int boundCount: entries.filter(function (e) { return e.keys.length > 0 && !e.old }).length

    // The window is always dark, whatever the system's color scheme.
    Kirigami.Theme.inherit: false
    Kirigami.Theme.textColor: ReyOSStyle.text
    Kirigami.Theme.disabledTextColor: ReyOSStyle.subtext
    Kirigami.Theme.backgroundColor: ReyOSStyle.surface
    Kirigami.Theme.highlightColor: ReyOSStyle.accent

    function reload() {
        const y = shortcutList.contentY
        const result = backend.shortcuts()
        entries = result.entries
        message = result.message
        shortcutList.contentY = Math.max(0, Math.min(y, shortcutList.contentHeight - shortcutList.height))
    }

    function done(result) {
        message = ""
        reload()
        if (!result.ok) message = result.message
    }

    Component.onCompleted: {
        x = Screen.width / 2 - width / 2
        y = Screen.height / 2 - height / 2
        reload()
        searchField.forceActiveFocus()
    }

    Shortcut {
        sequence: "Escape"
        enabled: !editDialog.visible && !removeDialog.visible
        onActivated: appWindow.close()
    }

    EditDialog {
        id: editDialog
        onSaved: result => appWindow.done(result)
    }

    Controls.Dialog {
        id: removeDialog
        property var entry: ({})
        title: "Remove this shortcut?"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(Kirigami.Units.gridUnit * 24, appWindow.width - Kirigami.Units.gridUnit * 2)
        standardButtons: Controls.Dialog.Yes | Controls.Dialog.No
        onAccepted: appWindow.done(entry.old ? backend.forgetOld(entry.keys[0].text, entry.command)
                                             : backend.removeCommand(entry.component))
        Controls.Label {
            width: parent.width
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: "“" + (removeDialog.entry.action || "") + "”" + (removeDialog.entry.old ? " (" + removeDialog.entry.keys[0].text + ")" : "") + " will be deleted."
        }
    }

    Rectangle {
        anchors.fill: parent
        color: ReyOSStyle.bg
        border.color: ReyOSStyle.accent
        border.width: 1
        radius: 10

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.smallSpacing

            RowLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.largeSpacing
                Kirigami.Heading {
                    text: "Keyboard Shortcuts"
                    level: 2
                    color: ReyOSStyle.text
                    Layout.fillWidth: true
                }
                Controls.Label {
                    text: appWindow.boundCount + " in use"
                    color: ReyOSStyle.subtext
                }
                Controls.Button {
                    text: "Add shortcut…"
                    icon.name: "list-add"
                    onClicked: editDialog.openNew()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.largeSpacing
                Controls.TextField {
                    id: searchField
                    Layout.fillWidth: true
                    placeholderText: "Search shortcuts…"
                }
                Controls.CheckBox {
                    id: unsetBox
                    Accessible.name: unsetLabel.text
                    checked: appWindow.showUnset
                    onToggled: appWindow.showUnset = checked
                }
                Controls.Label {
                    id: unsetLabel
                    text: "Show actions without keys"
                    color: ReyOSStyle.text
                    TapHandler { onTapped: appWindow.showUnset = !appWindow.showUnset }
                }
            }

            Kirigami.InlineMessage {
                Layout.fillWidth: true
                visible: appWindow.message.length > 0
                type: Kirigami.MessageType.Error
                text: appWindow.message
            }

            Controls.ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true

                ListView {
                    id: shortcutList
                    spacing: 2
                    clip: true
                    model: {
                        const needle = searchField.text.toLowerCase()
                        return appWindow.entries.filter(function (e) {
                            if (!appWindow.showUnset && e.keys.length === 0 && !e.changed && !e.custom) return false
                            return !needle || e.action.toLowerCase().includes(needle)
                                || e.group.toLowerCase().includes(needle)
                                || e.command.toLowerCase().includes(needle)
                                || e.keys.some(function (k) { return k.text.toLowerCase().includes(needle) })
                        })
                    }

                    delegate: Rectangle {
                        id: entryRow
                        required property var modelData
                        required property int index
                        width: shortcutList.width
                        height: row.implicitHeight + 10
                        color: index % 2 === 0 ? "transparent" : ReyOSStyle.surface
                        radius: 6

                        RowLayout {
                            id: row
                            anchors.fill: parent
                            anchors.margins: 6
                            anchors.rightMargin: Kirigami.Units.gridUnit
                            spacing: Kirigami.Units.smallSpacing

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                Controls.Label {
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    textFormat: Text.PlainText
                                    text: entryRow.modelData.action
                                    color: ReyOSStyle.text
                                }
                                Controls.Label {
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    textFormat: Text.PlainText
                                    text: entryRow.modelData.custom ? entryRow.modelData.command : entryRow.modelData.group
                                    color: ReyOSStyle.subtext
                                    font.pointSize: Kirigami.Theme.smallFont.pointSize
                                }
                            }

                            Flow {
                              Layout.preferredWidth: entryRow.width * 0.5
                              layoutDirection: Qt.RightToLeft
                              spacing: Kirigami.Units.smallSpacing
                              Repeater {
                                model: entryRow.modelData.keys
                                delegate: Rectangle {
                                    id: chip
                                    required property var modelData
                                    color: ReyOSStyle.accent
                                    radius: 4
                                    implicitWidth: chipRow.implicitWidth + 14
                                    implicitHeight: chipRow.implicitHeight + 6

                                    RowLayout {
                                        id: chipRow
                                        anchors.centerIn: parent
                                        spacing: 4
                                        Controls.Label {
                                            text: chip.modelData.text.replace(/\+(?=.)/g, " + ")
                                            textFormat: Text.PlainText
                                            color: "#15110E"
                                            font.bold: true
                                        }
                                        Controls.AbstractButton {
                                            id: removeKey
                                            visible: !entryRow.modelData.old
                                            implicitWidth: Kirigami.Units.iconSizes.small
                                            implicitHeight: Kirigami.Units.iconSizes.small
                                            focusPolicy: Qt.StrongFocus
                                            Accessible.name: "Remove " + chip.modelData.text + " from " + entryRow.modelData.action
                                            Controls.ToolTip.text: "Remove"
                                            Controls.ToolTip.visible: hovered
                                            contentItem: Controls.Label {
                                                text: "✕"
                                                color: "#15110E"
                                                font.bold: true
                                                horizontalAlignment: Text.AlignHCenter
                                                verticalAlignment: Text.AlignVCenter
                                            }
                                            background: Rectangle {
                                                radius: 3
                                                color: removeKey.hovered || removeKey.activeFocus ? "#40000000" : "transparent"
                                            }
                                            onClicked: {
                                                const e = entryRow.modelData
                                                appWindow.done(backend.removeKey(e.component, e.id, chip.modelData.code))
                                            }
                                        }
                                    }
                                }
                              }
                            }

                            Controls.ToolButton {
                                visible: entryRow.modelData.changed
                                icon.name: "edit-undo"
                                icon.color: ReyOSStyle.text
                                Accessible.name: "Restore default keys for " + entryRow.modelData.action
                                Controls.ToolTip.text: "Restore default"
                                Controls.ToolTip.visible: hovered
                                onClicked: appWindow.done(backend.restoreDefault(entryRow.modelData.component, entryRow.modelData.id))
                            }
                            Controls.Button {
                                visible: entryRow.modelData.old
                                text: "Move…"
                                Accessible.name: entryRow.modelData.old ? "Move " + entryRow.modelData.action + " (" + entryRow.modelData.keys[0].text + ") here" : ""
                                onClicked: editDialog.openMove(entryRow.modelData)
                            }
                            Controls.ToolButton {
                                visible: !entryRow.modelData.old
                                icon.name: "list-add"
                                icon.color: ReyOSStyle.text
                                Accessible.name: "Add keys for " + entryRow.modelData.action
                                Controls.ToolTip.text: "Add keys"
                                Controls.ToolTip.visible: hovered
                                onClicked: editDialog.openFor(entryRow.modelData)
                            }
                            Controls.ToolButton {
                                visible: entryRow.modelData.custom || entryRow.modelData.old
                                icon.name: "edit-delete"
                                icon.color: ReyOSStyle.text
                                Accessible.name: "Delete " + entryRow.modelData.action
                                    + entryRow.modelData.keys.map(function (k) { return " (" + k.text + ")" }).join("")
                                Controls.ToolTip.text: "Delete this shortcut"
                                Controls.ToolTip.visible: hovered
                                onClicked: { removeDialog.entry = entryRow.modelData; removeDialog.open() }
                            }
                        }
                    }

                    Controls.Label {
                        anchors.centerIn: parent
                        visible: shortcutList.count === 0
                        text: "No shortcuts match."
                        color: ReyOSStyle.subtext
                    }
                }
            }
        }
    }
}
