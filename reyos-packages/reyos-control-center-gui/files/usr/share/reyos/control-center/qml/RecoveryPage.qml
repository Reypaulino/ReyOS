import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page
    title: "Boot & Partition Recovery"

    property bool loading: true
    property var report: ({})
    property bool ubuntuBusy: false
    property var ubuntuReport: ({})
    function scanUbuntu() {
        if (ubuntuBusy) return
        ubuntuBusy = true
        ubuntuReport = ({})
        backend.scanUbuntuRecovery()
    }
    function refresh() {
        loading = true
        backend.refreshRecoveryInfo()
    }
    actions: [
        Kirigami.Action {
            text: "Scan again"
            icon.name: "view-refresh"
            enabled: !page.loading
            onTriggered: page.refresh()
        }
    ]
    Component.onCompleted: refresh()
    Connections {
        target: backend
        function onUbuntuRecoveryReady(data) {
            page.ubuntuReport = data
            page.ubuntuBusy = false
        }
        function onRecoveryInfoReady(data) {
            page.report = data
            page.loading = false
        }
    }

    Controls.Dialog {
        id: confirmUbuntu
        title: "Restore Ubuntu boot menu entry?"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(page.width - 32, 540)
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onAccepted: {
            page.ubuntuBusy = true
            backend.restoreUbuntuRecovery(page.ubuntuReport.token)
        }
        Controls.Label {
            width: parent.width
            wrapMode: Text.WordWrap
            text: "Adds one entry for the detected Ubuntu EFI loader to the existing ReyOS Limine menu. The existing menu is backed up; ReyOS stays the default if it was before. No GRUB reinstall, firmware changes or partition resizing. Continue only after backing up important files and when no update is running."
        }
    }

    Controls.Dialog {
        id: confirmRepair
        title: "Refresh installed ReyOS boot menu?"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(page.width - 32, 540)
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onAccepted: backend.refreshLimineMenu()
        Controls.Label {
            width: parent.width
            wrapMode: Text.WordWrap
            text: "Back up your files and keep a recovery USB available. This reruns ReyOS's existing Limine entry generator, which can make ReyOS the default entry. It does not reinstall EFI loaders or repair partitions. Only continue if no other update is running."
        }
    }

    Controls.Dialog {
        id: confirmInternal
        title: "Prepare internal recovery?"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(page.width - 32, 540)
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onAccepted: backend.prepareInternalRecovery()
        Controls.Label {
            width: parent.width
            wrapMode: Text.WordWrap
            text: "This creates a separate recovery kernel and RAM image on the verified EFI partition and appends a Limine entry. Back up your files and have fallback recovery available before testing. The default entry is unchanged; resize and repair writes are disabled in the normal preview."
        }
    }
    Controls.Dialog {
        id: confirmRestart
        title: "Restart for internal recovery?"
        modal: true
        anchors.centerIn: Controls.Overlay.overlay
        width: Math.min(page.width - 32, 540)
        standardButtons: Controls.Dialog.Ok | Controls.Dialog.Cancel
        onAccepted: backend.restartIntoInternalRecovery()
        Controls.Label {
            width: parent.width
            wrapMode: Text.WordWrap
            text: "Save your work. At the existing Limine boot menu, select ReyOS Recovery. No USB is needed if the internal recovery entry boots."
        }
    }

    ColumnLayout {
        width: parent.width
        spacing: Kirigami.Units.largeSpacing
        ReyOSProgressBar {
            Layout.fillWidth: true
            indeterminate: true
            visible: page.loading
        }
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                Kirigami.Heading { text: "Ubuntu boot menu recovery"; level: 2 }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "Ubuntu missing from the boot menu? Scan internal EFI partitions for an existing Ubuntu loader. The scan authenticates to read protected boot files and may temporarily mount an unmounted internal EFI partition read-only."
                }
                RowLayout {
                    Layout.fillWidth: true
                    Controls.Button {
                        text: page.ubuntuBusy ? "Checking…" : "Scan Ubuntu"
                        enabled: !page.ubuntuBusy
                        icon.name: "system-search"
                        onClicked: page.scanUbuntu()
                    }
                    Controls.Button {
                        text: "Restore Ubuntu entry"
                        highlighted: true
                        enabled: !page.ubuntuBusy && page.ubuntuReport.state === "ready"
                        onClicked: confirmUbuntu.open()
                    }
                }
                ReyOSProgressBar {
                    Layout.fillWidth: true
                    indeterminate: true
                    visible: page.ubuntuBusy
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: !!page.ubuntuReport.message
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    text: page.ubuntuReport.message || ""
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: !!page.ubuntuReport.device
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    text: "EFI: " + (page.ubuntuReport.device || "") +
                          " · Referenced GRUB filesystem: " + (page.ubuntuReport.rootDevice || "")
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: !!page.ubuntuReport.backup
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    text: "Menu backup: " + (page.ubuntuReport.backup || "")
                }
                Controls.Label {
                    Layout.fillWidth: true
                    visible: page.ubuntuReport.state === "restored"
                    wrapMode: Text.WordWrap
                    text: "Save your work and restart normally. Select Ubuntu (existing EFI loader). If Ubuntu still fails, return to ReyOS and report the exact error."
                }
            }
        }
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                Kirigami.Heading { text: "Internal recovery (preview)"; level: 3 }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: (page.report.internalRecovery || {}).message || "Checking recovery availability…"
                }
                Controls.Button {
                    text: "Prepare internal recovery"
                    enabled: !page.loading && !!(page.report.internalRecovery || {}).available
                    onClicked: confirmInternal.open()
                }
                Controls.Button {
                    text: "Restart into Recovery"
                    icon.name: "system-reboot"
                    // Also when /boot is admin-only and recovery can't be confirmed:
                    // restarting only shows the boot menu; nothing is changed.
                    enabled: !page.loading && (!!(page.report.internalRecovery || {}).ready
                                               || !!(page.report.internalRecovery || {}).unverified)
                    onClicked: confirmRestart.open()
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "The independent RAM menu can check ext4 and preview supported same-start resizes without a terminal. Experimental disk writes require separate VM testing. Scan again after preparation."
                }
            }
        }
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                Kirigami.Heading { text: "Boot and filesystem diagnostics"; level: 3 }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "This scan is read-only. It does not mount, format, resize, or delete anything."
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    text: "Boot mode: " + (page.report.mode || "Scanning…") +
                          "\nSession: " + (page.report.session || "Unknown") +
                          "\nRunning root: " + (page.report.root || "Unknown") +
                          "\nBoot mounts: " + (page.report.mounts || "Unknown") +
                          "\nfstab: " + (page.report.fstab || "Unknown")
                }
                Repeater {
                    model: page.report.notes || []
                    delegate: Controls.Label {
                        required property var modelData
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        textFormat: Text.PlainText
                        text: modelData
                        color: Kirigami.Theme.neutralTextColor
                    }
                }
            }
        }
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                Kirigami.Heading { text: "Disk and partition inventory"; level: 3 }
                Controls.Label {
                    visible: !page.loading && !(page.report.devices || []).length
                    text: "No device data available."
                }
                Repeater {
                    model: page.report.devices || []
                    delegate: ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        Kirigami.Separator { Layout.fillWidth: true }
                        Controls.Label {
                            Layout.fillWidth: true
                            font.bold: true
                            textFormat: Text.PlainText
                            text: modelData.device + " · " + modelData.size +
                                  " · " + modelData.kind + (modelData.esp ? " · EFI" : "")
                            wrapMode: Text.WordWrap
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            text: modelData.filesystem + " · Mounted: " + modelData.mounted +
                                  "\n" + modelData.state
                        }
                    }
                }
                Controls.Button {
                    text: "Open KDE Partition Manager"
                    icon.name: "drive-harddisk"
                    enabled: !!page.report.partitionManager && !page.loading
                    onClicked: backend.openRecoveryPartitionManager()
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "For Ubuntu or ReyOS root partitions, restart into the internal recovery environment when available, or use trusted live media. Identify the correct drive by capacity and partition layout; never force an unmount or choose Format to fix a busy partition."
                }
            }
        }
        Kirigami.AbstractCard {
            Layout.fillWidth: true
            contentItem: ColumnLayout {
                Kirigami.Heading { text: "Boot menu recovery"; level: 3 }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    text: page.report.repairReason || "Checking installed-system prerequisites…"
                }
                Controls.Button {
                    text: "Refresh existing ReyOS Limine menu"
                    icon.name: "system-reboot"
                    enabled: !page.loading && !!page.report.repairEligible
                    onClicked: confirmRepair.open()
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "If ReyOS cannot start, use an independently booted live USB. A missing EFI loader, kernel, or damaged filesystem requires separate recovery; do not regenerate Ubuntu GRUB or reinstall ReyOS blindly. An interrupted ReyOS update has a dedicated repository recovery script for review by a technician."
                }
                Controls.Label { text: "Firmware boot entries"; font.bold: true }
                Controls.TextArea {
                    Layout.fillWidth: true
                    readOnly: true
                    selectByMouse: true
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.WrapAnywhere
                    text: page.report.entries || "Scanning…"
                }
            }
        }
    }
}
