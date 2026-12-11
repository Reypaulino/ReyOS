import QtCore
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import QtWebEngine

ApplicationWindow {
    id: appWindow
    width: 1100
    height: 720
    minimumWidth: 480
    minimumHeight: 360
    visible: true
    color: "#15110E"
    title: (view.lifecycleState === WebEngineView.LifecycleState.Frozen ? "❄ " : (view.lifecycleState === WebEngineView.LifecycleState.Discarded ? "◌ " : "")) + (view.title && view.title.length ? view.title : appTitle)

    signal lifecycleActiveChanged(bool active)

    property bool keepRunning: false
    property bool pageFullScreen: false
    property int visibilityBeforeFullScreen: Window.Windowed

    function setPageFullScreen(on) {
        if (on === pageFullScreen) {
            return
        }
        if (on) {
            visibilityBeforeFullScreen = visibility
            pageFullScreen = true
            showFullScreen()
        } else {
            pageFullScreen = false
            visibility = visibilityBeforeFullScreen === Window.FullScreen ? Window.Windowed : visibilityBeforeFullScreen
        }
    }

    Shortcut {
        sequence: "Esc"
        enabled: appWindow.pageFullScreen
        onActivated: view.triggerWebAction(WebEngineView.ExitFullScreen)
    }

    // Downloads work as in the main window (Main.qml's startDownload): without
    // a handler Qt drops them silently. There is no downloads page here, so the
    // toolbar shows the progress and notifications say where the file went.
    readonly property string downloadsPath: StandardPaths.writableLocation(StandardPaths.DownloadLocation).toString().replace(/^file:\/\//, "")
    property var downloadTargets: ({})
    property int activeDownloads: 0
    property string downloadStatus: ""

    function startDownload(download) {
        download.downloadDirectory = downloadsPath
        var target = ""
        if (browserBackend.askDownloadLocation) {
            target = browserBackend.chooseDownloadLocation(download.downloadFileName)
            if (target === "") {
                download.cancel()
                return
            }
            if (browserBackend.canDownloadInto(target)) {
                var slash = target.lastIndexOf("/")
                download.downloadDirectory = target.slice(0, slash)
                download.downloadFileName = target.slice(slash + 1)
                target = ""
            }
        }
        // Still set: a folder Reyva can't write to, so move it there at the end.
        if (target !== "") {
            downloadTargets[download.id] = target
        }
        activeDownloads += 1
        download.receivedBytesChanged.connect(function() { appWindow.showProgress(download) })
        download.isFinishedChanged.connect(function() {
            if (download.isFinished) {
                appWindow.finishDownload(download)
            }
        })
        showProgress(download)
        download.accept()
        browserBackend.notify("Download started", download.downloadFileName + " is saving to " + (target !== "" ? "Downloads first" : download.downloadDirectory))
    }

    function showProgress(download) {
        downloadStatus = download.downloadFileName + (download.totalBytes > 0
            ? " · " + Math.floor(100 * download.receivedBytes / download.totalBytes) + "%"
            : " · " + Math.floor(download.receivedBytes / 1048576) + " MB")
    }

    function finishDownload(download) {
        var target = downloadTargets[download.id] || ""
        delete downloadTargets[download.id]
        if (download.state === WebEngineDownloadRequest.DownloadCompleted) {
            if (target !== "") {
                downloadStatus = "Moving " + download.downloadFileName + "…"
                browserBackend.moveDownload(download.id, download.downloadDirectory + "/" + download.downloadFileName, target)
                return
            }
            browserBackend.notify("Download finished", download.downloadFileName + " is ready in " + download.downloadDirectory)
        } else if (download.state !== WebEngineDownloadRequest.DownloadCancelled) {
            browserBackend.notify("Download failed", download.downloadFileName + " could not be saved: " + download.interruptReasonString)
        }
        activeDownloads = Math.max(0, activeDownloads - 1)
    }

    Connections {
        target: browserBackend
        function onDownloadMoved(downloadId, path, shownPath, ok) {
            appWindow.activeDownloads = Math.max(0, appWindow.activeDownloads - 1)
            var name = path.split("/").pop()
            browserBackend.notify("Download finished", ok ? name + " is saved" : name + " couldn't be moved, so it's in Downloads")
        }
    }

    // Closing the window ends the process, and its downloads with it.
    property bool closeAnyway: false
    onClosing: function(close) {
        if (activeDownloads > 0 && !closeAnyway) {
            close.accepted = false
            closeDialog.open()
        }
    }

    // target="_blank" links and window.open() after a click: many download
    // buttons are one. Same profile, so the site's sign-in still applies.
    // The open second windows. A window made with createObject(null) that
    // nothing refers to is deleted by the JavaScript garbage collector, so it
    // (and a sign-in or download in it) could vanish at any moment.
    property var childWindows: []

    function openChildWindow(request) {
        if (!request.userInitiated) {
            return
        }
        var child = childWindowComponent.createObject(null)
        childWindows.push(child)
        request.openIn(child.page)
    }

    function forgetChildWindow(child) {
        var i = childWindows.indexOf(child)
        if (i >= 0) {
            childWindows.splice(i, 1)
        }
    }

    Component {
        id: childWindowComponent
        Window {
            id: childWindow
            property alias page: childView
            width: 1000
            height: 680
            visible: true
            color: "#15110E"
            title: childView.title.length ? childView.title : appTitle
            onClosing: {
                appWindow.forgetChildWindow(childWindow)
                destroy()
            }
            WebEngineView {
                id: childView
                anchors.fill: parent
                profile: appProfile
                Component.onCompleted: userScripts.collection = view.userScripts.collection
                settings.javascriptCanOpenWindows: false
                settings.pdfViewerEnabled: true
                settings.pluginsEnabled: true
                onNewWindowRequested: function(request) { appWindow.openChildWindow(request) }
                onWindowCloseRequested: childWindow.close()
            }
        }
    }

    function isMinimized() {
        return appWindow.visibility === Window.Minimized
    }

    function canFreeze() {
        return browserBackend.lowMemoryMode && isMinimized() && !keepRunning && activeDownloads === 0 && !view.recentlyAudible
    }

    function updateLifecycle() {
        if (!canFreeze()) {
            lifecycleTimer.stop()
            view.lifecycleState = WebEngineView.LifecycleState.Active
            return
        }
        lifecycleTimer.restart()
    }

    onVisibilityChanged: updateLifecycle()
    onKeepRunningChanged: updateLifecycle()
    Component.onCompleted: updateLifecycle()

    Connections {
        target: browserBackend
        function onLowMemoryChanged() { appWindow.updateLifecycle() }
    }

    Connections {
        target: view
        function onRecentlyAudibleChanged() { appWindow.updateLifecycle() }
    }

    Timer {
        id: lifecycleTimer
        interval: view.lifecycleState === WebEngineView.LifecycleState.Active ? 120000 : 480000
        repeat: false
        onTriggered: {
            if (!appWindow.canFreeze()) {
                return
            }
            if (view.lifecycleState === WebEngineView.LifecycleState.Active) {
                if (view.recommendedState !== WebEngineView.LifecycleState.Active) {
                    view.lifecycleState = WebEngineView.LifecycleState.Frozen
                }
                lifecycleTimer.restart()
            } else if (view.lifecycleState === WebEngineView.LifecycleState.Frozen && view.recommendedState === WebEngineView.LifecycleState.Discarded) {
                view.lifecycleState = WebEngineView.LifecycleState.Discarded
            }
        }
    }

    WebEngineProfile {
        id: appProfile
        objectName: "appProfile"
        storageName: appStorageName
        persistentCookiesPolicy: WebEngineProfile.AllowPersistentCookies
        httpCacheType: WebEngineProfile.DiskHttpCache
        downloadPath: appWindow.downloadsPath
        onDownloadRequested: function(download) {
            // A new window opened only for this file has no page to show.
            var opener = download.view
            if (opener && opener !== view && /^(about:blank)?$/.test(String(opener.url))) {
                opener.Window.window.hide()
                Qt.callLater(function() { opener.Window.window.close() })
            }
            appWindow.startDownload(download)
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        ToolBar {
            visible: !appWindow.pageFullScreen
            Layout.fillWidth: true
            implicitHeight: 34
            background: Rectangle { color: (lookPalette.accentSurfaceRaised || "#302217") }
            contentItem: RowLayout {
                spacing: 3
                Label {
                    visible: appWindow.activeDownloads > 0
                    text: "Downloading " + appWindow.downloadStatus + (appWindow.activeDownloads > 1 ? "  (+" + (appWindow.activeDownloads - 1) + " more)" : "")
                    textFormat: Text.PlainText
                    elide: Text.ElideMiddle
                    color: "#F4D5A8"
                    leftPadding: 8
                    Layout.maximumWidth: appWindow.width - 140
                }
                Item { Layout.fillWidth: true }
                ToolButton {
                    id: keepRunningButton
                    icon.source: Qt.resolvedUrl("../icons/reyos-pin.svg")
                    icon.width: 16
                    icon.height: 16
                    implicitWidth: 28
                    implicitHeight: 28
                    opacity: appWindow.keepRunning ? 1.0 : 0.5
                    background: Rectangle { color: (appWindow.keepRunning || keepRunningButton.hovered) ? (lookPalette.accentSurfaceHover || "#3B291C") : "transparent"; radius: 6 }
                    onClicked: appWindow.keepRunning = !appWindow.keepRunning
                    ToolTip.visible: hovered
                    ToolTip.text: appWindow.keepRunning ? "Keep running: On — never freezes while minimized (e.g. music or a call)" : "Keep this app running in the background even when minimized"
                    Accessible.name: "Keep app running in background"
                }
                ToolButton {
                    id: memoryButton
                    icon.source: Qt.resolvedUrl("../icons/reyos-memory.svg")
                    icon.width: 16
                    icon.height: 16
                    implicitWidth: 28
                    implicitHeight: 28
                    opacity: browserBackend.lowMemoryMode ? 1.0 : 0.5
                    background: Rectangle { color: memoryButton.hovered ? (lookPalette.accentSurfaceHover || "#3B291C") : "transparent"; radius: 6 }
                    onClicked: browserBackend.toggleLowMemoryMode()
                    ToolTip.visible: hovered
                    ToolTip.text: browserBackend.lowMemoryMode ? "Low Memory Mode: On" : "Low Memory Mode: Off"
                    Accessible.name: "Low Memory Mode"
                }
                ToolButton {
                    id: shieldsButton
                    icon.source: Qt.resolvedUrl("../icons/reyos-shields.svg")
                    icon.width: 18
                    icon.height: 18
                    implicitWidth: 28
                    implicitHeight: 28
                    opacity: browserBackend.shieldsEnabled ? 1.0 : 0.5
                    background: Rectangle { color: shieldsButton.hovered ? (lookPalette.accentSurfaceHover || "#3B291C") : "transparent"; radius: 6 }
                    onClicked: siteSafetyDialog.open()
                    ToolTip.visible: hovered
                    ToolTip.text: "Site Safety"
                    Accessible.name: "Site Safety"
                }
            }
        }

        WebEngineView {
            id: view
            Layout.fillWidth: true
            Layout.fillHeight: true
            profile: appProfile
            url: appUrl
            userScripts.collection: [
                {
                    name: "reyos-fingerprint-protection",
                    sourceCode: browserBackend.fingerprintScriptSource,
                    injectionPoint: WebEngineScript.DocumentCreation,
                    worldId: WebEngineScript.MainWorld,
                    runsOnSubFrames: true
                }
            ]
            settings.javascriptCanOpenWindows: false
            settings.pdfViewerEnabled: true
            settings.pluginsEnabled: true
            settings.fullScreenSupportEnabled: true
            onFullScreenRequested: function(request) {
                request.accept()
                appWindow.setPageFullScreen(request.toggleOn)
            }
            onUrlChanged: browserBackend.setCurrentSite(url.toString())
            onNewWindowRequested: function(request) { appWindow.openChildWindow(request) }
            onPrintRequested: appWindow.printPage()
            onPrintRequestedByFrame: function(frame) { appWindow.printPage() }
            onPdfPrintingFinished: function(filePath, success) {
                if (filePath !== appWindow.printJobPath) {
                    return
                }
                appWindow.printJobPath = ""
                browserBackend.finishPrintJob(filePath, view.title, success, "print")
            }
            onLifecycleStateChanged: appWindow.lifecycleActiveChanged(lifecycleState === WebEngineView.LifecycleState.Active)
        }
    }

    Dialog {
        id: closeDialog
        title: "A download is still running"
        modal: true
        width: 420
        anchors.centerIn: parent
        padding: 18
        background: Rectangle { color: (lookPalette.accentSurfaceRaised || "#302217"); border.color: (lookPalette.accentBorder || "#8E5A2E"); border.width: 1; radius: 12 }
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                text: "Closing this window stops the download."
                wrapMode: Text.Wrap
                color: "#FFF3E6"
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                Button { text: "Stop and close"; onClicked: { appWindow.closeAnyway = true; appWindow.close() } }
                Button { text: "Keep downloading"; onClicked: closeDialog.close() }
            }
        }
    }

    Dialog {
        id: siteSafetyDialog
        title: "Site Safety"
        modal: true
        width: 450
        anchors.centerIn: parent
        padding: 18
        background: Rectangle { color: (lookPalette.accentSurfaceRaised || "#302217"); border.color: (lookPalette.accentBorder || "#8E5A2E"); border.width: 1; radius: 12 }
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                text: browserBackend.currentSite.length ? browserBackend.currentSite : appTitle
                font.bold: true
                font.pixelSize: 18
                color: "#FFF3E6"
                Layout.fillWidth: true
                elide: Text.ElideMiddle
            }
            Label {
                text: String(view.url).indexOf("https:") === 0 ? "Connection: Secure HTTPS" : "Connection: Not secure — this page does not use HTTPS"
                wrapMode: Text.Wrap
                color: String(view.url).indexOf("https:") === 0 ? "#9AD8AE" : "#F0B46A"
                Layout.fillWidth: true
            }
            Label {
                text: "Site permission requests (camera, location, etc.) aren't supported in installed apps yet."
                wrapMode: Text.Wrap
                color: "#D7C1AA"
                Layout.fillWidth: true
            }
            Rectangle { Layout.fillWidth: true; height: 1; color: (lookPalette.accentBorder || "#8E5A2E") }
            Label {
                text: "ReyOS Shields: " + (browserBackend.shieldsEnabled ? "On" : "Off") + " · " + browserBackend.blockedRequestCount + " requests blocked this session"
                wrapMode: Text.Wrap
                color: "#F4D5A8"
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: browserBackend.shieldsEnabled ? "Turn Shields Off" : "Turn Shields On"
                    onClicked: browserBackend.toggleShields()
                }
                Button {
                    visible: browserBackend.currentSite.length > 0
                    text: browserBackend.currentSiteShieldsEnabled ? "Disable for this site" : "Enable for this site"
                    onClicked: browserBackend.toggleCurrentSiteShields()
                }
            }
            Label {
                text: "This app keeps its own sign-in and session data, so you stay logged in between launches."
                wrapMode: Text.Wrap
                color: "#D7C1AA"
                Layout.fillWidth: true
            }
            Button { text: "Close"; Layout.alignment: Qt.AlignRight; onClicked: siteSafetyDialog.close() }
        }
    }

    Shortcut { sequence: "Alt+Left"; onActivated: if (view.canGoBack) view.goBack() }
    Shortcut { sequence: StandardKey.Back; onActivated: if (view.canGoBack) view.goBack() }
    Shortcut { sequence: "Alt+Right"; onActivated: if (view.canGoForward) view.goForward() }
    Shortcut { sequence: StandardKey.Forward; onActivated: if (view.canGoForward) view.goForward() }
    Shortcut { sequence: StandardKey.Refresh; onActivated: view.reload() }
    Shortcut { sequence: StandardKey.Quit; onActivated: appWindow.close() }
    Shortcut { sequence: StandardKey.Print; onActivated: appWindow.printPage() }

    property string printJobPath: ""

    function printPage() {
        if (printJobPath.length) {
            return
        }
        printJobPath = browserBackend.newPrintFile()
        view.printToPdf(printJobPath, browserBackend.printPageSizeId())
    }
}
