import QtQuick
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: appWindow
    title: "ReyOS Welcome"
    width: 900
    height: 660
    minimumWidth: 720
    minimumHeight: 560
    color: ReyOSStyle.bg

    // Choices collected across the steps, read by the Summary/Install pages.
    property string chosenLook: ""   // set to the current Look when the Look step opens
    property bool allowPanelEditing: false
    property bool installNvidia: false
    property var driverStatus: null
    property var backupStatus: null

    pageStack.initialPage: Qt.resolvedUrl("WelcomePage.qml")
    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.None
    // Without this, Kirigami's PageRow shows multiple wizard steps side-by-side
    // as columns whenever the window is wide enough (its default adaptive
    // multi-column behavior, meant for browser-style apps) -- this is a linear
    // wizard, each step should fully replace the previous one.
    pageStack.columnView.columnResizeMode: Kirigami.ColumnView.SingleColumn

    // Probed once at start, in the background, so the Drivers and Backup
    // steps are ready by the time someone reaches them.
    Connections {
        target: backend
        function onDriverStatusReady(status) { appWindow.driverStatus = status; appWindow.installNvidia = status.offer }
        function onBackupStatusReady(status) { appWindow.backupStatus = status }
    }
    // Closing mid-install would leave the install running unseen.
    onClosing: (close) => {
        if (backend.installing()) {
            close.accepted = false
            showPassiveNotification("Please wait: ReyOS is still installing. This window closes on its own when you press Finish.")
        }
    }

    Component.onCompleted: {
        backend.refreshDriverStatus()
        backend.refreshBackupStatus()
    }
}
