import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.Page {
    title: ""
    padding: 0
    background: Rectangle { color: ReyOSStyle.bg }

    ColumnLayout {
        anchors.centerIn: parent
        spacing: Kirigami.Units.largeSpacing * 2
        width: Math.min(parent.width * 0.8, 560)

        Image {
            source: Qt.resolvedUrl("../assets/reyos-r-penguin-hq.png")
            fillMode: Image.PreserveAspectFit
            smooth: true
            mipmap: true
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: 128
            Layout.preferredHeight: 128
            Accessible.ignored: true
        }

        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing
            Layout.alignment: Qt.AlignHCenter
            Controls.Label {
                text: "Welcome to ReyOS"
                font.pointSize: 26
                font.bold: true
                color: ReyOSStyle.text
                Layout.alignment: Qt.AlignHCenter
            }
            Controls.Label {
                text: "SIMPLE · SAFE · READY TO PLAY"
                font.letterSpacing: 3
                color: ReyOSStyle.accent
                Layout.alignment: Qt.AlignHCenter
            }
        }

        Controls.Label {
            text: "Let's set up your computer: pick a look, choose your apps, and check your graphics driver and backups. It takes about two minutes."
            color: ReyOSStyle.muted
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Layout.fillWidth: true
        }

        ReyButton {
            kind: "primary"
            text: "Get Started"
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: Kirigami.Units.largeSpacing
            Layout.preferredWidth: 200
            focus: true
            onClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("LookPage.qml"))
        }

        ReyButton {
            kind: "link"
            text: "Skip setup for now"
            Layout.alignment: Qt.AlignHCenter
            onClicked: {
                backend.chooseLook("")   // nothing picked: keep the current Look
                applicationWindow().pageStack.push(Qt.resolvedUrl("ApplyingPage.qml"), { openUpdatesAfter: false })
            }
        }
    }

    Controls.Label {
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottomMargin: Kirigami.Units.largeSpacing
        text: "You can open this again anytime from the app menu: ReyOS Welcome."
        color: ReyOSStyle.muted
        font.pointSize: 9
    }
}
