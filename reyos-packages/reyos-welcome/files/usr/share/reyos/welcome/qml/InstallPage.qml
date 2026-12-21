import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page
    title: ""
    padding: 0

    property var selectedApps: []
    property bool installNvidia: false
    property bool done: false
    property string lastLine: ""
    property bool showDetails: false

    Connections {
        target: backend
        function onProgressLine(line) {
            logArea.append(line)
            if (line.trim() !== "") page.lastLine = line
        }
        function onInstallFinished(status, message) {
            done = true
            applicationWindow().pageStack.push(Qt.resolvedUrl("DonePage.qml"), { resultMessage: message, status: status })
        }
    }

    Component.onCompleted: {
        if (selectedApps.length === 0 && !installNvidia) {
            applicationWindow().pageStack.push(Qt.resolvedUrl("DonePage.qml"), { resultMessage: "Your desktop is ready.", status: "ok" })
        } else {
            backend.startInstall(selectedApps.map(a => a.id), installNvidia)
        }
    }

    background: Rectangle { color: ReyOSStyle.bg }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Kirigami.Units.gridUnit * 1.5
        spacing: Kirigami.Units.largeSpacing

        StepHeader {
            step: 5
            title: "Installing…"
            subtitle: "Keep this window open and stay connected. Your computer may download updates along with your apps."
        }

        ReyOSProgressBar {
            Layout.fillWidth: true
            Layout.topMargin: Kirigami.Units.largeSpacing
            indeterminate: !page.done
            value: page.done ? 1 : 0
        }

        Controls.Label {
            text: page.lastLine
            color: ReyOSStyle.muted
            font.pointSize: 9
            elide: Text.ElideMiddle
            Layout.fillWidth: true
        }

        Flow {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            Repeater {
                model: page.selectedApps.concat(page.installNvidia ? [{ label: "NVIDIA driver", icon: "video-display" }] : [])
                delegate: Rectangle {
                    required property var modelData
                    radius: 16
                    color: ReyOSStyle.surface
                    border.color: ReyOSStyle.border
                    implicitWidth: chipRow.implicitWidth + 24
                    implicitHeight: 32
                    RowLayout {
                        id: chipRow
                        anchors.centerIn: parent
                        spacing: 6
                        Kirigami.Icon { source: modelData.icon; fallback: modelData.fallback || "package-x-generic"; Layout.preferredWidth: 18; Layout.preferredHeight: 18 }
                        Controls.Label { text: modelData.label; color: ReyOSStyle.text }
                    }
                }
            }
        }

        ReyButton {
            kind: "link"
            text: page.showDetails ? "Hide details" : "Show details"
            onClicked: page.showDetails = !page.showDetails
        }

        Controls.ScrollView {
            visible: page.showDetails
            Layout.fillWidth: true
            Layout.fillHeight: true
            Controls.TextArea {
                id: logArea
                readOnly: true
                wrapMode: TextEdit.Wrap
                color: ReyOSStyle.text
                background: Rectangle { color: Qt.darker(ReyOSStyle.bg, 1.3); radius: 6 }
                font.family: "monospace"
                font.pointSize: 9
                function append(line) {
                    text += line + "\n"
                    cursorPosition = text.length
                }
            }
        }
        Item { Layout.fillHeight: true; visible: !page.showDetails }
    }
}
