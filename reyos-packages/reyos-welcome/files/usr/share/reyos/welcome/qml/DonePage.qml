import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.Page {
    title: ""
    padding: 0

    property string resultMessage: "All done!"
    property string status: "ok"   // "ok", "partial" or "failed"
    readonly property bool success: status !== "failed"
    readonly property color tone: status === "ok" ? ReyOSStyle.accent : status === "partial" ? "#E0B050" : "#E0605A"

    background: Rectangle { color: ReyOSStyle.bg }

    ColumnLayout {
        anchors.centerIn: parent
        spacing: Kirigami.Units.largeSpacing * 2
        width: Math.min(parent.width * 0.8, 560)

        Rectangle {
            Layout.alignment: Qt.AlignHCenter
            width: 88; height: 88; radius: 44
            color: Qt.rgba(tone.r, tone.g, tone.b, 0.18)
            border.width: 2
            border.color: tone
            Text {
                anchors.centerIn: parent
                text: status === "ok" ? "✓" : status === "partial" ? "i" : "!"
                font.pixelSize: 44
                font.bold: true
                color: tone
            }
        }

        Controls.Label {
            text: status === "ok" ? "You're all set!" : status === "partial" ? "Almost done" : "Something went wrong"
            font.pointSize: 22
            font.bold: true
            color: ReyOSStyle.text
            Layout.alignment: Qt.AlignHCenter
        }

        Controls.Label {
            text: resultMessage + (success ? "" : " You can try again later from Control Center > Updates or Discover. Details: ~/.cache/reyos-welcome.log")
            color: ReyOSStyle.muted
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Layout.fillWidth: true
        }

        Controls.Label {
            text: "Finish sets up your desktop. This takes a moment."
            color: ReyOSStyle.muted
            font.pointSize: 9
            Layout.alignment: Qt.AlignHCenter
        }

        RowLayout {
            spacing: Kirigami.Units.largeSpacing
            Layout.alignment: Qt.AlignHCenter

            ReyButton {
                text: "Check for Updates"
                icon.name: "system-software-update"
                onClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("ApplyingPage.qml"), { openUpdatesAfter: true })
            }

            ReyButton {
                kind: "primary"
                text: "Finish"
                focus: true
                onClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("ApplyingPage.qml"), { openUpdatesAfter: false })
            }
        }
    }
}
