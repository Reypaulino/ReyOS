import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

WizardPage {
    id: page
    step: 4
    heading: "Backups"
    subheading: "How ReyOS protects your system, and what you should back up yourself."

    property var selectedApps: []
    readonly property var status: applicationWindow().backupStatus

    onNextClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("SummaryPage.qml"), { selectedApps: selectedApps })

    component InfoCard: Rectangle {
        id: info
        property string iconName: ""
        property string heading: ""
        property string body: ""
        property bool good: false
        default property alias actions: actionsRow.data
        Layout.fillWidth: true
        radius: ReyOSStyle.radius
        color: ReyOSStyle.surface
        border.color: good ? ReyOSStyle.accent : ReyOSStyle.border
        implicitHeight: row.implicitHeight + Kirigami.Units.largeSpacing * 2
        RowLayout {
            id: row
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.largeSpacing
            Kirigami.Icon {
                source: info.iconName
                Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                Layout.preferredHeight: Kirigami.Units.iconSizes.medium
                Layout.alignment: Qt.AlignTop
            }
            ColumnLayout {
                spacing: 2
                Layout.fillWidth: true
                Controls.Label { text: info.heading; font.bold: true; color: ReyOSStyle.text; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Controls.Label { text: info.body; color: ReyOSStyle.muted; font.pointSize: 9; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                RowLayout { id: actionsRow; Layout.topMargin: Kirigami.Units.smallSpacing; visible: children.length > 0 }
            }
        }
    }

    RowLayout {
        visible: page.status === null
        spacing: Kirigami.Units.largeSpacing
        Controls.BusyIndicator { running: page.status === null; Layout.preferredWidth: 32; Layout.preferredHeight: 32 }
        Controls.Label { text: "Checking backups…"; color: ReyOSStyle.text }
    }

    InfoCard {
        visible: page.status !== null
        good: page.status !== null && (page.status.on || page.status.timeshift)
        iconName: good ? "emblem-ok-symbolic" : "document-save"
        heading: !page.status ? "" : page.status.on ? "System snapshots are on"
               : page.status.timeshift ? "Timeshift is set up" : "System snapshots: set up Timeshift"
        body: !page.status ? ""
            : page.status.on ? "Before every system update ReyOS saves a snapshot of the system and keeps the last " + page.status.keep + ". If an update breaks something, restart and pick the snapshot in the boot menu."
            : page.status.timeshift ? "ReyOS takes a Timeshift snapshot before each system update. Open Timeshift to restore one or change its schedule."
            : "Automatic snapshots work on new ReyOS installs (btrfs). This computer uses " + (page.status.fstype || "another file system") + ", so set up Timeshift to keep restore points of the system."
        ReyButton {
            visible: page.status !== null && !page.status.on
            text: "Open Timeshift"
            icon.name: "timeshift"
            onClicked: backend.openTimeshift()
        }
    }

    InfoCard {
        visible: page.status !== null
        iconName: "folder-documents"
        heading: "Your own files need a copy too"
        body: "Snapshots cover the system, not your photos, music and documents, and they live on the same disk. Keep a copy of your Home folder on a USB drive or cloud storage."
    }

    Item { Layout.fillHeight: true }
}
