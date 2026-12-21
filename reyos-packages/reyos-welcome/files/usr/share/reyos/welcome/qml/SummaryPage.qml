import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

WizardPage {
    id: page
    step: 5
    heading: "Ready to go"
    subheading: hasWork ? "Here's what ReyOS will do. Installing needs an internet connection and can take a few minutes."
                        : "Nothing to install. Finish applies your desktop setup."

    property var selectedApps: []
    readonly property bool nvidia: applicationWindow().installNvidia && applicationWindow().driverStatus !== null && applicationWindow().driverStatus.offer
    readonly property bool hasWork: selectedApps.length > 0 || nvidia
    readonly property var lookName: {
        const looks = backend.looks()
        const l = looks.find(x => x.id === applicationWindow().chosenLook)
        return l ? l.name : "Copper"
    }

    nextText: hasWork ? "Install" : "Finish"
    onNextClicked: {
        backend.chooseLook(applicationWindow().chosenLook)
        backend.setPanelEditing(applicationWindow().allowPanelEditing)
        applicationWindow().pageStack.push(Qt.resolvedUrl("InstallPage.qml"), { selectedApps: selectedApps, installNvidia: nvidia })
    }

    component SummaryRow: RowLayout {
        property string iconName: ""
        property string label: ""
        property string value: ""
        spacing: Kirigami.Units.largeSpacing
        Layout.fillWidth: true
        Kirigami.Icon { source: parent.iconName; Layout.preferredWidth: Kirigami.Units.iconSizes.smallMedium; Layout.preferredHeight: Kirigami.Units.iconSizes.smallMedium }
        Controls.Label { text: parent.label; color: ReyOSStyle.muted; Layout.preferredWidth: 140 }
        Controls.Label { text: parent.value; color: ReyOSStyle.text; font.bold: true; wrapMode: Text.WordWrap; Layout.fillWidth: true }
    }

    Rectangle {
        Layout.fillWidth: true
        radius: ReyOSStyle.radius
        color: ReyOSStyle.surface
        border.color: ReyOSStyle.border
        implicitHeight: rows.implicitHeight + Kirigami.Units.largeSpacing * 2
        ColumnLayout {
            id: rows
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.largeSpacing
            SummaryRow { iconName: "preferences-desktop-color"; label: "Look"; value: page.lookName }
            SummaryRow { iconName: "configure"; label: "Panels"; value: applicationWindow().allowPanelEditing ? "Editable" : "Protected (recommended)" }
            SummaryRow { iconName: "video-display"; label: "Graphics driver"; value: page.nvidia ? "Install NVIDIA driver" : "No change" }
            SummaryRow { iconName: "package-x-generic"; label: "Apps"; value: page.selectedApps.length > 0 ? page.selectedApps.length + " to install" : "None" }
        }
    }

    Controls.ScrollView {
        id: chipScroller
        visible: page.selectedApps.length > 0
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth
        Flow {
            width: chipScroller.availableWidth
            spacing: Kirigami.Units.smallSpacing
            Repeater {
                model: page.selectedApps
                delegate: Rectangle {
                    required property var modelData
                    radius: 16
                    color: ReyOSStyle.surface
                    border.color: ReyOSStyle.border
                    implicitWidth: chip.implicitWidth + 24
                    implicitHeight: 32
                    RowLayout {
                        id: chip
                        anchors.centerIn: parent
                        spacing: 6
                        Kirigami.Icon { source: modelData.icon; fallback: modelData.fallback || "package-x-generic"; Layout.preferredWidth: 18; Layout.preferredHeight: 18 }
                        Controls.Label { text: modelData.label; color: ReyOSStyle.text }
                    }
                }
            }
        }
    }
    Item { Layout.fillHeight: true; visible: page.selectedApps.length === 0 }
}
