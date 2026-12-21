import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

WizardPage {
    id: page
    step: 3
    heading: "Graphics driver"
    subheading: "ReyOS checked your graphics card. Intel and AMD graphics work out of the box; NVIDIA cards run games much better with NVIDIA's driver."

    property var selectedApps: []
    readonly property var status: applicationWindow().driverStatus
    readonly property bool loading: status === null
    readonly property bool hasNvidia: !loading && status.gpus.some(g => g.vendor === "NVIDIA")

    nextEnabled: !loading
    onNextClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("BackupPage.qml"), { selectedApps: selectedApps })

    // Detected cards
    Rectangle {
        Layout.fillWidth: true
        radius: ReyOSStyle.radius
        color: ReyOSStyle.surface
        border.color: ReyOSStyle.border
        implicitHeight: gpuCol.implicitHeight + Kirigami.Units.largeSpacing * 2
        ColumnLayout {
            id: gpuCol
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.largeSpacing

            RowLayout {
                visible: page.loading
                spacing: Kirigami.Units.largeSpacing
                Controls.BusyIndicator { running: page.loading; Layout.preferredWidth: 32; Layout.preferredHeight: 32 }
                Controls.Label { text: "Checking your graphics…"; color: ReyOSStyle.text }
            }

            Repeater {
                model: page.loading ? [] : page.status.gpus
                delegate: RowLayout {
                    required property var modelData
                    spacing: Kirigami.Units.largeSpacing
                    Layout.fillWidth: true
                    Kirigami.Icon {
                        source: "video-display"
                        Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                        Layout.preferredHeight: Kirigami.Units.iconSizes.medium
                    }
                    ColumnLayout {
                        spacing: 2
                        Layout.fillWidth: true
                        Controls.Label { text: modelData.vendor + " graphics"; font.bold: true; color: ReyOSStyle.text }
                        Controls.Label { text: modelData.model; color: ReyOSStyle.muted; font.pointSize: 9; elide: Text.ElideRight; Layout.fillWidth: true }
                    }
                }
            }
            Controls.Label {
                visible: !page.loading && page.status.gpus.length === 0
                text: "No graphics card details were found."
                color: ReyOSStyle.muted
            }
        }
    }

    // What happens
    Rectangle {
        visible: !page.loading
        Layout.fillWidth: true
        radius: ReyOSStyle.radius
        color: page.status && page.status.offer && applicationWindow().installNvidia
               ? Qt.rgba(ReyOSStyle.accent.r, ReyOSStyle.accent.g, ReyOSStyle.accent.b, 0.14) : ReyOSStyle.surface
        border.color: page.status && page.status.offer && applicationWindow().installNvidia ? ReyOSStyle.accent : ReyOSStyle.border
        implicitHeight: actionRow.implicitHeight + Kirigami.Units.largeSpacing * 2

        RowLayout {
            id: actionRow
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.largeSpacing

            Kirigami.Icon {
                source: !page.status ? "" : page.status.offer ? "video-display" : page.status.state === "active" || !page.hasNvidia || page.status.state === "auto" ? "emblem-ok-symbolic" : "dialog-information"
                fallback: "preferences-desktop-display"
                Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                Layout.preferredHeight: Kirigami.Units.iconSizes.medium
                Layout.alignment: Qt.AlignTop
            }
            ColumnLayout {
                spacing: 2
                Layout.fillWidth: true
                Controls.Label {
                    font.bold: true
                    color: ReyOSStyle.text
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                    text: !page.status ? ""
                        : page.status.offer ? "Install the NVIDIA driver"
                        : page.status.state === "auto" ? "NVIDIA driver: installing automatically"
                        : page.status.state === "active" ? "NVIDIA driver is installed and working"
                        : page.status.state === "restart" ? "NVIDIA driver installed — restart to use it"
                        : !page.hasNvidia ? "Your graphics are ready — nothing to install"
                        : "NVIDIA driver needs a closer look"
                }
                Controls.Label {
                    color: ReyOSStyle.muted
                    font.pointSize: 9
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                    text: !page.status ? ""
                        : page.status.offer ? ("Recommended for games. It's installed together with your apps and any waiting updates; restart afterwards. "
                                               + (page.status.hybrid ? "Your laptop keeps using its power-saving graphics for the desktop; games can use the NVIDIA card." : ""))
                        : !page.hasNvidia && page.status.state !== "unknown" ? "The open-source drivers for your graphics are already part of ReyOS."
                        : page.status.detail + (page.status.state === "review" || page.status.state === "unknown" || page.status.state === "unsupported" ? " You can review it later in Control Center > Drivers." : "")
                }
            }
            Controls.Switch {
                visible: page.status !== null && page.status.offer
                checked: applicationWindow().installNvidia
                onToggled: applicationWindow().installNvidia = checked
                Accessible.name: "Install the NVIDIA driver"
                Layout.alignment: Qt.AlignTop
            }
        }
    }

    Item { Layout.fillHeight: true }
}
