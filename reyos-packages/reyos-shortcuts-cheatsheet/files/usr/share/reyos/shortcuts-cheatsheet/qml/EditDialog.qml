import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami
import org.kde.kquickcontrols as KQuickControls

// Adds keys to an existing action (openFor), or a new shortcut that opens an
// app or runs a command (openNew).
Controls.Dialog {
    id: dialog
    signal saved()

    property var entry: null
    property string conflict: ""   // who has the keys now, for save()
    property string message: ""
    readonly property bool runsCommand: !entry && kind.currentIndex === 1
    readonly property bool complete: recorder.keySequence.toString().length > 0
        && (entry !== null || (runsCommand ? nameField.text.trim().length > 0 && commandField.text.trim().length > 0
                                           : appBox.currentIndex >= 0))

    title: entry ? "Add keys" : "Add shortcut"
    modal: true
    anchors.centerIn: Controls.Overlay.overlay
    width: Math.min(Kirigami.Units.gridUnit * 28, parent ? parent.width - Kirigami.Units.gridUnit * 2 : 480)

    function start(forEntry) {
        entry = forEntry
        message = ""
        conflict = ""
        recorder.keySequence = ""
        nameField.text = ""
        commandField.text = ""
        open()
    }
    function openFor(forEntry) { start(forEntry) }
    function openNew() {
        if (appBox.count === 0) appBox.model = backend.apps()
        start(null)
    }
    function save(replace) {
        const keys = recorder.keySequence
        const result = entry ? backend.addKey(entry.component, entry.id, keys, replace)
            : runsCommand ? backend.addCommand(nameField.text, commandField.text, keys, replace)
            : backend.addApp(appBox.currentValue, keys, replace)
        conflict = result.conflict
        message = result.message
        if (result.ok) {
            close()
            saved()
        }
    }

    contentItem: ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        Controls.Label {
            Layout.fillWidth: true
            visible: dialog.entry !== null
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: dialog.entry ? dialog.entry.action + " (" + dialog.entry.group + ")" : ""
            font.bold: true
        }

        GridLayout {
            Layout.fillWidth: true
            columns: 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.smallSpacing

            Controls.Label { visible: dialog.entry === null; text: "Do this" }
            Controls.ComboBox {
                id: kind
                visible: dialog.entry === null
                Layout.fillWidth: true
                model: ["Open an app", "Run a command"]
                Accessible.name: "What the shortcut does"
                onActivated: { dialog.message = ""; dialog.conflict = "" }
            }

            Controls.Label { visible: appBox.visible; text: "App" }
            Controls.ComboBox {
                id: appBox
                visible: dialog.entry === null && !dialog.runsCommand
                Layout.fillWidth: true
                textRole: "name"
                valueRole: "id"
                Accessible.name: "App"
            }

            Controls.Label { visible: dialog.runsCommand; text: "Name" }
            Controls.TextField {
                id: nameField
                visible: dialog.runsCommand
                Layout.fillWidth: true
                maximumLength: 80
                placeholderText: "Open my notes"
                Accessible.name: "Name"
            }

            Controls.Label { visible: dialog.runsCommand; text: "Command" }
            Controls.TextField {
                id: commandField
                visible: dialog.runsCommand
                Layout.fillWidth: true
                placeholderText: "xdg-open ~/notes.txt"
                Accessible.name: "Command"
            }

            Controls.Label { text: "Keys" }
            KQuickControls.KeySequenceItem {
                id: recorder
                showCancelButton: true
                multiKeyShortcutsAllowed: false
                patterns: KQuickControls.ShortcutPattern.ModifierAndKey | KQuickControls.ShortcutPattern.Key
                // We check and offer to replace ourselves.
                checkForConflictsAgainst: KQuickControls.ShortcutType.None
                onKeySequenceModified: { dialog.message = ""; dialog.conflict = "" }
            }
        }

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            opacity: 0.7
            text: "Click the Keys button, then press the keys, for example Meta+B."
        }

        Controls.Label {
            Layout.fillWidth: true
            visible: dialog.message.length > 0
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            color: Kirigami.Theme.negativeTextColor
            text: dialog.message
        }
    }

    footer: Controls.DialogButtonBox {
        Controls.Button {
            text: dialog.conflict ? "Use the keys here instead" : "Add"
            enabled: dialog.complete
            highlighted: true
            // If the keys changed owner since, it asks again.
            onClicked: dialog.save(dialog.conflict)
        }
        Controls.Button {
            text: "Cancel"
            onClicked: dialog.close()
        }
    }
}
