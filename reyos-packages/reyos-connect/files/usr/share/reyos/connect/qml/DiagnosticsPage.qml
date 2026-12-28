import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    title: "Diagnostics"

    property var rows: []
    property bool busy: false

    function refresh() { busy = true; backend.refreshConnectionDiagnostics() }

    Component.onCompleted: refresh()

    Connections {
        target: backend
        function onConnectionDiagnosticsReady(result) { busy = false; rows = result }
    }

    actions: [
        Kirigami.Action { text: "Refresh"; icon.name: "view-refresh"; enabled: !busy; onTriggered: refresh() }
    ]

    function resultColor(result) {
        if (result === "PASS") return Kirigami.Theme.positiveTextColor
        if (result === "FAIL" || result === "ERROR") return Kirigami.Theme.negativeTextColor
        return Kirigami.Theme.disabledTextColor
    }

    ColumnLayout {
        width: parent.width
        spacing: Kirigami.Units.largeSpacing

        ReyOSProgressBar { Layout.fillWidth: true; indeterminate: true; visible: busy }

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: busy ? "Checking connection services… Previous results may be stale."
                : "Connection health • " + rows.length + " checks"
            font.bold: true
        }

        Controls.Label {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: "Not tested means a check requires an enabled service, an explicit device test, or more information."
            opacity: 0.8
        }

        SectionCard {
            Layout.fillWidth: true
            padding: Kirigami.Units.gridUnit
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing
                Repeater {
                    model: rows
                    delegate: ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        RowLayout {
                            Layout.fillWidth: true
                            Controls.Label { text: modelData.check; font.bold: true; Layout.fillWidth: true; wrapMode: Text.Wrap }
                            StatusPill {
                                text: modelData.result === "PASS" ? "Pass" : modelData.result === "FAIL" ? "Fail" : modelData.result === "ERROR" ? "Error" : modelData.result === "NOT_CONNECTED" ? "Not connected" : "Not tested"
                                tone: modelData.result === "PASS" ? "positive" : (modelData.result === "FAIL" || modelData.result === "ERROR") ? "negative" : "muted"
                            }
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            Layout.leftMargin: Kirigami.Units.smallSpacing
                            wrapMode: Text.Wrap
                            opacity: 0.7
                            font.pointSize: 9
                            text: modelData.detail
                        }
                        Kirigami.Separator { Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.smallSpacing }
                    }
                }
                Controls.Label {
                    visible: rows.length === 0 && !busy
                    opacity: 0.6
                    text: "No diagnostics returned. Click Refresh to retry."
                }
            }
        }
    }
}
