import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.Page {
    title: ""
    padding: 0

    property string resultMessage: "All done!"
    property bool success: true

    background: Rectangle { color: ReyOSStyle.bg }

    ColumnLayout {
        anchors.centerIn: parent
        spacing: Kirigami.Units.largeSpacing * 2
        width: Math.min(parent.width * 0.8, 560)

        Rectangle {
            Layout.alignment: Qt.AlignHCenter
            width: 88; height: 88; radius: 44
            color: success ? Qt.rgba(ReyOSStyle.accent.r, ReyOSStyle.accent.g, ReyOSStyle.accent.b, 0.18) : Qt.rgba(0.9, 0.3, 0.3, 0.18)
            border.width: 2
            border.color: success ? ReyOSStyle.accent : "#E0605A"
            Text {
                anchors.centerIn: parent
                text: success ? "✓" : "!"
                font.pixelSize: 44
                font.bold: true
                color: success ? ReyOSStyle.accent : "#E0605A"
            }
        }

        Controls.Label {
            text: success ? "You're all set!" : "Something went wrong"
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
