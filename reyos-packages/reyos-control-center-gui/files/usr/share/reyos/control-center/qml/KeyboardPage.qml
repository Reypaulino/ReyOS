import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    title: "Keyboard"

    property bool busy: false
    property var currentLayouts: []
    property var layoutNames: ({})
    property string switchShortcut: ""
    property int oldShortcuts: 0
    // Back from ReyOS Shortcuts: some may have been moved.
    readonly property bool windowActive: applicationWindow().active
    onWindowActiveChanged: if (windowActive) oldShortcuts = backend.oldShortcutCount()

    function refresh() {
        busy = true
        backend.refreshKeyboardInfo()
        oldShortcuts = backend.oldShortcutCount()
    }

    Connections {
        target: backend
        function onKeyboardInfoReady(info) {
            busy = false
            currentLayouts = info.currentLayouts
            layoutModel.clear()
            layoutNames = info.layoutNames || {}
            var rows = info.availableLayouts.map(function (c) { return { code: c, label: (layoutNames[c] || c) } })
            rows.sort(function (a, b) { return a.label.localeCompare(b.label) })
            for (var i = 0; i < rows.length; i++) layoutModel.append(rows[i])
            for (var j = 0; j < layoutModel.count; j++)
                if (currentLayouts.length > 0 && layoutModel.get(j).code === currentLayouts[0]) layoutBox.currentIndex = j
            rateSlider.value = info.repeatRate
            delaySlider.value = info.repeatDelay

            switchShortcutModel.clear()
            var selectIndex = 0
            for (var j = 0; j < info.switchShortcutOptions.length; j++) {
                switchShortcutModel.append(info.switchShortcutOptions[j])
                if (info.switchShortcutOptions[j].value === info.switchShortcut) selectIndex = j
            }
            switchShortcut = info.switchShortcut
            switchShortcutBox.currentIndex = selectIndex
        }
        function onActionFinished(ok, message) {
            busy = false
            statusLabel.text = ok ? "" : message  // success is shown by Main.qml's toast
            statusLabel.color = Kirigami.Theme.negativeTextColor
            if (ok) refresh()
        }
    }

    Component.onCompleted: refresh()

    ListModel { id: layoutModel }
    ListModel { id: switchShortcutModel }

    ColumnLayout {
        x: Kirigami.Units.gridUnit
        y: Kirigami.Units.gridUnit
        width: parent.width - Kirigami.Units.gridUnit * 2
        spacing: Kirigami.Units.gridUnit

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.largeSpacing
                Kirigami.Heading { text: "Layout"; level: 3 }
                Controls.Label {
                    text: "Now: " + currentLayouts.map(function (c) { return layoutNames[c] || c }).join(", ")
                    visible: currentLayouts.length > 0
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.largeSpacing
                    Controls.ComboBox {
                        id: layoutBox
                        Layout.fillWidth: true
                        model: layoutModel
                        textRole: "label"
                    }
                    Controls.Button {
                        text: "Use this layout"
                        enabled: !busy && layoutBox.currentIndex >= 0
                        onClicked: { busy = true; backend.setKeyboardLayouts([layoutModel.get(layoutBox.currentIndex).code]) }
                    }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    opacity: 0.7
                    font.pointSize: 9
                    text: "The new layout starts the next time you log in."
                }

                Kirigami.Separator { Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.smallSpacing }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.largeSpacing
                    Controls.Label { text: "Switch layout:" }
                    Controls.ComboBox {
                        id: switchShortcutBox
                        Layout.fillWidth: true
                        model: switchShortcutModel
                        textRole: "label"
                        enabled: !busy
                        onActivated: {
                            busy = true
                            backend.setLayoutSwitchShortcut(switchShortcutModel.get(currentIndex).value)
                        }
                    }
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            contentItem: Kirigami.FormLayout {
                RowLayout {
                    Kirigami.FormData.label: "Repeat rate:"
                    spacing: Kirigami.Units.largeSpacing
                    Controls.Slider {
                        id: rateSlider
                        from: 2; to: 60; stepSize: 1
                    }
                    Controls.Label { text: Math.round(rateSlider.value) + " / s" }
                }
                RowLayout {
                    Kirigami.FormData.label: "Repeat delay:"
                    spacing: Kirigami.Units.largeSpacing
                    Controls.Slider {
                        id: delaySlider
                        from: 100; to: 2000; stepSize: 50
                    }
                    Controls.Label { text: Math.round(delaySlider.value) + " ms" }
                }
                Controls.Button {
                    text: "Apply"
                    enabled: !busy
                    onClicked: {
                        busy = true
                        backend.setKeyRepeat(Math.round(rateSlider.value), Math.round(delaySlider.value))
                    }
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.largeSpacing
                Kirigami.Heading { text: "Keyboard shortcuts"; level: 3 }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: "See every shortcut, change or remove its keys, or add one that opens an app or runs a command. You can also open it any time with Meta+/."
                }
                Kirigami.InlineMessage {
                    Layout.fillWidth: true
                    visible: oldShortcuts > 0
                    type: Kirigami.MessageType.Information
                    text: (oldShortcuts === 1 ? "A shortcut you added here before doesn't" : oldShortcuts + " shortcuts you added here before don't")
                        + " work everywhere. Open ReyOS Shortcuts to move or delete " + (oldShortcuts === 1 ? "it." : "them.")
                }
                Controls.Button {
                    text: "Open ReyOS Shortcuts"
                    icon.name: "preferences-desktop-keyboard-shortcut"
                    onClicked: backend.openShortcuts()
                }
            }
        }

        ReyOSProgressBar {
            Layout.fillWidth: true
            indeterminate: true
            visible: busy
        }

        Controls.Label {
            id: statusLabel
            Layout.fillWidth: true
            wrapMode: Text.Wrap
        }
    }
}
