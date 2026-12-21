import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page
    title: "System Health"
    property bool busy: false
    property var report: null
    readonly property var memory: report ? report.memory : null

    function runChecks() {
        if (busy) return
        busy = true
        backend.runSystemHealth()
    }
    function gib(kib) {
        return (Number(kib) / 1048576).toFixed(1) + " GiB"
    }
    function mib(kib) {
        return kib === null || kib === undefined ? "Unavailable" : (Number(kib) / 1024).toFixed(1) + " MiB"
    }
    function checkTitle(id) {
        var names = {root: "Root filesystem", boot: "Boot environment", space: "Free disk space",
                     kernel: "Running kernel", packages: "Package database", graphics: "Graphics drivers"}
        return names[id] || id
    }

    Connections {
        target: backend
        function onSystemHealthReady(result) {
            page.report = result
            page.busy = false
        }
    }

    ColumnLayout {
        width: parent.width
        spacing: Kirigami.Units.largeSpacing

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: "Run read-only diagnostics for memory, disks, boot, packages and graphics. No repair, installation or administrator password is required."
        }
        RowLayout {
            Layout.fillWidth: true
            Controls.Button {
                text: page.busy ? "Checking…" : "Run diagnostics"
                icon.name: "system-search"
                highlighted: true
                enabled: !page.busy
                onClicked: page.runChecks()
            }
            Controls.Button {
                text: "Copy report"
                icon.name: "edit-copy"
                enabled: page.report !== null && !page.busy
                onClicked: backend.copySystemHealthReport()
                Controls.ToolTip.visible: hovered
                Controls.ToolTip.text: "Copies results without process names or PIDs"
            }
        }
        ReyOSProgressBar {
            Layout.fillWidth: true
            indeterminate: true
            visible: page.busy
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            visible: page.report !== null
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                Kirigami.Heading { text: "System checks"; level: 2 }
                Repeater {
                    model: page.report ? page.report.checks : []
                    delegate: ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing
                        RowLayout {
                            Layout.fillWidth: true
                            Kirigami.Icon {
                                source: modelData.state === "ok" ? "dialog-ok" :
                                        modelData.state === "review" ? "dialog-warning" : "dialog-information"
                                Layout.preferredWidth: Kirigami.Units.iconSizes.smallMedium
                                Layout.preferredHeight: Kirigami.Units.iconSizes.smallMedium
                            }
                            Controls.Label {
                                Layout.fillWidth: true
                                font.bold: true
                                text: page.checkTitle(modelData.id)
                                wrapMode: Text.WordWrap
                            }
                            Controls.Label {
                                text: modelData.state === "ok" ? "Checked" : modelData.state === "review" ? "Review" : "Unavailable"
                                color: modelData.state === "review" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                            }
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            textFormat: Text.PlainText
                            text: modelData.detail
                        }
                        Controls.Button {
                            visible: modelData.id === "graphics" || modelData.id === "boot" ||
                                     modelData.id === "root" || modelData.id === "space" || modelData.id === "packages"
                            text: modelData.id === "graphics" ? "Open Drivers" :
                                  modelData.id === "packages" ? "Open Updates" :
                                  modelData.id === "space" ? "Open Disk" : "Open Boot & Recovery"
                            onClicked: backend.openPage(modelData.id === "graphics" ? "DriversPage.qml" :
                                                        modelData.id === "packages" ? "UpdatesPage.qml" :
                                                        modelData.id === "space" ? "DiskPage.qml" : "RecoveryPage.qml")
                        }
                        Kirigami.Separator { Layout.fillWidth: true }
                    }
                }
            }
        }

        Kirigami.AbstractCard {
            Layout.fillWidth: true
            visible: page.report !== null
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                Kirigami.Heading { text: "Memory"; level: 2 }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: page.memory ? page.gib(page.memory.memAvailableKiB) + " available of " +
                          page.gib(page.memory.memTotalKiB) + " · " + page.gib(page.memory.memUsedKiB) + " used" :
                          "Memory snapshot unavailable."
                }
                Controls.ProgressBar {
                    Layout.fillWidth: true
                    visible: page.memory !== null
                    from: 0; to: 1
                    value: page.memory ? page.memory.memUsedKiB / page.memory.memTotalKiB : 0
                }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "Largest readable processes at scan time. RSS includes shared pages; PSS accounts for sharing when available."
                }
                Repeater {
                    model: page.memory ? page.memory.processes : []
                    delegate: RowLayout {
                        Layout.fillWidth: true
                        Controls.Label {
                            Layout.fillWidth: true
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            text: modelData.name + " (" + modelData.pid + ")"
                        }
                        Controls.Label {
                            text: page.mib(modelData.rssKiB) + " RSS" +
                                  (modelData.pssKiB === null ? "" : " · " + page.mib(modelData.pssKiB) + " PSS")
                        }
                    }
                }
                Kirigami.Heading { text: "Growth since previous scan"; level: 3 }
                Controls.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "Scan again after reproducing the workload. Only matching processes in both top-ten samples are compared. Increasing memory alone is not proof of a leak."
                }
                Controls.Label {
                    visible: page.report !== null && page.report.growth.length === 0
                    Layout.fillWidth: true
                    text: "No comparable positive growth in the recorded samples."
                    wrapMode: Text.WordWrap
                }
                Repeater {
                    model: page.report ? page.report.growth : []
                    delegate: RowLayout {
                        Layout.fillWidth: true
                        Controls.Label { Layout.fillWidth: true; textFormat: Text.PlainText; elide: Text.ElideRight; text: modelData.name }
                        Controls.Label { text: "+" + page.mib(modelData.deltaKiB) + " " + modelData.metric }
                    }
                }
            }
        }
    }
}
