import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.Page {
    title: ""
    padding: 0

    // Whether to open Control Center's Updates page once branding finishes
    // — set by whichever DonePage button pushed this page.
    property bool openUpdatesAfter: false
    property bool handled: false

    background: Rectangle { color: ReyOSStyle.bg }

    property bool warned: false

    function finish() {
        if (handled) return
        handled = true
        if (openUpdatesAfter) backend.openControlCenterUpdates()
        Qt.quit()
    }

    Connections {
        target: backend
        // A problem (branding or the Look) is shown instead of quitting
        // silently; the desktop is usable either way.
        function onBrandingFinished(ok, message) {
            if (ok) finish()
            else warned = true
        }
    }

    Component.onCompleted: backend.startBranding()

    // Safety net — apply_panel_layout's own retry loops are bounded but can
    // legitimately take close to a minute; don't trap the user here forever
    // if something upstream genuinely hangs.
    Timer {
        interval: 120000
        running: !warned
        onTriggered: finish()
    }

    ColumnLayout {
        anchors.centerIn: parent
        spacing: Kirigami.Units.largeSpacing * 2
        width: parent.width * 0.7

        Image {
            source: Qt.resolvedUrl("../assets/reyos-r-penguin-hq.png")
            fillMode: Image.PreserveAspectFit
            smooth: true
            mipmap: true
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: 96
            Layout.preferredHeight: 96
            Accessible.ignored: true
        }

        ReyOSProgressBar {
            visible: !warned
            indeterminate: !warned
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: 240
        }

        Controls.Label {
            text: warned ? "Desktop set up, with a warning" : "Setting up your desktop…"
            font.pointSize: 20
            font.bold: true
            color: ReyOSStyle.text
            Layout.alignment: Qt.AlignHCenter
        }

        Controls.Label {
            text: warned ? "Some setup steps reported a problem (details in ~/.cache/reyos/welcome-branding.log). Your desktop works; you can pick your Look again in Control Center > Looks."
                         : "Building your panels and applying your look. The screen may flicker once."
            color: ReyOSStyle.muted
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignHCenter
        }

        ReyButton {
            visible: warned
            kind: "primary"
            text: "Close"
            Layout.alignment: Qt.AlignHCenter
            onClicked: finish()
        }
    }
}
