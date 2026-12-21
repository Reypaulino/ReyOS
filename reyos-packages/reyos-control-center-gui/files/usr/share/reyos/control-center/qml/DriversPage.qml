import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    title: "Drivers"

    property bool busy: false
    property var gpuModel: []
    property bool needsNvidiaDriver: false
    property bool nvidiaLegacy: false
    property bool hybrid: false
    property bool restartNeeded: false
    property string driverState: "none"
    property string driverDetail: ""

    actions: [
        Kirigami.Action {
            text: "Refresh"
            icon.name: "view-refresh"
            onTriggered: refresh()
        }
    ]

    function refresh() {
        busy = true
        backend.refreshDriverStatus()
    }

    Connections {
        target: backend
        function onDriverStatusReady(info) {
            busy = false
            gpuModel = info.gpus
            needsNvidiaDriver = info.needsNvidiaDriver
            nvidiaLegacy = info.nvidiaLegacy
            hybrid = info.hybrid
            restartNeeded = info.nvidiaRestartNeeded
            driverState = info.nvidiaDriverState || "none"
            driverDetail = info.nvidiaDriverDetail || ""
        }
        function onActionFinished(ok, message) {
            busy = false
            statusLabel.text = ok ? "" : message  // success is shown by Main.qml's toast
            statusLabel.color = Kirigami.Theme.negativeTextColor
            if (ok) refresh()
        }
    }

    Component.onCompleted: refresh()

    Controls.Dialog {
        id: confirmInstall
        title: "Install NVIDIA drivers?"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        standardButtons: Controls.Dialog.Yes | Controls.Dialog.No
        onAccepted: { busy = true; backend.installNvidiaDrivers() }
        Controls.Label {
            width: 360
            wrapMode: Text.Wrap
            text: (nvidiaLegacy
                   ? "Installs NVIDIA's 580 driver, the last one that supports this card, from the ReyOS repository."
                   : "Installs NVIDIA's driver (nvidia-open-dkms and nvidia-utils).")
                  + " It replaces the open-source nouveau driver and is rebuilt automatically on every kernel update."
                  + (hybrid ? " The desktop stays on the built-in graphics; games can use the NVIDIA card (Gaming → Steam & GameMode)." : "")
                  + " A reboot is needed afterward for it to take effect."
        }
    }

    ColumnLayout {
        x: Kirigami.Units.gridUnit
        y: Kirigami.Units.gridUnit
        width: parent.width - Kirigami.Units.gridUnit * 2
        spacing: Kirigami.Units.gridUnit

        // Installed, but the card still runs nouveau until a restart.
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            visible: restartNeeded
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.largeSpacing
                RowLayout {
                    Layout.fillWidth: true
                    Kirigami.Icon { source: "system-reboot"; Layout.preferredWidth: Kirigami.Units.iconSizes.medium; Layout.preferredHeight: Kirigami.Units.iconSizes.medium }
                    Kirigami.Heading { text: "NVIDIA driver installed: restart to use it"; level: 3 }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: driverDetail
                }
                Controls.Button {
                    text: "Restart now"
                    icon.name: "system-reboot"
                    highlighted: true
                    onClicked: backend.restartNow()
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            visible: needsNvidiaDriver
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.largeSpacing
                RowLayout {
                    Layout.fillWidth: true
                    Kirigami.Icon { source: "dialog-warning"; Layout.preferredWidth: Kirigami.Units.iconSizes.medium; Layout.preferredHeight: Kirigami.Units.iconSizes.medium }
                    Kirigami.Heading { text: driverState === "partial" ? "NVIDIA driver installation incomplete" : "NVIDIA driver not installed"; level: 3 }
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: driverDetail
                }
                Controls.Button {
                    text: "Install NVIDIA drivers"
                    highlighted: true
                    enabled: !busy
                    onClicked: confirmInstall.open()
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            visible: !restartNeeded && !needsNvidiaDriver && driverState !== "none"
            contentItem: ColumnLayout {
                Kirigami.Heading { text: driverState === "active" ? "NVIDIA driver active" : "NVIDIA driver status needs review"; level: 3 }
                Controls.Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; text: driverDetail }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                Kirigami.Heading { text: "Detected graphics hardware"; level: 3 }
                Repeater {
                    model: gpuModel
                    delegate: ColumnLayout {
                        Layout.fillWidth: true
                        Layout.bottomMargin: Kirigami.Units.smallSpacing
                        Controls.Label { text: modelData.model; wrapMode: Text.Wrap; Layout.fillWidth: true; font.bold: true }
                        Controls.Label {
                            text: "Driver in use: " + (modelData.driver.length > 0 ? modelData.driver : "none")
                            opacity: 0.7
                        }
                    }
                }
                Controls.Label {
                    visible: gpuModel.length === 0 && !busy
                    text: driverState === "unknown" ? "Graphics detection unavailable. Refresh to try again." : "No PCI graphics hardware detected."
                    opacity: 0.7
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
