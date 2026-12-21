import QtCore
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtWebChannel
import QtWebEngine
import "components"

ApplicationWindow {
    id: window
    width: 1200
    height: 760
    minimumWidth: 760
    minimumHeight: 520
    visible: true
    title: currentView && currentView.title ? currentView.title + " — Reyva" : "Reyva"
    color: accentSurfaceWindow

    // pages.count is read so this re-evaluates once the first tab's view exists.
    property var currentView: pages.count > tabBar.currentIndex ? pages.itemAt(tabBar.currentIndex) : null
    property var downloadRequests: ({})
    property var closedTabsStack: []
    property int findMatchCount: 0
    // True while a page (a video player's fullscreen button) is fullscreen:
    // the browser chrome is hidden and the window goes fullscreen with it.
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
    readonly property string downloadsPath: StandardPaths.writableLocation(StandardPaths.DownloadLocation).toString().replace(/^file:\/\//, "")
    readonly property url homeUrl: Qt.resolvedUrl("../home.html")

    // The active Look's accent, and every shade derived from it, centralized
    // here instead of scattered as literal hex through ~180 places in this
    // file. applyLook() (reyos-control-center-gui) patches these 9
    // declarations directly by name on a Look switch -- a flat per-channel
    // RGB patch of scattered literals was tried first and needed four
    // separate bug fixes in one session (wrong derivation source when the
    // literals drifted out of sync with each other, hue collapsing toward
    // blue for any accent Copper-shaped math didn't fit, over-broad matching
    // corrupting an unrelated field, and floating-point rounding silently
    // breaking the match). A single named property per role has none of
    // those failure modes: QML's own binding system propagates one change
    // to every usage, so there's nothing left to scan for or get out of sync.
    // Copper unless ReyOS has another Look (lookPalette, from main.py).
    readonly property color accentColor: lookPalette.accentColor || "#C97932"          // the raw accent
    readonly property color accentBorder: lookPalette.accentBorder || "#8E5B2E"          // every popup/dialog border + hairline divider
    readonly property color accentSurfaceHover: lookPalette.accentSurfaceHover || "#3B2B1C"    // hover/highlighted/checked-alt chip background
    readonly property color accentSurfaceRaised: lookPalette.accentSurfaceRaised || "#302317"   // popup/dialog/menu-item default background
    readonly property color accentSurfaceBase: lookPalette.accentSurfaceBase || "#211911"     // deepest background (tab strip, article view, root window)
    readonly property color accentSurfaceToolbar: lookPalette.accentSurfaceToolbar || "#241B13"  // toolbar background
    readonly property color accentSurfaceWindow: lookPalette.accentSurfaceWindow || "#15110E"   // root window background
    readonly property color accentHoverStrong: lookPalette.accentHoverStrong || "#4A3420"     // pinned ("keep alive") tab's own hover shade
    readonly property color accentGlow: lookPalette.accentGlow || "#F0A96A"             // non-https padlock / accent label text
    readonly property string iconLinkFinderScript: "(function() { function abs(href) { try { return new URL(href, document.baseURI).href } catch (e) { return '' } } var links = document.querySelectorAll('link[rel~=\"icon\"], link[rel=\"apple-touch-icon\"], link[rel=\"apple-touch-icon-precomposed\"]'); var best = ''; var bestSize = 0; for (var i = 0; i < links.length; i++) { var link = links[i]; var href = link.getAttribute('href'); if (!href) continue; var size = 32; var sizesAttr = link.getAttribute('sizes') || ''; var match = sizesAttr.match(/(\\d+)x\\d+/); if (match) { size = parseInt(match[1], 10) } else if ((link.getAttribute('rel') || '').indexOf('apple-touch-icon') !== -1) { size = 180 } if (size > bestSize) { bestSize = size; best = href } } return best ? abs(best) : '' })()"

    // Fusion draws every stock control from the palette, so this one block
    // keeps dialogs, fields, menus and buttons dark and on the active Look.
    palette.window: accentSurfaceRaised
    palette.windowText: "#FFF3E6"
    palette.base: accentSurfaceWindow
    palette.alternateBase: accentSurfaceBase
    palette.text: "#FFF3E6"
    palette.button: accentSurfaceHover
    palette.buttonText: "#FFF3E6"
    palette.highlight: accentColor
    palette.highlightedText: "#FFFFFF"
    palette.placeholderText: "#9F8873"
    palette.toolTipBase: accentSurfaceRaised
    palette.toolTipText: "#FFF3E6"
    palette.light: accentHoverStrong
    palette.midlight: accentSurfaceHover
    palette.mid: accentBorder
    palette.dark: accentSurfaceBase
    palette.shadow: "#000000"
    palette.link: accentGlow
    palette.brightText: accentGlow
    palette.disabled.buttonText: "#8C7867"
    palette.disabled.windowText: "#8C7867"
    palette.disabled.text: "#8C7867"

    // For components created inside a Component/delegate, where a plain
    // `theme: theme` would bind the component's own property to itself.
    readonly property QtObject reyvaTheme: theme

    QtObject {
        id: theme
        readonly property color accent: window.accentColor
        readonly property color border: window.accentBorder
        readonly property color hover: window.accentSurfaceHover
        readonly property color hoverStrong: window.accentHoverStrong
        readonly property color raised: window.accentSurfaceRaised
        readonly property color base: window.accentSurfaceBase
        readonly property color toolbar: window.accentSurfaceToolbar
        readonly property color windowBg: window.accentSurfaceWindow
        readonly property color glow: window.accentGlow
    }

    readonly property bool currentIsHome: currentView ? isHomeUrl(currentView.url.toString()) : true
    readonly property bool currentIsHttps: currentView ? String(currentView.url).indexOf("https:") === 0 : false
    readonly property real tabWidth: Math.max(112, Math.min(224, (tabStrip.width - brandRow.width - newTabButton.width - tabSearchButton.width - 54) / Math.max(1, tabs.count)))
    readonly property bool compactToolbar: width < 900
    property int activeDownloadCount: 0
    // Tabs along the top (default) or in a sidebar (Settings > Tabs).
    readonly property bool verticalTabs: browserBackend.tabLayout === "vertical"
    // The side list folds down to a strip of site icons (button in the tab strip).
    readonly property bool sideTabsCollapsed: browserBackend.sideTabsCollapsed
    readonly property int sideTabsWidth: verticalTabs && !pageFullScreen ? (sideTabsCollapsed ? 52 : 248) : 0

    ListModel { id: tabs }
    ListModel { id: downloads }
    ListModel { id: sessionHistory }

    WebEngineProfile {
        id: privateProfile
        objectName: "privateProfile"
        offTheRecord: true
        httpCacheType: WebEngineProfile.MemoryHttpCache
        persistentCookiesPolicy: WebEngineProfile.NoPersistentCookies
        downloadPath: window.downloadsPath
        onDownloadRequested: function(download) {
            var view = download.view
            window.startDownload(download)
            Qt.callLater(window.closeDownloadOnlyTab, view)
        }
    }

    function isHomeUrl(value) {
        var candidate = String(value || "")
        return candidate === homeUrl.toString()
    }

    function isReaderUrl(value) {
        var candidate = String(value || "")
        return candidate.indexOf("data:text/html") === 0 && candidate.indexOf("reyos-reader-view") > 0
    }

    function addressLabel() {
        if (!currentView || isHomeUrl(currentView.url.toString())) {
            return ""
        }
        return currentView.url.toString()
    }

    function recordHistory(pageUrl, pageTitle) {
        if (!pageUrl || isHomeUrl(pageUrl) || isReaderUrl(pageUrl)) {
            return
        }
        if (sessionHistory.count > 0 && sessionHistory.get(sessionHistory.count - 1).pageUrl === pageUrl) {
            sessionHistory.setProperty(sessionHistory.count - 1, "pageTitle", pageTitle || pageUrl)
            return
        }
        sessionHistory.append({ pageUrl: pageUrl, pageTitle: pageTitle || pageUrl })
        if (sessionHistory.count > 50) {
            sessionHistory.remove(0)
        }
    }

    function updateHistoryTitle(pageUrl, pageTitle) {
        for (var i = sessionHistory.count - 1; i >= 0; --i) {
            if (sessionHistory.get(i).pageUrl === pageUrl) {
                sessionHistory.setProperty(i, "pageTitle", pageTitle || pageUrl)
                return
            }
        }
    }

    function openHistoryPage(pageUrl) {
        if (currentView) {
            currentView.url = pageUrl
        }
        historyDialog.close()
    }

    function syncCurrentSite() {
        if (currentView) {
            browserBackend.setCurrentSite(currentView.url.toString())
        }
        if (!address.activeFocus) {
            address.text = window.addressLabel()
        }
    }

    function updateDownload(download) {
        for (var i = 0; i < downloads.count; ++i) {
            if (downloads.get(i).downloadId === download.id) {
                downloads.setProperty(i, "receivedBytes", download.receivedBytes)
                downloads.setProperty(i, "totalBytes", download.totalBytes)
                break
            }
        }
    }

    function finishDownload(download) {
        for (var i = 0; i < downloads.count; ++i) {
            if (downloads.get(i).downloadId === download.id) {
                var completed = download.state === WebEngineDownloadRequest.DownloadCompleted
                var cancelled = download.state === WebEngineDownloadRequest.DownloadCancelled
                if (!downloads.get(i).finished) {
                    activeDownloadCount = Math.max(0, activeDownloadCount - 1)
                }
                downloads.setProperty(i, "finished", true)
                downloads.setProperty(i, "completed", completed)
                downloads.setProperty(i, "path", download.downloadDirectory + "/" + download.downloadFileName)
                if (completed && downloads.get(i).target !== "") {
                    // Picked another place in the save dialog: move it there.
                    downloads.setProperty(i, "status", "Moving…")
                    downloads.setProperty(i, "completed", false)
                    browserBackend.moveDownload(download.id, downloads.get(i).path, downloads.get(i).target)
                    break
                }
                downloads.setProperty(i, "status", completed ? "Completed" : (cancelled ? "Cancelled" : "Failed: " + download.interruptReasonString))
                if (completed) {
                    // Saved straight into a picked folder: say which one.
                    var where = download.downloadDirectory === downloadsPath ? "Downloads" : download.downloadDirectory.split("/").pop()
                    browserBackend.notify("Download finished", download.downloadFileName + " is ready in " + where)
                } else if (!cancelled) {
                    browserBackend.notify("Download failed", download.downloadFileName + " could not be saved")
                }
                break
            }
        }
    }

    function startDownload(download) {
        download.downloadDirectory = downloadsPath
        downloads.append({
            downloadId: download.id,
            name: download.downloadFileName,
            status: "Starting",
            receivedBytes: download.receivedBytes,
            totalBytes: download.totalBytes,
            finished: false,
            completed: false,
            path: downloadsPath + "/" + download.downloadFileName,
            shownPath: downloadsPath + "/" + download.downloadFileName,
            target: ""
        })
        downloadRequests[download.id] = download
        activeDownloadCount += 1
        function updateProgress() { window.updateDownload(download) }
        function finished() {
            if (!download.isFinished) return
            download.receivedBytesChanged.disconnect(updateProgress)
            download.totalBytesChanged.disconnect(updateProgress)
            download.isFinishedChanged.disconnect(finished)
            delete downloadRequests[download.id]
            // Keep only plain history fields; the Qt profile owns the request.
            window.finishDownload(download)
        }
        download.receivedBytesChanged.connect(updateProgress)
        download.totalBytesChanged.connect(updateProgress)
        download.isFinishedChanged.connect(finished)
        if (!browserBackend.askDownloadLocation) {
            download.accept()
            browserBackend.notify("Download started", download.downloadFileName + " is saving to Downloads")
            return
        }
        // "Ask where to save each file": asked before accepting, so the
        // file can go straight into the picked folder. Downloading to
        // Downloads first and moving it later filled a small system drive.
        var target = browserBackend.chooseDownloadLocation(download.downloadFileName)
        var row = window.downloadRow(download.id)
        if (target === "") {
            download.cancel()
            return
        }
        var slash = target.lastIndexOf("/")
        if (browserBackend.canDownloadInto(target)) {
            download.downloadDirectory = target.slice(0, slash)
            download.downloadFileName = target.slice(slash + 1)
            if (row >= 0) {
                downloads.setProperty(row, "name", download.downloadFileName)
                downloads.setProperty(row, "path", target)
                downloads.setProperty(row, "shownPath", target)
            }
            download.accept()
            browserBackend.notify("Download started", download.downloadFileName + " is saving to " + download.downloadDirectory)
            return
        }
        // A folder Reyva can't write to directly: download to Downloads,
        // then move it there when it's done.
        download.accept()
        if (row >= 0 && target !== downloads.get(row).path) downloads.setProperty(row, "target", target)
        browserBackend.notify("Download started", download.downloadFileName + " is saving to Downloads first")
    }

    function downloadRow(downloadId) {
        for (var i = 0; i < downloads.count; ++i)
            if (downloads.get(i).downloadId === downloadId) return i
        return -1
    }

    Connections {
        target: browserBackend
        function onDownloadMoved(downloadId, path, shownPath, ok) {
            var row = window.downloadRow(downloadId)
            if (row < 0) return
            downloads.setProperty(row, "path", path)
            // Where it really is: in the Flatpak, path is the file-chooser
            // portal's /run/user/<uid>/doc/... copy, which only Reyva can use.
            downloads.setProperty(row, "shownPath", shownPath)
            downloads.setProperty(row, "completed", true)
            downloads.setProperty(row, "status", ok ? "Completed" : "Couldn't move it; it's in Downloads")
            var name = path.split("/").pop()
            if (ok) browserBackend.notify("Download finished", name + " is saved")
            else browserBackend.notify("Download finished", name + " couldn't be moved, so it's in Downloads")
        }
    }

    // Removes finished downloads (done, cancelled or failed) from the list;
    // the files themselves stay where they are.
    function clearFinishedDownloads() {
        for (var i = downloads.count - 1; i >= 0; --i)
            if (downloads.get(i).finished && downloads.get(i).status.indexOf("Moving") !== 0) {
                delete downloadRequests[downloads.get(i).downloadId]
                downloads.remove(i)
            }
    }

    function removeDownloadRow(downloadId) {
        var row = window.downloadRow(downloadId)
        if (row >= 0 && downloads.get(row).finished) {
            delete downloadRequests[downloadId]
            downloads.remove(row)
        }
    }

    // In-progress downloads are counted in activeDownloadCount, so the rest
    // of the list is finished (ListModel.get() isn't a binding dependency).
    readonly property int finishedDownloadCount: Math.max(0, downloads.count - activeDownloadCount)

    function cancelDownload(downloadId) {
        var request = downloadRequests[downloadId]
        if (request && !request.isFinished) {
            request.cancel()
        }
    }

    function openDownload(path) {
        Qt.openUrlExternally("file://" + path.split("/").map(encodeURIComponent).join("/"))
    }

    // Site permission requests. Each names the site that asked (not the tab
    // you happen to be looking at) and what it wants; more than one waits
    // its turn. WebEnginePermission has grant()/deny() (6.8+): the old code
    // called reject(), which doesn't exist, so Block threw an error and the
    // request was never answered.
    property var permissionQueue: []

    function permissionLabel(type) {
        switch (type) {
        case WebEnginePermission.PermissionType.Geolocation: return "know your location"
        case WebEnginePermission.PermissionType.MediaAudioCapture: return "use your microphone"
        case WebEnginePermission.PermissionType.MediaVideoCapture: return "use your camera"
        case WebEnginePermission.PermissionType.MediaAudioVideoCapture: return "use your camera and microphone"
        case WebEnginePermission.PermissionType.DesktopVideoCapture: return "see your screen"
        case WebEnginePermission.PermissionType.DesktopAudioVideoCapture: return "see your screen and hear its sound"
        case WebEnginePermission.PermissionType.Notifications: return "show notifications"
        case WebEnginePermission.PermissionType.ClipboardReadWrite: return "read and change your clipboard"
        case WebEnginePermission.PermissionType.MouseLock: return "hide and lock your mouse pointer"
        case WebEnginePermission.PermissionType.LocalFontsAccess: return "see the fonts installed on this computer"
        default: return "use a protected feature"
        }
    }

    function permissionShortLabel(type) {
        switch (type) {
        case WebEnginePermission.PermissionType.Geolocation: return "Location"
        case WebEnginePermission.PermissionType.MediaAudioCapture: return "Microphone"
        case WebEnginePermission.PermissionType.MediaVideoCapture: return "Camera"
        case WebEnginePermission.PermissionType.MediaAudioVideoCapture: return "Camera and microphone"
        case WebEnginePermission.PermissionType.DesktopVideoCapture: return "Screen"
        case WebEnginePermission.PermissionType.DesktopAudioVideoCapture: return "Screen and sound"
        case WebEnginePermission.PermissionType.Notifications: return "Notifications"
        case WebEnginePermission.PermissionType.ClipboardReadWrite: return "Clipboard"
        case WebEnginePermission.PermissionType.MouseLock: return "Mouse lock"
        case WebEnginePermission.PermissionType.LocalFontsAccess: return "Fonts"
        default: return "Other"
        }
    }

    function requestPermission(permission) {
        if (permission.permissionType === WebEnginePermission.PermissionType.Unsupported) {
            permission.deny()
            return
        }
        var queue = permissionQueue.slice()
        queue.push(permission)
        permissionQueue = queue
        if (!permissionDialog.visible) {
            showNextPermission()
        }
    }

    function showNextPermission() {
        if (permissionQueue.length === 0) {
            return
        }
        var queue = permissionQueue.slice()
        var next = queue.shift()
        permissionQueue = queue
        permissionDialog.permissionRequest = next
        permissionDialog.answered = false
        var host = String(next.origin).replace(/^[a-z]+:\/\//, "").replace(/\/.*$/, "")
        permissionDialog.site = host.length ? host : "This website"
        permissionDialog.what = permissionLabel(next.permissionType)
        permissionDialog.open()
    }

    function openAddress(value) {
        var text = value.trim()
        if (!text.length || !currentView) {
            return
        }
        if (!text.match(/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//)) {
            if (text.indexOf(".") >= 0 && text.indexOf(" ") < 0) {
                text = "https://" + text
            } else {
                text = browserBackend.searchBase + encodeURIComponent(text)
            }
        }
        currentView.url = text
        address.focus = false
        Qt.callLater(window.syncCurrentSite)
    }

    function toggleBookmark() {
        if (!currentView || isHomeUrl(currentView.url.toString())) {
            return
        }
        var url = currentView.url.toString()
        if (browserBackend.isBookmarked(url)) {
            browserBackend.removeBookmark(url)
        } else {
            browserBackend.addBookmark(url, currentView.title || currentView.url.host)
        }
    }

    function openManageApps() {
        manageAppsDialog.open()
    }

    // view: the tab the dialog was opened from (gone if it was closed since).
    function confirmInstallApp(view, url, title) {
        if (!view) {
            browserBackend.installAsApp(url, title, "", "")
            return
        }
        view.runJavaScript(iconLinkFinderScript, function(result) {
            var icon = view ? String(view.icon) : ""
            if (result && result.length > 0) {
                browserBackend.installAsApp(url, title, "", result)
            } else if (!icon.length) {
                // No icon at all: an Image with an empty source never reports
                // Ready or Error, so the grabber would never install the app.
                browserBackend.installAsApp(url, title, "", "")
            } else {
                // A new grabber each time: a shared one did nothing when the
                // same icon came twice, and two installs could swap icons.
                appIconGrabber.createObject(window.contentItem, { pageUrl: url, pageTitle: title, source: icon })
            }
        })
    }

    function installCurrentAsApp() {
        if (!currentView || isHomeUrl(currentView.url.toString())) {
            return
        }
        installAppNameDialog.pendingView = currentView
        installAppNameDialog.pendingUrl = currentView.url.toString()
        installAppNameField.text = currentView.title || currentView.url.host
        installAppNameDialog.open()
        installAppNameField.selectAll()
        installAppNameField.forceActiveFocus()
    }

    function openBookmarkUrl(pageUrl) {
        if (!pageUrl) {
            return
        }
        if (!currentView) {
            window.initializeFirstTab()
        }
        if (currentView) {
            currentView.url = pageUrl
        }
    }

    function escapeReaderHtml(value) {
        return String(value || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/\"/g, "&quot;")
            .replace(/'/g, "&#39;")
    }

    function readerIsActive() {
        return tabs.count > tabBar.currentIndex && tabs.get(tabBar.currentIndex).readerOriginalUrl.length > 0
    }

    function buildReaderHtml(title, sourceUrl, text) {
        var t = window.escapeReaderHtml(title)
        var u = window.escapeReaderHtml(sourceUrl)
        var body = window.escapeReaderHtml(text)
        return "<!--reyos-reader-view--><!doctype html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Reader: " + t + "</title><style>:root{color-scheme:dark}body{margin:0;background:linear-gradient(145deg,#15110E,#241B13);color:#FFF3E6;font:19px/1.8 Georgia,serif}.shell{max-width:900px;margin:42px auto;padding:0 24px 72px}.mast{border:1px solid #8E5B2E;border-bottom:0;border-radius:18px 18px 0 0;padding:24px 34px 20px;background:linear-gradient(135deg,#3B2B1C,#302317)}.brand{font:700 13px system-ui,sans-serif;letter-spacing:1.2px;color:#F0A96A;text-transform:uppercase}.source{margin-top:9px;color:#F4D5A8;font:13px system-ui,sans-serif;word-break:break-all}article{background:#211911;border:1px solid #8E5B2E;border-radius:0 0 18px 18px;padding:34px;box-shadow:0 18px 52px #0008;white-space:pre-wrap}h1{font:700 37px/1.18 system-ui,sans-serif;letter-spacing:-.7px;color:#fff;margin:0}</style></head><body><main class=\"shell\"><header class=\"mast\"><div class=\"brand\">ReyOS Reader</div><h1>" + t + "</h1><div class=\"source\">" + u + "</div></header><article>" + body + "</article></main></body></html>"
    }

    function openReaderMode() {
        if (!currentView) {
            return
        }
        if (readerIsActive()) {
            var originalUrl = tabs.get(tabBar.currentIndex).readerOriginalUrl
            tabs.setProperty(tabBar.currentIndex, "readerOriginalUrl", "")
            currentView.url = originalUrl
            return
        }
        var sourceUrl = currentView.url.toString()
        if (isReaderUrl(sourceUrl)) {
            return
        }
        var tabIndex = tabBar.currentIndex
        var extractScript = "(function(){var root=document.querySelector('article, main, [role=main]')||document.body;return JSON.stringify({title:document.title||'Reader view',text:root?root.innerText:''})})()"
        currentView.runJavaScript(extractScript, function(result) {
            var data = null
            try {
                data = JSON.parse(result)
            } catch (e) {
                data = null
            }
            if (!data || !data.text) {
                browserBackend.notify("Reader Mode", "This page could not be converted to a reading view")
                return
            }
            tabs.setProperty(tabIndex, "readerOriginalUrl", sourceUrl)
            currentView.url = "data:text/html;charset=utf-8," + encodeURIComponent(window.buildReaderHtml(data.title, sourceUrl, data.text))
        })
    }

    // Print and Save as PDF open the print preview (components/PrintPreview.qml).
    function printPage(view, mode) {
        if (!view || isHomeUrl(view.url.toString())) {
            return
        }
        printPreview.open(view, mode)
    }

    function printFinished(view, filePath, success) {
        printPreview.pdfReady(filePath, success)
    }

    function findInPage(query, backwards) {
        if (!currentView) {
            return
        }
        currentView.findText(query, backwards ? WebEngineView.FindBackward : 0, function(count) {
            window.findMatchCount = count
        })
    }

    function openFind() {
        findDialog.open()
        Qt.callLater(function() {
            findField.forceActiveFocus()
            findField.selectAll()
        })
    }

    property bool startedWithUrls: false

    function initializeFirstTab(startUrls) {
        if (startUrls && startUrls.length > 0) {
            startedWithUrls = true
            for (var i = 0; i < startUrls.length; ++i) {
                openInNewTab(startUrls[i])
            }
            tabBar.currentIndex = tabs.count - 1
        } else if (tabs.count === 0) {
            addTab()
        }
        var pending = browserBackend.pendingRecovery()
        if (pending && pending.tabs && pending.tabs.length > 0) {
            recoveryBar.pending = pending
        } else if (!browserBackend.onboardingCompleted && !startedWithUrls) {
            // A link opened from another app goes straight to its page; the
            // welcome waits for a normal start.
            welcome.open()
        }
    }

    function addTab() {
        tabs.append({ pageUrl: homeUrl.toString(), pageTitle: "New Tab", readerOriginalUrl: "", keepAlive: false })
        tabBar.currentIndex = tabs.count - 1
        Qt.callLater(newTabPage.focusSearch)
    }

    // Opens in the background (links, "Open all"), or in front with select.
    function openInNewTab(pageUrl, select) {
        if (!pageUrl) {
            return
        }
        tabs.append({ pageUrl: String(pageUrl), pageTitle: "Loading…", readerOriginalUrl: "", keepAlive: false })
        if (select) {
            tabBar.currentIndex = tabs.count - 1
        }
    }

    // target="_blank" links and window.open() after a click. Qt drops them
    // without a handler, so those links (many download buttons) did nothing.
    function openRequestedTab(request) {
        if (!request.userInitiated) {
            return
        }
        tabs.append({ pageUrl: "about:blank", pageTitle: "Loading…", readerOriginalUrl: "", keepAlive: false })
        var openerIndex = tabBar.currentIndex
        var view = pages.itemAt(tabs.count - 1)
        view.openerIndex = openerIndex
        request.openIn(view)
        if (request.destination !== WebEngineNewWindowRequest.InNewBackgroundTab) {
            tabBar.currentIndex = tabs.count - 1
        }
    }

    // A tab opened only for a download has no page to show: close it.
    function closeDownloadOnlyTab(view) {
        for (var i = 0; view && i < tabs.count; ++i) {
            if (pages.itemAt(i) === view && view.openerIndex >= 0 && /^(about:blank)?$/.test(String(view.url))) {
                var back = view.openerIndex
                tabs.remove(i)
                tabBar.currentIndex = Math.min(back, tabs.count - 1)
                return
            }
        }
    }

    function lifecycleName(view) {
        if (!view) return ""
        if (view.lifecycleState === WebEngineView.LifecycleState.Discarded) return "discarded"
        if (view.lifecycleState === WebEngineView.LifecycleState.Frozen) return "frozen"
        return ""
    }

    // The open tabs as plain data for the dashboard and tab search. Reads
    // only the tab list and each view's state: a sleeping tab isn't woken.
    function tabSnapshot() {
        var list = []
        for (var i = 0; i < tabs.count; ++i) {
            var tab = tabs.get(i)
            var url = tab.readerOriginalUrl.length ? tab.readerOriginalUrl : tab.pageUrl
            list.push({ index: i, title: tab.pageTitle, url: url, home: isHomeUrl(tab.pageUrl) || i === tabBar.currentIndex,
                        state: lifecycleName(pages.itemAt(i)) })
        }
        return list
    }

    // Switches to an existing tab. If you came from an empty New Tab (no
    // page in it yet), that tab is closed, as "Switch to tab" does in other
    // browsers, instead of being left behind.
    function activateTab(index) {
        if (index < 0 || index >= tabs.count) {
            return
        }
        var from = tabBar.currentIndex
        var fromView = pages.itemAt(from)
        var dropFrom = from !== index && tabs.count > 1 && fromView && isHomeUrl(fromView.url.toString()) && !fromView.canGoBack
        tabBar.currentIndex = index
        if (dropFrom) {
            tabs.remove(from)
            tabBar.currentIndex = from < index ? index - 1 : index
        }
    }

    function refreshDashboard() {
        if (newTabPage.visible && newTabPage.showingResults) {
            newTabPage.refreshResults()
        }
        if (tabSearch.visible) {
            tabSearch.refresh()
        }
    }

    Connections {
        target: tabs
        function onCountChanged() { window.refreshDashboard(); window.scheduleSessionSave() }
        function onDataChanged() { window.refreshDashboard(); window.scheduleSessionSave() }
    }

    // ---- Opt-in crash recovery: addresses and titles of the open tabs are
    // written a moment after they change (never page contents or form data);
    // a clean quit deletes the file (main.py).
    Timer {
        id: sessionSaveTimer
        interval: 1500
        repeat: false
        onTriggered: window.saveSessionNow()
    }

    function scheduleSessionSave() {
        if (browserBackend.crashRecovery) {
            sessionSaveTimer.restart()
        }
    }

    function saveSessionNow() {
        if (!browserBackend.crashRecovery) {
            return
        }
        var list = []
        var current = 0
        for (var i = 0; i < tabs.count; ++i) {
            var tab = tabs.get(i)
            var url = tab.readerOriginalUrl.length ? tab.readerOriginalUrl : tab.pageUrl
            if (isHomeUrl(url) || !/^https?:/.test(url)) continue
            if (i === tabBar.currentIndex) current = list.length
            list.push({ url: url, title: tab.pageTitle })
        }
        browserBackend.saveSession(list, current)
    }

    Connections {
        target: browserBackend
        function onCrashRecoveryChanged() { window.scheduleSessionSave() }
    }

    function restoreSession(data) {
        if (!data || !data.tabs || data.tabs.length === 0) {
            return
        }
        // The empty New Tab shown at start is replaced, not kept beside them.
        var replaceBlank = tabs.count === 1 && currentView && isHomeUrl(currentView.url.toString()) && !currentView.canGoBack
        var first = tabs.count
        for (var i = 0; i < data.tabs.length; ++i) {
            tabs.append({ pageUrl: data.tabs[i].url, pageTitle: data.tabs[i].title || "Loading…", readerOriginalUrl: "", keepAlive: false })
        }
        var target = first + Math.min(data.current || 0, data.tabs.length - 1)
        tabBar.currentIndex = target
        if (replaceBlank) {
            tabs.remove(0)
            // Absolute, not relative: TabBar may already have shifted it.
            tabBar.currentIndex = target - 1
        }
    }

    function openShortcutDialog(index) {
        shortcutDialog.editIndex = index
        shortcutDialog.errorText = ""
        var entry = index >= 0 ? browserBackend.shortcuts[index] : null
        shortcutNameField.text = entry ? entry.title : ""
        shortcutUrlField.text = entry ? entry.url : ""
        shortcutDialog.open()
        Qt.callLater(function() { (entry ? shortcutNameField : shortcutUrlField).forceActiveFocus() })
    }

    function stashClosedTab(index) {
        var tab = tabs.get(index)
        if (tab.pageUrl && !isHomeUrl(tab.pageUrl)) {
            closedTabsStack.push({ pageUrl: tab.pageUrl, pageTitle: tab.pageTitle })
            if (closedTabsStack.length > 10) {
                closedTabsStack.shift()
            }
        }
    }

    function closeCurrentTab() {
        stashClosedTab(tabBar.currentIndex)
        if (tabs.count === 1) {
            currentView.url = homeUrl
            return
        }
        tabs.remove(tabBar.currentIndex)
        tabBar.currentIndex = Math.max(0, tabBar.currentIndex - 1)
    }

    function closeTab(index) {
        stashClosedTab(index)
        if (tabs.count === 1) {
            currentView.url = homeUrl
            return
        }
        tabs.remove(index)
        tabBar.currentIndex = Math.max(0, Math.min(index, tabs.count - 1))
    }

    function reopenClosedTab() {
        if (closedTabsStack.length === 0) {
            return
        }
        var tab = closedTabsStack.pop()
        tabs.append({ pageUrl: tab.pageUrl, pageTitle: tab.pageTitle, readerOriginalUrl: "", keepAlive: false })
        tabBar.currentIndex = tabs.count - 1
    }

    Shortcut { sequence: "Ctrl+T"; onActivated: window.addTab() }
    Shortcut { sequence: "Ctrl+Shift+A"; onActivated: tabSearch.visible ? tabSearch.close() : tabSearch.open() }
    Shortcut { sequence: "Ctrl+W"; onActivated: window.closeCurrentTab() }
    Shortcut { sequence: "Ctrl+Shift+T"; onActivated: window.reopenClosedTab() }
    Shortcut { sequence: "Ctrl+L"; onActivated: { address.forceActiveFocus(); address.selectAll() } }
    Shortcut { sequence: "Ctrl+R"; onActivated: { if (currentView) currentView.reload() } }
    Shortcut { sequence: "Ctrl+F"; onActivated: window.openFind() }
    Shortcut { sequence: "Ctrl+P"; onActivated: window.printPage(currentView, "print") }
    Shortcut { sequence: "Ctrl+Shift+R"; onActivated: window.openReaderMode() }
    Shortcut { sequence: "Ctrl+Q"; onActivated: Qt.quit() }
    Shortcut {
        sequence: "Esc"
        enabled: window.pageFullScreen
        onActivated: if (currentView) currentView.triggerWebAction(WebEngineView.ExitFullScreen)
    }

    Connections {
        target: passwordBridge
        function onSavePromptRequested(origin, username, password) {
            passwordPrompt.origin = origin
            passwordPrompt.username = username
            passwordPrompt.password = password
            passwordPrompt.walletMissing = browserBackend.passwordWalletMissing()
            passwordPrompt.open()
        }
    }

    header: ColumnLayout {
        id: headerLayout
        visible: !window.pageFullScreen
        spacing: 0

        Rectangle {
            id: tabStrip
            Layout.fillWidth: true
            implicitHeight: 46
            color: accentSurfaceWindow

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 8
                spacing: 6

                RowLayout {
                    id: brandRow
                    spacing: 8
                    Layout.rightMargin: 6
                    Image {
                        source: Qt.resolvedUrl("../assets/reyos-browser-logo.png")
                        sourceSize.width: 24
                        sourceSize.height: 24
                        Layout.preferredWidth: 24
                        Layout.preferredHeight: 24
                        mipmap: true
                    }
                    Label {
                        visible: window.width >= 1000
                        text: "Reyva"
                        color: "#FFF3E6"
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                    }
                }

                TabBar {
                    id: tabBar
                    // With tabs on the side this strip is hidden, but it still
                    // holds which tab is selected (tabBar.currentIndex).
                    visible: !window.verticalTabs
                    currentIndex: 0
                    spacing: 4
                    Layout.preferredHeight: 38
                    Layout.alignment: Qt.AlignBottom
                    Layout.preferredWidth: tabs.count * (window.tabWidth + spacing)
                    Layout.maximumWidth: tabStrip.width - brandRow.width - newTabButton.width - tabSearchButton.width - 54
                    onCurrentIndexChanged: {
                        address.focus = false
                        Qt.callLater(window.syncCurrentSite)
                    }
                    background: Item {}

                    Repeater {
                        model: tabs
                        delegate: TabButton {
                            id: tabButton
                            required property int index
                            required property string pageTitle
                            required property bool keepAlive
                            readonly property bool isCurrent: index === tabBar.currentIndex
                            readonly property var view: pages.itemAt(index)
                            readonly property int lifecycle: view ? view.lifecycleState : WebEngineView.LifecycleState.Active
                            width: window.tabWidth
                            height: 38
                            text: pageTitle
                            focusPolicy: Qt.NoFocus
                            onClicked: tabBar.currentIndex = index
                            ToolTip.visible: hovered && pageTitle.length > 18
                            ToolTip.delay: 700
                            ToolTip.text: pageTitle

                            background: Rectangle {
                                radius: 9
                                color: tabButton.isCurrent ? accentSurfaceToolbar : (tabButton.hovered ? accentSurfaceBase : "transparent")
                                border.width: tabButton.isCurrent ? 1 : 0
                                border.color: Qt.rgba(accentColor.r, accentColor.g, accentColor.b, 0.5)
                                Rectangle {
                                    visible: tabButton.isCurrent
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    anchors.leftMargin: 10
                                    anchors.rightMargin: 10
                                    height: 2
                                    radius: 1
                                    color: accentColor
                                }
                            }
                            contentItem: RowLayout {
                                spacing: 6
                                Item {
                                    Layout.leftMargin: 4
                                    Layout.preferredWidth: 16
                                    Layout.preferredHeight: 16
                                    Image {
                                        id: tabFavicon
                                        anchors.fill: parent
                                        source: tabButton.view && !window.isHomeUrl(tabButton.view.url.toString()) ? tabButton.view.icon : ""
                                        sourceSize.width: 16
                                        sourceSize.height: 16
                                        visible: status === Image.Ready
                                    }
                                    Image {
                                        anchors.fill: parent
                                        visible: tabFavicon.status !== Image.Ready
                                        source: tabButton.view && window.isHomeUrl(tabButton.view.url.toString()) ? Qt.resolvedUrl("../assets/reyos-browser-logo.png") : Qt.resolvedUrl("../icons/reyos-globe.svg")
                                        sourceSize.width: 16
                                        sourceSize.height: 16
                                        mipmap: true
                                        opacity: 0.85
                                    }
                                }
                                Label {
                                    text: tabButton.pageTitle
                                    color: tabButton.isCurrent ? "#FFF3E6" : "#C9B6A3"
                                    font.pixelSize: 13
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Label {
                                    visible: text.length > 0
                                    text: tabButton.lifecycle === WebEngineView.LifecycleState.Discarded ? "◌" : (tabButton.lifecycle === WebEngineView.LifecycleState.Frozen ? "❄" : "")
                                    color: "#F4D5A8"
                                    font.pixelSize: 15
                                    ToolTip.visible: tabStateHover.hovered
                                    ToolTip.text: tabButton.lifecycle === WebEngineView.LifecycleState.Discarded ? "Unloaded to save memory — reloads when selected" : "Paused to save memory"
                                    HoverHandler { id: tabStateHover }
                                }
                                ToolButton {
                                    id: keepAliveButton
                                    visible: tabButton.keepAlive || tabButton.hovered || hovered
                                    focusPolicy: Qt.NoFocus
                                    icon.source: Qt.resolvedUrl("../icons/reyos-pin.svg")
                                    icon.width: 14
                                    icon.height: 14
                                    icon.color: tabButton.keepAlive ? accentGlow : "#C9B6A3"
                                    implicitWidth: 22
                                    implicitHeight: 22
                                    padding: 0
                                    background: Rectangle {
                                        color: keepAliveButton.hovered ? accentHoverStrong : (tabButton.keepAlive ? accentSurfaceHover : "transparent")
                                        radius: 6
                                    }
                                    onClicked: tabs.setProperty(tabButton.index, "keepAlive", !tabButton.keepAlive)
                                    ToolTip.visible: hovered
                                    ToolTip.text: tabButton.keepAlive ? "Keep running: On — stays active in the background" : "Keep this tab running in the background (e.g. music or video)"
                                    Accessible.name: "Keep tab running in background"
                                }
                                ToolButton {
                                    id: tabCloseButton
                                    focusPolicy: Qt.NoFocus
                                    icon.source: Qt.resolvedUrl("../icons/reyos-close.svg")
                                    icon.width: 12
                                    icon.height: 12
                                    icon.color: tabButton.isCurrent || tabCloseButton.hovered ? "#FFF3E6" : "#C9B6A3"
                                    implicitWidth: 22
                                    implicitHeight: 22
                                    padding: 0
                                    background: Rectangle { radius: 6; color: tabCloseButton.hovered ? accentHoverStrong : "transparent" }
                                    onClicked: window.closeTab(tabButton.index)
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700
                                    ToolTip.text: "Close tab (Ctrl+W)"
                                    Accessible.name: "Close tab"
                                }
                            }
                        }
                    }
                }

                IconButton {
                    id: sideTabsToggle
                    visible: window.verticalTabs
                    iconSource: Qt.resolvedUrl("../icons/reyos-sidebar.svg")
                    iconSize: 17
                    implicitWidth: 34
                    implicitHeight: 34
                    hoverColor: accentSurfaceHover
                    active: !window.sideTabsCollapsed
                    tip: window.sideTabsCollapsed ? "Show tab names" : "Fold the tab list to icons"
                    onClicked: browserBackend.setSideTabsCollapsed(!window.sideTabsCollapsed)
                }

                IconButton {
                    id: newTabButton
                    iconSource: Qt.resolvedUrl("../icons/reyos-plus.svg")
                    iconSize: 18
                    implicitWidth: 34
                    implicitHeight: 34
                    hoverColor: accentSurfaceHover
                    tip: "New tab (Ctrl+T)"
                    onClicked: window.addTab()
                }

                IconButton {
                    id: tabSearchButton
                    iconSource: Qt.resolvedUrl("../icons/reyos-search.svg")
                    iconSize: 16
                    implicitWidth: 34
                    implicitHeight: 34
                    hoverColor: accentSurfaceHover
                    active: tabSearch.visible
                    tip: "Search your open tabs (Ctrl+Shift+A)"
                    onClicked: tabSearch.visible ? tabSearch.close() : tabSearch.open()
                }

                Item { Layout.fillWidth: true }
            }
        }

        ToolBar {
            id: navBar
            Layout.fillWidth: true
            implicitHeight: 54
            leftPadding: 10
            rightPadding: 10
            background: Rectangle {
                color: accentSurfaceToolbar
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: accentSurfaceBase }
            }
            contentItem: RowLayout {
                spacing: 4

                IconButton {
                    id: backButton
                    iconSource: Qt.resolvedUrl("../icons/reyos-back.svg")
                    hoverColor: accentSurfaceHover
                    enabled: currentView && currentView.canGoBack
                    tip: "Back"
                    onClicked: currentView.goBack()
                }
                IconButton {
                    id: forwardButton
                    iconSource: Qt.resolvedUrl("../icons/reyos-forward.svg")
                    hoverColor: accentSurfaceHover
                    enabled: currentView && currentView.canGoForward
                    tip: "Forward"
                    onClicked: currentView.goForward()
                }
                IconButton {
                    id: reloadButton
                    iconSource: Qt.resolvedUrl("../icons/reyos-refresh.svg")
                    iconSize: 19
                    hoverColor: accentSurfaceHover
                    tint: "#FFF3E6"
                    tip: currentView && currentView.loading ? "Stop" : "Reload (Ctrl+R)"
                    onClicked: currentView.loading ? currentView.stop() : currentView.reload()
                }

                Rectangle {
                    id: addressFrame
                    Layout.fillWidth: true
                    Layout.minimumWidth: 240
                    Layout.leftMargin: 6
                    Layout.rightMargin: 6
                    implicitHeight: 40
                    radius: 12
                    color: accentSurfaceWindow
                    border.width: address.activeFocus ? 2 : 1
                    border.color: address.activeFocus ? accentColor : Qt.rgba(accentColor.r, accentColor.g, accentColor.b, 0.45)

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 6
                        anchors.rightMargin: 10
                        spacing: 4

                        IconButton {
                            id: siteInfoButton
                            implicitWidth: 30
                            implicitHeight: 30
                            iconSize: 17
                            hoverColor: accentSurfaceHover
                            iconSource: window.currentIsHome ? Qt.resolvedUrl("../icons/reyos-search.svg")
                                       : (window.currentIsHttps ? Qt.resolvedUrl("../icons/reyos-lock.svg") : Qt.resolvedUrl("../icons/reyos-warning.svg"))
                            tint: window.currentIsHome || window.currentIsHttps ? "#D7C1AA" : accentGlow
                            enabled: !window.currentIsHome
                            opacity: 1.0
                            tip: window.currentIsHttps ? "Connection is secure — site safety" : "Connection is not secure — site safety"
                            onClicked: siteSafetyDialog.open()
                        }
                        TextField {
                            id: address
                            Layout.fillWidth: true
                            // Steady cursor: a blinking one redraws the whole window twice a second.
                            cursorDelegate: Rectangle { width: 2; color: "#F0A96A"; visible: address.cursorVisible }
                            background: null
                            color: "#FFF3E6"
                            font.pixelSize: 14
                            placeholderText: "Search privately or enter an address"
                            placeholderTextColor: "#9F8873"
                            selectByMouse: true
                            Component.onCompleted: text = window.addressLabel()
                            onAccepted: window.openAddress(text)
                            onActiveFocusChanged: if (activeFocus) Qt.callLater(selectAll)
                            Keys.onEscapePressed: {
                                text = window.addressLabel()
                                focus = false
                            }
                            Accessible.name: "Address and search bar"
                        }
                        IconButton {
                            id: installAppButton
                            // Install this site as an app, from the end of the address bar.
                            visible: browserBackend.webAppsSupported && !window.currentIsHome && currentView
                                     && /^https?:/.test(String(currentView.url)) && !address.activeFocus
                            implicitWidth: 30
                            implicitHeight: 30
                            iconSize: 17
                            hoverColor: accentSurfaceHover
                            iconSource: Qt.resolvedUrl("../icons/reyos-webapp.svg")
                            tint: "#D7C1AA"
                            tip: "Install this site as an app"
                            onClicked: window.installCurrentAsApp()
                        }
                    }
                }

                IconButton {
                    id: bookmarkButton
                    readonly property bool marked: {
                        browserBackend.bookmarksVersion
                        return currentView ? browserBackend.isBookmarked(currentView.url.toString()) : false
                    }
                    iconSource: marked ? Qt.resolvedUrl("../icons/reyos-star-filled.svg") : Qt.resolvedUrl("../icons/reyos-star.svg")
                    tint: marked ? accentColor : "#FFF3E6"
                    hoverColor: accentSurfaceHover
                    enabled: !window.currentIsHome
                    tip: marked ? "Remove bookmark" : "Bookmark this page"
                    onClicked: window.toggleBookmark()
                }
                IconButton {
                    id: shieldsButton
                    iconSource: Qt.resolvedUrl("../icons/reyos-shields.svg")
                    iconSize: 22
                    hoverColor: accentSurfaceHover
                    opacity: browserBackend.shieldsEnabled && browserBackend.currentSiteShieldsEnabled ? 1.0 : 0.5
                    active: siteSafetyDialog.visible
                    tip: browserBackend.shieldsEnabled ? "ReyOS Shields — " + browserBackend.blockedRequestCount + " blocked this session" : "ReyOS Shields are off"
                    onClicked: siteSafetyDialog.visible ? siteSafetyDialog.close() : siteSafetyDialog.open()
                }
                IconButton {
                    id: webAppsButton
                    visible: browserBackend.webAppsSupported
                    iconSource: Qt.resolvedUrl("../icons/reyos-webapp.svg")
                    hoverColor: accentSurfaceHover
                    active: webAppsPopup.visible
                    tip: "Your web apps"
                    onClicked: webAppsPopup.visible ? webAppsPopup.close() : webAppsPopup.open()
                }
                IconButton {
                    id: downloadsButton
                    visible: !window.compactToolbar || window.activeDownloadCount > 0
                    iconSource: Qt.resolvedUrl("../icons/reyos-download.svg")
                    hoverColor: accentSurfaceHover
                    tint: window.activeDownloadCount > 0 ? accentGlow : "#FFF3E6"
                    badge: window.activeDownloadCount > 0
                    badgeColor: accentColor
                    active: downloadsDialog.visible
                    tip: window.activeDownloadCount > 0 ? window.activeDownloadCount + " download" + (window.activeDownloadCount > 1 ? "s" : "") + " in progress" : "Downloads"
                    onClicked: downloadsDialog.visible ? downloadsDialog.close() : downloadsDialog.open()
                }
                IconButton {
                    id: browserMenuButton
                    iconSource: Qt.resolvedUrl("../icons/reyos-menu.svg")
                    hoverColor: accentSurfaceHover
                    active: browserMenu.visible
                    tip: "Menu"
                    onClicked: browserMenu.visible ? browserMenu.close() : browserMenu.open()
                }
            }
        }

        Rectangle {
            id: bookmarksBarContainer
            Layout.fillWidth: true
            implicitHeight: visible ? 42 : 0
            visible: browserBackend.bookmarks.length > 0
            color: accentSurfaceToolbar
            border.color: accentBorder
            border.width: 0

            property var groupedBar: {
                browserBackend.bookmarksVersion
                var groups = {}
                var order = []
                var list = browserBackend.bookmarks
                for (var i = 0; i < list.length; i++) {
                    var item = list[i]
                    var folder = item.folder || ""
                    var topFolder = folder.length ? folder.split("/")[0] : ""
                    if (!(topFolder in groups)) {
                        groups[topFolder] = []
                        order.push(topFolder)
                    }
                    groups[topFolder].push(item)
                }
                var result = []
                for (var j = 0; j < order.length; j++) {
                    result.push({ folder: order[j], items: groups[order[j]] })
                }
                return result
            }

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                anchors.topMargin: 5
                anchors.bottomMargin: 5
                spacing: 4

                ScrollView {
                    id: bookmarksBarScroll
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    ScrollBar.vertical.policy: ScrollBar.AlwaysOff
                    ScrollBar.horizontal.policy: ScrollBar.AsNeeded
                    contentWidth: bookmarksBarRow.implicitWidth
                    contentHeight: bookmarksBarRow.implicitHeight

                    Row {
                        id: bookmarksBarRow
                        spacing: 6

                        Repeater {
                            model: bookmarksBarContainer.groupedBar
                        delegate: Row {
                            required property var modelData
                            spacing: 6

                            Repeater {
                                model: modelData.folder.length === 0 ? modelData.items : []
                                delegate: Button {
                                    required property var modelData
                                    implicitHeight: 28
                                    implicitWidth: Math.min(220, bookmarkLabel.implicitWidth + 22)
                                    padding: 0
                                    background: Rectangle {
                                        color: parent.hovered ? accentSurfaceHover : accentSurfaceRaised
                                        border.color: accentBorder
                                        border.width: 1
                                        radius: 7
                                    }
                                    contentItem: Label {
                                        id: bookmarkLabel
                                        text: modelData.title && modelData.title.length ? modelData.title : modelData.url
                                        color: "#FFF3E6"
                                        leftPadding: 11
                                        rightPadding: 11
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                    }
                                    onClicked: window.openBookmarkUrl(modelData.url)
                                    ToolTip.visible: hovered
                                    ToolTip.text: modelData.url
                                }
                            }

                            Button {
                                id: folderChip
                                visible: modelData.folder.length > 0
                                implicitHeight: 28
                                padding: 0
                                background: Rectangle {
                                    color: folderChip.hovered || folderPopup.visible ? accentSurfaceHover : accentSurfaceRaised
                                    border.color: accentBorder
                                    border.width: 1
                                    radius: 7
                                }
                                contentItem: RowLayout {
                                    spacing: 4
                                    Label {
                                        text: modelData.folder
                                        color: "#FFF3E6"
                                        leftPadding: 11
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                    }
                                    Label {
                                        text: "▾"
                                        color: "#D7C1AA"
                                        rightPadding: 10
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                }
                                onClicked: folderPopup.visible ? folderPopup.close() : folderPopup.open()

                                // A folder's bookmarks: header with the folder name and
                                // count, rows like the Bookmarks window (letter tile,
                                // title, site), then Open all / Manage.
                                Popup {
                                    id: folderPopup
                                    y: folderChip.height + 6
                                    // Keep it inside the window for folders near the right edge
                                    // (worked out on open: mapToItem isn't a live binding).
                                    onAboutToShow: x = Math.min(0, window.width - folderChip.mapToItem(null, 0, 0).x - width - 8)
                                    width: 320
                                    height: Math.min(460, modelData.items.length * 50 + 108)
                                    padding: 0
                                    modal: false
                                    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
                                    background: Rectangle {
                                        color: accentSurfaceRaised
                                        border.color: accentBorder
                                        border.width: 1
                                        radius: 12
                                    }
                                    contentItem: ColumnLayout {
                                        spacing: 0
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Layout.preferredHeight: 46
                                            Layout.leftMargin: 14
                                            Layout.rightMargin: 14
                                            spacing: 8
                                            Label { text: modelData.folder; color: "#FFF3E6"; font.bold: true; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
                                            Label { text: modelData.items.length + (modelData.items.length === 1 ? " bookmark" : " bookmarks"); color: "#D7C1AA"; font.pixelSize: 12 }
                                        }
                                        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
                                        ScrollView {
                                            Layout.fillWidth: true
                                            Layout.fillHeight: true
                                            clip: true
                                            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                                            contentWidth: availableWidth
                                            ColumnLayout {
                                                width: parent.width
                                                spacing: 0
                                                Item { implicitHeight: 4 }
                                                Repeater {
                                                    model: modelData.items
                                                    delegate: Rectangle {
                                                        id: folderItem
                                                        required property var modelData
                                                        readonly property string host: (folderItem.modelData.url.match(/^[a-z]+:\/\/(?:www\.)?([^\/?#]+)/i) || ["", folderItem.modelData.url])[1]
                                                        readonly property string subfolder: {
                                                            var folder = folderItem.modelData.folder || ""
                                                            var slash = folder.indexOf("/")
                                                            return slash >= 0 ? folder.slice(slash + 1) : ""
                                                        }
                                                        Layout.fillWidth: true
                                                        Layout.leftMargin: 6
                                                        Layout.rightMargin: 6
                                                        implicitHeight: 50
                                                        radius: 8
                                                        color: folderItemMouse.containsMouse ? accentSurfaceHover : "transparent"
                                                        MouseArea {
                                                            id: folderItemMouse
                                                            anchors.fill: parent
                                                            hoverEnabled: true
                                                            cursorShape: Qt.PointingHandCursor
                                                            onClicked: {
                                                                window.openBookmarkUrl(folderItem.modelData.url)
                                                                folderPopup.close()
                                                            }
                                                        }
                                                        RowLayout {
                                                            anchors.fill: parent
                                                            anchors.leftMargin: 8
                                                            anchors.rightMargin: 8
                                                            spacing: 10
                                                            Rectangle {
                                                                Layout.preferredWidth: 30
                                                                Layout.preferredHeight: 30
                                                                radius: 8
                                                                color: accentSurfaceBase
                                                                border.color: accentBorder
                                                                Label { anchors.centerIn: parent; text: (folderItem.host || "?").charAt(0).toUpperCase(); color: accentGlow; font.bold: true; font.pixelSize: 13 }
                                                            }
                                                            ColumnLayout {
                                                                Layout.fillWidth: true
                                                                spacing: 1
                                                                Label {
                                                                    text: folderItem.modelData.title && folderItem.modelData.title.length ? folderItem.modelData.title : folderItem.modelData.url
                                                                    color: "#FFF3E6"; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true
                                                                }
                                                                Label {
                                                                    text: folderItem.host + (folderItem.subfolder.length ? "  ·  " + folderItem.subfolder : "")
                                                                    color: "#D7C1AA"; font.pixelSize: 11; elide: Text.ElideRight; Layout.fillWidth: true
                                                                }
                                                            }
                                                        }
                                                    }
                                                }
                                                Item { implicitHeight: 4 }
                                            }
                                        }
                                        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Layout.preferredHeight: 44
                                            Layout.leftMargin: 6
                                            Layout.rightMargin: 6
                                            spacing: 4
                                            ToolButton {
                                                implicitHeight: 32
                                                onClicked: {
                                                    for (var i = 0; i < modelData.items.length; i++) window.openInNewTab(modelData.items[i].url)
                                                    folderPopup.close()
                                                }
                                                contentItem: Text { text: "Open all in tabs"; color: "#FFF3E6"; font.pixelSize: 12; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
                                                background: Rectangle { radius: 7; color: parent.hovered ? accentSurfaceHover : "transparent" }
                                            }
                                            Item { Layout.fillWidth: true }
                                            ToolButton {
                                                implicitHeight: 32
                                                onClicked: { folderPopup.close(); bookmarksDialog.open() }
                                                contentItem: Text { text: "Manage…"; color: "#D7C1AA"; font.pixelSize: 12; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
                                                background: Rectangle { radius: 7; color: parent.hovered ? accentSurfaceHover : "transparent" }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                }

                Button {
                    id: bookmarksOverflowButton
                    visible: bookmarksBarRow.implicitWidth > bookmarksBarScroll.width
                    implicitHeight: 28
                    implicitWidth: 32
                    padding: 0
                    background: Rectangle {
                        color: bookmarksOverflowButton.hovered ? accentSurfaceHover : accentSurfaceRaised
                        border.color: accentBorder
                        border.width: 1
                        radius: 7
                    }
                    contentItem: Label {
                        text: "»"
                        color: "#FFF3E6"
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        font.pixelSize: 16
                    }
                    onClicked: bookmarksDialog.open()
                    ToolTip.visible: hovered
                    ToolTip.text: "Show all bookmarks"
                }
            }
        }
    }

    Popup {
        id: passwordPrompt
        parent: window.contentItem
        property string origin: ""
        property string username: ""
        property string password: ""
        property bool walletMissing: false
        x: Math.max(12, window.contentItem.width - width - 16)
        y: headerLayout.height + 14
        width: Math.min(410, window.width - 24)
        padding: 14
        modal: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onClosed: {
            passwordPrompt.password = ""
            passwordPrompt.username = ""
            passwordPrompt.origin = ""
        }
        background: Rectangle {
            color: accentSurfaceRaised
            border.color: accentBorder
            border.width: 1
            radius: 12
        }
        contentItem: ColumnLayout {
            spacing: 10
            Label {
                text: "Save password for " + passwordPrompt.origin + "?"
                color: "#FFF3E6"
                font.bold: true
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Label {
                text: "Username: " + passwordPrompt.username
                color: "#D7C1AA"
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            WalletSetupNote { visible: passwordPrompt.walletMissing; Layout.fillWidth: true }
            RowLayout {
                visible: passwordPrompt.walletMissing
                Layout.fillWidth: true
                ThemedButton { text: "Open KWalletManager"; visible: !browserBackend.sandboxed; onClicked: browserBackend.openSystemPasswordManager() }
                Item { Layout.fillWidth: true }
                ThemedButton { text: "OK"; onClicked: passwordPrompt.close() }
            }
            RowLayout {
                visible: !passwordPrompt.walletMissing
                Layout.fillWidth: true
                Button {
                    text: "Save"
                    onClicked: {
                        browserBackend.savePassword(passwordPrompt.origin, passwordPrompt.username, passwordPrompt.password)
                        passwordPrompt.close()
                    }
                }
                Button {
                    text: "Never for this site"
                    onClicked: {
                        browserBackend.blockPasswordSaveForOrigin(passwordPrompt.origin)
                        passwordPrompt.close()
                    }
                }
                Item { Layout.fillWidth: true }
                Button {
                    text: "Not now"
                    onClicked: passwordPrompt.close()
                }
            }
        }
    }

    // Bookmarks: header with a count and ✕, a search box, then one card per
    // folder. A row opens the page; ✕ on the row removes the bookmark.
    Dialog {
        id: bookmarksDialog
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        parent: Overlay.overlay
        width: Math.min(560, window.width - 48)
        height: Math.min(640, window.height - 72)
        anchors.centerIn: parent
        padding: 0
        property string importMessage: ""
        onOpened: bookmarkSearch.text = ""
        property var groupedBookmarks: {
            browserBackend.bookmarksVersion
            var groups = {}
            var order = []
            var list = browserBackend.bookmarks
            var q = bookmarkSearch.text.toLowerCase()
            for (var i = 0; i < list.length; i++) {
                var item = list[i]
                if (q.length > 0 && (item.title + " " + item.url + " " + (item.folder || "")).toLowerCase().indexOf(q) < 0) continue
                var folder = item.folder || ""
                if (!(folder in groups)) {
                    groups[folder] = []
                    order.push(folder)
                }
                groups[folder].push(item)
            }
            order.sort(function (a, b) { return a.length === 0 ? -1 : b.length === 0 ? 1 : a.localeCompare(b) })
            var result = []
            for (var j = 0; j < order.length; j++) {
                result.push({ folder: order[j], items: groups[order[j]] })
            }
            return result
        }
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        Connections {
            target: browserBackend
            function onBookmarkImportFinished(count, message) {
                bookmarksDialog.importMessage = message
            }
        }
        header: Item {
            implicitHeight: 118
            ColumnLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 12
                anchors.topMargin: 12
                anchors.bottomMargin: 12
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Label { text: "Bookmarks"; font.bold: true; font.pixelSize: 19; color: "#FFF3E6"; Layout.fillWidth: true }
                        Label {
                            text: browserBackend.bookmarks.length === 1 ? "1 bookmark" : browserBackend.bookmarks.length + " bookmarks"
                            color: "#D7C1AA"; font.pixelSize: 12
                        }
                    }
                    ToolButton {
                        Layout.alignment: Qt.AlignTop
                        implicitWidth: 34
                        implicitHeight: 34
                        onClicked: bookmarksDialog.close()
                        contentItem: Text { text: "✕"; color: "#FFF3E6"; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        background: Rectangle { radius: 17; color: parent.hovered ? accentSurfaceHover : "transparent" }
                    }
                }
                TextField {
                    id: bookmarkSearch
                    Layout.fillWidth: true
                    Layout.rightMargin: 8
                    placeholderText: "Search bookmarks"
                    placeholderTextColor: "#9F8873"
                    color: "#FFF3E6"
                    leftPadding: 12
                    background: Rectangle { implicitHeight: 34; radius: 8; color: accentSurfaceBase; border.color: bookmarkSearch.activeFocus ? accentColor : accentBorder }
                }
            }
            Rectangle { anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right; height: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
        }
        footer: Item {
            implicitHeight: 58
            Rectangle { anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right; height: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 20
                spacing: 10
                ThemedButton { text: "Import…"; onClicked: browserBackend.chooseBookmarkImport()
                    ToolTip.visible: hovered; ToolTip.text: "Import an HTML bookmarks file exported from another browser" }
                Label {
                    Layout.fillWidth: true
                    text: bookmarksDialog.importMessage
                    color: "#9AD8AE"
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                ThemedButton { text: "Delete all…"; visible: browserBackend.bookmarks.length > 0; onClicked: resetBookmarksConfirmDialog.open() }
            }
        }
        contentItem: Item {
            ColumnLayout {
                anchors.centerIn: parent
                width: parent.width - 60
                visible: bookmarksDialog.groupedBookmarks.length === 0
                spacing: 6
                Label {
                    text: browserBackend.bookmarks.length === 0 ? "No bookmarks yet" : "No bookmarks match"
                    color: "#FFF3E6"; font.pixelSize: 14; Layout.alignment: Qt.AlignHCenter
                }
                Label {
                    visible: browserBackend.bookmarks.length === 0
                    text: "Press the star beside the address bar to save a page, or Import… bookmarks from another browser."
                    color: "#D7C1AA"; font.pixelSize: 12; wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true
                }
            }
            ScrollView {
                anchors.fill: parent
                anchors.margins: 14
                visible: bookmarksDialog.groupedBookmarks.length > 0
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                contentWidth: availableWidth

                ColumnLayout {
                    width: parent.width
                    spacing: 14
                    Repeater {
                        model: bookmarksDialog.groupedBookmarks
                        delegate: ColumnLayout {
                            id: folderGroup
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 6
                            Label {
                                text: (folderGroup.modelData.folder.length > 0 ? folderGroup.modelData.folder : "Bookmarks").toUpperCase()
                                      + "  ·  " + folderGroup.modelData.items.length
                                font.pixelSize: 11
                                font.bold: true
                                font.letterSpacing: 1
                                color: "#D7C1AA"
                                Layout.leftMargin: 4
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                implicitHeight: folderRows.implicitHeight + 8
                                radius: 10
                                color: accentSurfaceBase
                                border.color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6)
                                ColumnLayout {
                                    id: folderRows
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.margins: 4
                                    spacing: 0
                                    Repeater {
                                        model: folderGroup.modelData.items
                                        delegate: Rectangle {
                                            id: bookmarkEntry
                                            required property var modelData
                                            required property int index
                                            readonly property string host: (bookmarkEntry.modelData.url.match(/^[a-z]+:\/\/(?:www\.)?([^\/?#]+)/i) || ["", bookmarkEntry.modelData.url])[1]
                                            Layout.fillWidth: true
                                            implicitHeight: 54
                                            radius: 8
                                            color: rowMouse.containsMouse ? accentSurfaceHover : "transparent"
                                            Rectangle {
                                                visible: bookmarkEntry.index > 0 && !rowMouse.containsMouse
                                                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                                                anchors.leftMargin: 12; anchors.rightMargin: 12
                                                height: 1
                                                color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.35)
                                            }
                                            MouseArea {
                                                id: rowMouse
                                                anchors.fill: parent
                                                hoverEnabled: true
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: {
                                                    window.openHistoryPage(bookmarkEntry.modelData.url)
                                                    bookmarksDialog.close()
                                                }
                                            }
                                            RowLayout {
                                                anchors.fill: parent
                                                anchors.leftMargin: 10
                                                anchors.rightMargin: 8
                                                spacing: 12
                                                // First letter of the site, in place of a favicon.
                                                Rectangle {
                                                    Layout.preferredWidth: 32
                                                    Layout.preferredHeight: 32
                                                    radius: 8
                                                    color: accentSurfaceHover
                                                    border.color: accentBorder
                                                    Label { anchors.centerIn: parent; text: (bookmarkEntry.host || "?").charAt(0).toUpperCase(); color: accentGlow; font.bold: true; font.pixelSize: 14 }
                                                }
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 1
                                                    Label { text: bookmarkEntry.modelData.title; color: "#FFF3E6"; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
                                                    Label { text: bookmarkEntry.host; color: "#D7C1AA"; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
                                                }
                                                ToolButton {
                                                    implicitWidth: 30
                                                    implicitHeight: 30
                                                    opacity: rowMouse.containsMouse || hovered ? 1 : 0.35
                                                    onClicked: browserBackend.removeBookmark(bookmarkEntry.modelData.url)
                                                    contentItem: Text { text: "✕"; color: "#FFF3E6"; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                                    background: Rectangle { radius: 15; color: parent.hovered ? "#5A2E24" : "transparent" }
                                                    ToolTip.visible: hovered
                                                    ToolTip.text: "Remove bookmark"
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Dialog {
        id: resetBookmarksConfirmDialog
        title: "Delete all bookmarks?"
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        width: 360
        anchors.centerIn: parent
        padding: 18
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 12 }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: "Every saved bookmark is deleted. This can't be undone."
                color: "#D7C1AA"
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                Button { text: "Cancel"; onClicked: resetBookmarksConfirmDialog.close() }
                Button {
                    text: "Delete all"
                    onClicked: {
                        browserBackend.resetBookmarks()
                        resetBookmarksConfirmDialog.close()
                    }
                }
            }
        }
    }

    // Saved passwords: same look as Bookmarks. One card per site, a row per
    // account with Show, Copy and Delete; search by site or user name.
    Dialog {
        id: passwordsDialog
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        parent: Overlay.overlay
        width: Math.min(560, window.width - 48)
        height: Math.min(600, window.height - 72)
        anchors.centerIn: parent
        padding: 0
        property var originsModel: []
        property var entries: []
        property string importMessage: ""
        property string walletState: "unavailable"
        readonly property bool walletMissing: walletState === "missing"
        function refresh() {
            walletState = browserBackend.passwordWalletState()
            originsModel = walletState === "unlocked" ? browserBackend.passwordOrigins : []
            var list = []
            for (var i = 0; i < originsModel.length; i++) {
                var accounts = browserBackend.getPasswordsForOrigin(originsModel[i])
                for (var j = 0; j < accounts.length; j++)
                    list.push({ origin: accounts[j].origin, username: accounts[j].username })
            }
            entries = list
        }
        // Sites with their accounts, filtered by the search box.
        readonly property var groups: {
            var q = passwordSearch.text.toLowerCase()
            var by = {}
            var order = []
            for (var i = 0; i < entries.length; i++) {
                var e = entries[i]
                if (q.length > 0 && (e.origin + " " + e.username).toLowerCase().indexOf(q) < 0) continue
                if (!(e.origin in by)) { by[e.origin] = []; order.push(e.origin) }
                by[e.origin].push(e)
            }
            // By site name, ignoring https:// and www.
            var bare = function (o) { return o.replace(/^[a-z]+:\/\/(www\.)?/i, "").toLowerCase() }
            order.sort(function (a, b) { return bare(a).localeCompare(bare(b)) })
            return order.map(function (o) { return { origin: o, accounts: by[o] } })
        }
        onOpened: {
            refresh()
            importMessage = ""
            passwordSearch.text = ""
        }
        onClosed: {
            originsModel = []
            entries = []
            importMessage = ""
        }
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        Connections {
            target: browserBackend
            function onPasswordsChanged() {
                if (passwordsDialog.visible) passwordsDialog.refresh()
            }
            function onPasswordImportFinished(imported, message) {
                if (passwordsDialog.visible) passwordsDialog.refresh()
                // With no wallet the note in the window already says why;
                // the one-line footer would only cut it off.
                passwordsDialog.importMessage = passwordsDialog.walletMissing ? "" : message
            }
        }
        header: Item {
            implicitHeight: 118
            ColumnLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 12
                anchors.topMargin: 12
                anchors.bottomMargin: 12
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Label { text: "Passwords"; font.bold: true; font.pixelSize: 19; color: "#FFF3E6"; Layout.fillWidth: true }
                        Label {
                            text: passwordsDialog.walletState === "unlocked"
                                  ? (passwordsDialog.entries.length === 1 ? "1 saved password" : passwordsDialog.entries.length + " saved passwords") + " · kept in your system wallet"
                                  : "Saved passwords are unavailable until the wallet is ready"
                            color: "#D7C1AA"; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true
                        }
                    }
                    ToolButton {
                        Layout.alignment: Qt.AlignTop
                        implicitWidth: 34
                        implicitHeight: 34
                        onClicked: passwordsDialog.close()
                        contentItem: Text { text: "✕"; color: "#FFF3E6"; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        background: Rectangle { radius: 17; color: parent.hovered ? accentSurfaceHover : "transparent" }
                    }
                }
                TextField {
                    id: passwordSearch
                    Layout.fillWidth: true
                    Layout.rightMargin: 8
                    placeholderText: "Search sites or user names"
                    placeholderTextColor: "#9F8873"
                    color: "#FFF3E6"
                    leftPadding: 12
                    background: Rectangle { implicitHeight: 34; radius: 8; color: accentSurfaceBase; border.color: passwordSearch.activeFocus ? accentColor : accentBorder }
                }
            }
            Rectangle { anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right; height: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
        }
        footer: Item {
            implicitHeight: 58
            Rectangle { anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right; height: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 20
                spacing: 10
                ThemedButton { text: "Import…"; onClicked: browserBackend.choosePasswordImport()
                    ToolTip.visible: hovered; ToolTip.text: "Import a CSV exported from Opera, Chrome, Edge or Firefox" }
                ThemedButton { text: "Open Wallet"; visible: !browserBackend.sandboxed; onClicked: browserBackend.openSystemPasswordManager()
                    ToolTip.visible: hovered; ToolTip.text: "Open the system password manager" }
                Label {
                    Layout.fillWidth: true
                    text: passwordsDialog.importMessage
                    color: "#9AD8AE"
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                ThemedButton { text: "Delete all…"; visible: passwordsDialog.entries.length > 0; onClicked: resetPasswordsConfirmDialog.open() }
            }
        }
        contentItem: Item {
            ColumnLayout {
                anchors.centerIn: parent
                width: parent.width - 60
                visible: passwordsDialog.groups.length === 0
                spacing: 6
                Label {
                    text: passwordsDialog.walletMissing ? "KDE Wallet isn't set up yet"
                          : passwordsDialog.walletState === "locked" ? "Your password wallet is locked"
                          : passwordsDialog.walletState === "unavailable" ? "Password wallet unavailable"
                          : passwordsDialog.entries.length === 0 ? "No saved passwords yet" : "No passwords match"
                    color: "#FFF3E6"; font.pixelSize: 14; Layout.alignment: Qt.AlignHCenter
                }
                WalletSetupNote { visible: passwordsDialog.walletMissing; Layout.fillWidth: true }
                ThemedButton {
                    text: "Unlock Wallet"
                    visible: passwordsDialog.walletState === "locked" || passwordsDialog.walletState === "unavailable"
                    Layout.alignment: Qt.AlignHCenter
                    onClicked: {
                        browserBackend.unlockPasswordWallet()
                        passwordsDialog.refresh()
                    }
                }
                Label {
                    visible: passwordsDialog.entries.length === 0 && passwordsDialog.walletState === "unlocked"
                    text: "Reyva offers to save a password when you sign in to a site, and fills it in only on that same site. You can also Import… a CSV from another browser."
                    color: "#D7C1AA"; font.pixelSize: 12; wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true
                }
            }
            ScrollView {
                anchors.fill: parent
                anchors.margins: 14
                visible: passwordsDialog.groups.length > 0
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                contentWidth: availableWidth

                ColumnLayout {
                    width: parent.width
                    spacing: 14
                    Repeater {
                        model: passwordsDialog.groups
                        delegate: ColumnLayout {
                            id: siteGroup
                            required property var modelData
                            readonly property string host: (siteGroup.modelData.origin.match(/^[a-z]+:\/\/(?:www\.)?([^\/?#:]+)/i) || ["", siteGroup.modelData.origin])[1]
                            Layout.fillWidth: true
                            spacing: 6
                            Label {
                                text: siteGroup.host + "  ·  " + siteGroup.modelData.accounts.length
                                font.pixelSize: 12
                                font.bold: true
                                color: "#D7C1AA"
                                elide: Text.ElideMiddle
                                Layout.fillWidth: true
                                Layout.leftMargin: 4
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                implicitHeight: accountRows.implicitHeight + 8
                                radius: 10
                                color: accentSurfaceBase
                                border.color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6)
                                ColumnLayout {
                                    id: accountRows
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.margins: 4
                                    spacing: 0
                                    Repeater {
                                        model: siteGroup.modelData.accounts
                                        delegate: Item {
                                            id: accountRow
                                            required property var modelData
                                            required property int index
                                            property string shownPassword: ""
                                            Layout.fillWidth: true
                                            implicitHeight: 54
                                            Rectangle {
                                                visible: accountRow.index > 0
                                                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                                                anchors.leftMargin: 12; anchors.rightMargin: 12
                                                height: 1
                                                color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.35)
                                            }
                                            RowLayout {
                                                anchors.fill: parent
                                                anchors.leftMargin: 10
                                                anchors.rightMargin: 8
                                                spacing: 12
                                                Rectangle {
                                                    Layout.preferredWidth: 32
                                                    Layout.preferredHeight: 32
                                                    radius: 8
                                                    color: accentSurfaceHover
                                                    border.color: accentBorder
                                                    Label { anchors.centerIn: parent; text: (siteGroup.host || "?").charAt(0).toUpperCase(); color: accentGlow; font.bold: true; font.pixelSize: 14 }
                                                }
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 1
                                                    Label { text: accountRow.modelData.username || "(no user name)"; color: "#FFF3E6"; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
                                                    Label {
                                                        text: accountRow.shownPassword.length ? accountRow.shownPassword : "••••••••"
                                                        color: "#D7C1AA"; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true
                                                        textFormat: Text.PlainText
                                                    }
                                                }
                                                ThemedButton {
                                                    text: accountRow.shownPassword.length ? "Hide" : "Show"
                                                    onClicked: accountRow.shownPassword = accountRow.shownPassword.length ? ""
                                                        : browserBackend.savedPassword(accountRow.modelData.origin, accountRow.modelData.username)
                                                }
                                                ThemedButton {
                                                    id: copyPasswordButton
                                                    property bool copied: false
                                                    text: copied ? "Copied" : "Copy"
                                                    onClicked: {
                                                        copied = browserBackend.copySavedPassword(accountRow.modelData.origin, accountRow.modelData.username)
                                                        copiedTimer.restart()
                                                    }
                                                    Timer { id: copiedTimer; interval: 1500; onTriggered: copyPasswordButton.copied = false }
                                                }
                                                ThemedButton { text: "Delete"; onClicked: browserBackend.deletePassword(accountRow.modelData.origin, accountRow.modelData.username) }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Dialog {
        id: resetPasswordsConfirmDialog
        title: "Delete all passwords?"
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        width: 360
        anchors.centerIn: parent
        padding: 18
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 12 }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: "Every password Reyva saved is deleted from your KDE Wallet. This can't be undone."
                color: "#D7C1AA"
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                Button { text: "Cancel"; onClicked: resetPasswordsConfirmDialog.close() }
                Button {
                    text: "Delete all"
                    onClicked: {
                        browserBackend.resetPasswords()
                        resetPasswordsConfirmDialog.close()
                    }
                }
            }
        }
    }

    Dialog {
        id: siteSafetyDialog
        parent: window.contentItem
        modal: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        width: Math.min(420, window.width - 24)
        height: Math.min(implicitHeight, window.contentItem.height - 16)
        x: Math.max(12, window.contentItem.width - width - 60)
        y: 4
        padding: 20
        topPadding: 14
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        header: DialogHeader {
            title: "Privacy & Shields"
            subtitle: browserBackend.currentSite.length ? browserBackend.currentSite : "New Tab"
            onCloseClicked: siteSafetyDialog.close()
        }

        property var sitePermissions: []
        property string updateMessage: ""
        readonly property string siteOrigin: currentView && /^https?:/.test(String(currentView.url))
                                              ? String(currentView.url).replace(/^([a-z]+:\/\/[^\/?#]+).*$/i, "$1") : ""
        function refreshPermissions() {
            var list = []
            if (siteOrigin.length) {
                var all = privateProfile.listPermissionsForOrigin(siteOrigin)
                for (var i = 0; i < all.length; ++i) {
                    var state = all[i].state
                    if (state === WebEnginePermission.State.Granted || state === WebEnginePermission.State.Denied) {
                        list.push(all[i])
                    }
                }
            }
            sitePermissions = list
        }
        onAboutToShow: refreshPermissions()

        Connections {
            target: browserBackend
            function onShieldsUpdateFinished(ok, message) { siteSafetyDialog.updateMessage = message }
        }

        contentItem: Flickable {
            implicitHeight: safetyColumn.implicitHeight
            contentHeight: safetyColumn.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        ColumnLayout {
            id: safetyColumn
            width: parent.width
            spacing: 12
            Label {
                text: window.currentIsHome ? "New Tab page: nothing here is loaded from the web."
                      : (currentView && String(currentView.url).indexOf("https:") === 0 ? "Connection: Secure HTTPS" : "Connection: Not secure — this page does not use HTTPS")
                wrapMode: Text.Wrap
                color: window.currentIsHome ? "#D7C1AA" : (currentView && String(currentView.url).indexOf("https:") === 0 ? "#9AD8AE" : accentGlow)
                Layout.fillWidth: true
            }
            Rectangle { Layout.fillWidth: true; height: 1; color: accentBorder }
            Label {
                text: "ReyOS Shields: " + (!browserBackend.shieldsEnabled ? "Off everywhere"
                      : (browserBackend.currentSite.length && !browserBackend.currentSiteShieldsEnabled ? "Off for this site" : "On"))
                font.bold: true
                color: "#FFF3E6"
                Layout.fillWidth: true
            }
            Label {
                text: (browserBackend.currentSite.length ? browserBackend.currentSiteBlockedCount + " requests blocked on this site · " : "")
                      + browserBackend.blockedRequestCount + " this session"
                wrapMode: Text.Wrap
                color: "#F4D5A8"
                Layout.fillWidth: true
            }
            Label {
                text: "Shields stops pages from loading anything from " + browserBackend.shieldsDomainCount
                      + " known ad and tracker domains, and switches http:// addresses to https:// where it can. "
                      + "It can't remove ads a site serves from its own domain."
                wrapMode: Text.Wrap
                color: "#D7C1AA"
                font.pixelSize: 12
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                ThemedButton {
                    text: browserBackend.shieldsEnabled ? "Turn Shields Off" : "Turn Shields On"
                    onClicked: {
                        browserBackend.toggleShields()
                        if (currentView && !window.currentIsHome) currentView.reload()
                    }
                }
                ThemedButton {
                    visible: browserBackend.currentSite.length > 0 && browserBackend.shieldsEnabled
                    text: browserBackend.currentSiteShieldsEnabled ? "Off for this site" : "On for this site"
                    onClicked: {
                        browserBackend.toggleCurrentSiteShields()
                        // The change only applies to what loads next.
                        if (currentView) currentView.reload()
                    }
                }
            }
            Label {
                visible: browserBackend.currentSite.length > 0 && browserBackend.shieldsEnabled && browserBackend.currentSiteShieldsEnabled
                text: "Page looks broken (missing video, login, comments)? Turn Shields off for this site: the page reloads without blocking. It stays off until Reyva closes."
                wrapMode: Text.Wrap
                color: "#BBA896"
                font.pixelSize: 12
                Layout.fillWidth: true
            }
            Rectangle { Layout.fillWidth: true; height: 1; color: accentBorder }
            RowLayout {
                Layout.fillWidth: true
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Label { text: "Filter list"; color: "#FFF3E6"; font.bold: true }
                    Label {
                        text: browserBackend.shieldsDomainCount + " domains · updated " + browserBackend.shieldsLastUpdated
                        color: "#D7C1AA"; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
                    }
                    Label {
                        visible: siteSafetyDialog.updateMessage.length > 0
                        text: siteSafetyDialog.updateMessage
                        color: "#F4D5A8"; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true
                    }
                }
                ThemedButton {
                    text: browserBackend.shieldsUpdating ? "Updating…" : "Update"
                    enabled: !browserBackend.shieldsUpdating
                    onClicked: { siteSafetyDialog.updateMessage = ""; browserBackend.updateShieldsFilterList() }
                }
            }
            Rectangle { Layout.fillWidth: true; height: 1; color: accentBorder }
            Label { text: "Permissions for this site"; color: "#FFF3E6"; font.bold: true }
            Label {
                visible: siteSafetyDialog.sitePermissions.length === 0
                text: siteSafetyDialog.siteOrigin.length ? "None asked for yet. Sites always ask first; answers last until Reyva closes."
                                                          : "Open a site to see its permissions."
                wrapMode: Text.Wrap
                color: "#D7C1AA"
                font.pixelSize: 12
                Layout.fillWidth: true
            }
            Repeater {
                model: siteSafetyDialog.sitePermissions
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    Label {
                        text: window.permissionShortLabel(modelData.permissionType)
                        color: "#FFF3E6"
                        Layout.fillWidth: true
                    }
                    Label {
                        text: modelData.state === WebEnginePermission.State.Granted ? "Allowed" : "Blocked"
                        color: modelData.state === WebEnginePermission.State.Granted ? "#9AD8AE" : accentGlow
                    }
                    ThemedButton {
                        text: "Reset"
                        onClicked: {
                            modelData.reset()
                            siteSafetyDialog.refreshPermissions()
                        }
                        ToolTip.visible: hovered
                        ToolTip.text: "Forget this answer: the site has to ask again"
                    }
                }
            }
            Label {
                text: "Browsing data is in memory and clears when Reyva closes."
                wrapMode: Text.Wrap
                color: "#D7C1AA"
                font.pixelSize: 12
                Layout.fillWidth: true
            }
        }
        }
    }

    Dialog {
        id: installAppNameDialog
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        width: Math.min(440, window.width - 32)
        anchors.centerIn: parent
        padding: 20
        topPadding: 14
        property string pendingUrl: ""
        property var pendingView: null
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        header: DialogHeader {
            title: "Install as App"
            subtitle: installAppNameDialog.pendingUrl.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")
            onCloseClicked: installAppNameDialog.close()
        }
        function install() {
            var pendingTitle = installAppNameField.text.trim()
            if (!pendingTitle.length) return
            close()
            window.confirmInstallApp(installAppNameDialog.pendingView, installAppNameDialog.pendingUrl, pendingTitle)
        }
        contentItem: ColumnLayout {
            spacing: 8
            Label { text: "App name"; color: "#D7C1AA" }
            ThemedField {
                id: installAppNameField
                Layout.fillWidth: true
                placeholderText: "Name in your app launcher"
                onAccepted: installAppNameDialog.install()
            }
            Label {
                text: "It opens in its own window with its own icon, and stays signed in between launches. Your private browsing in Reyva isn't shared with it."
                color: "#9F8873"
                font.pixelSize: 12
                wrapMode: Text.Wrap
                Layout.fillWidth: true
                Layout.topMargin: 4
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 6
                Item { Layout.fillWidth: true }
                ThemedButton { text: "Cancel"; onClicked: installAppNameDialog.close() }
                ThemedButton {
                    id: installAppInstallButton
                    text: "Install"
                    enabled: installAppNameField.text.trim().length > 0
                    onClicked: installAppNameDialog.install()
                }
            }
        }
    }

    // Web Apps: the sites installed as apps, each with its icon, address
    // and Remove. Same look as Settings.
    Dialog {
        id: manageAppsDialog
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        onAboutToShow: browserBackend.refreshWebApps()
        parent: Overlay.overlay
        width: Math.min(580, window.width - 48)
        height: Math.min(Math.max(220, browserBackend.installedWebApps.length * 66 + 112), window.height - 72)
        anchors.centerIn: parent
        padding: 0
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        header: Item {
            implicitHeight: 66
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 12
                spacing: 8
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Label { text: "Web Apps"; font.bold: true; font.pixelSize: 19; color: "#FFF3E6" }
                    Label { text: "Sites you installed as apps. Each opens in its own window."; color: "#D7C1AA"; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
                }
                ToolButton {
                    implicitWidth: 34
                    implicitHeight: 34
                    onClicked: manageAppsDialog.close()
                    contentItem: Text { text: "✕"; color: "#FFF3E6"; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 17; color: parent.hovered ? accentSurfaceHover : "transparent" }
                }
            }
            Rectangle { anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right; height: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
        }
        contentItem: Item {
            ColumnLayout {
                anchors.centerIn: parent
                width: parent.width - 60
                visible: browserBackend.installedWebApps.length === 0
                spacing: 6
                Label { text: "No web apps yet"; color: "#FFF3E6"; font.pixelSize: 14; Layout.alignment: Qt.AlignHCenter }
                Label {
                    text: "On any site, open the menu and choose \"Install this site as an app\"."
                    color: "#D7C1AA"; font.pixelSize: 12; wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true
                }
            }
            ScrollView {
                anchors.fill: parent
                anchors.margins: 14
                visible: browserBackend.installedWebApps.length > 0
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                contentWidth: availableWidth

                Rectangle {
                    width: parent.width
                    implicitHeight: appRows.implicitHeight + 8
                    radius: 10
                    color: accentSurfaceBase
                    border.color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6)
                    ColumnLayout {
                        id: appRows
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 4
                        spacing: 0
                        Repeater {
                            model: browserBackend.installedWebApps
                            delegate: Item {
                                id: webAppEntry
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true
                                implicitHeight: 66
                                Rectangle {
                                    visible: webAppEntry.index > 0
                                    anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                                    anchors.leftMargin: 12; anchors.rightMargin: 12
                                    height: 1
                                    color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.45)
                                }
                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 12
                                    anchors.rightMargin: 12
                                    spacing: 12
                                    Rectangle {
                                        Layout.preferredWidth: 42
                                        Layout.preferredHeight: 42
                                        radius: 10
                                        color: accentSurfaceHover
                                        Image {
                                            anchors.centerIn: parent
                                            source: webAppEntry.modelData.iconUrl ? webAppEntry.modelData.iconUrl : Qt.resolvedUrl("../assets/reyos-browser-logo.png")
                                            sourceSize.width: 32
                                            sourceSize.height: 32
                                        }
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 2
                                        Label { text: webAppEntry.modelData.name; color: "#FFF3E6"; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
                                        Label {
                                            // Just the site: "Installed from https://www.example.com with Reyva" -> "example.com"
                                            text: webAppEntry.modelData.comment.replace(/^Installed from /, "").replace(/ with (Reyva|ReyOS Browser)$/, "")
                                                  .replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")
                                            color: "#D7C1AA"; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.fillWidth: true
                                            ToolTip.visible: siteHover.hovered && truncated
                                            ToolTip.text: text
                                            HoverHandler { id: siteHover }
                                        }
                                    }
                                    ThemedButton {
                                        text: "Open"
                                        onClicked: { manageAppsDialog.close(); browserBackend.launchInstalledWebApp(webAppEntry.modelData.id) }
                                        ToolTip.visible: hovered
                                        ToolTip.text: "Opens in its own window, signed in as before"
                                    }
                                    ThemedButton { text: "Remove"; onClicked: browserBackend.uninstallWebApp(webAppEntry.modelData.id) }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // Toolbar › Web Apps: every installed web app as a tile, one click to open
    // it in its own window.
    Popup {
        id: webAppsPopup
        parent: window.contentItem
        y: 4
        // Under its button, right edges lined up (mapToItem isn't a live binding).
        onAboutToShow: x = Math.max(8, Math.min(window.contentItem.width - width - 8,
                                                 webAppsButton.mapToItem(window.contentItem, 0, 0).x + webAppsButton.width - width))
        width: 360
        height: Math.min(webAppsColumn.implicitHeight + 24, window.contentItem.height - 16)
        padding: 12
        modal: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onOpened: browserBackend.refreshWebApps()
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        contentItem: Flickable {
            clip: true
            contentWidth: width
            contentHeight: webAppsColumn.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            ColumnLayout {
                id: webAppsColumn
                width: webAppsPopup.availableWidth
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    Label { text: "Web apps"; color: "#FFF3E6"; font.bold: true; font.pixelSize: 16; Layout.fillWidth: true }
                    Label {
                        text: browserBackend.installedWebApps.length + (browserBackend.installedWebApps.length === 1 ? " app" : " apps")
                        color: "#BBA896"; font.pixelSize: 12
                    }
                }
                Label {
                    visible: browserBackend.installedWebApps.length === 0
                    text: "No web apps yet. On a site you use often, click the app button at the end of the address bar: it gets its own window and stays signed in."
                    color: "#D7C1AA"
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
                GridLayout {
                    visible: browserBackend.installedWebApps.length > 0
                    Layout.fillWidth: true
                    columns: 4
                    rowSpacing: 6
                    columnSpacing: 6
                    Repeater {
                        model: browserBackend.installedWebApps
                        delegate: AbstractButton {
                            id: appTile
                            required property var modelData
                            // Four equal columns, whatever the names' lengths.
                            Layout.preferredWidth: Math.floor((webAppsColumn.width - 18) / 4)
                            Layout.maximumWidth: Math.floor((webAppsColumn.width - 18) / 4)
                            Layout.minimumWidth: 0
                            implicitHeight: 84
                            hoverEnabled: true
                            focusPolicy: Qt.NoFocus
                            onClicked: {
                                webAppsPopup.close()
                                browserBackend.launchInstalledWebApp(modelData.id)
                            }
                            ToolTip.visible: hovered
                            ToolTip.delay: 500
                            ToolTip.text: modelData.name + " — opens in its own window"
                            Accessible.name: "Open " + modelData.name
                            background: Rectangle { radius: 10; color: appTile.hovered ? accentSurfaceHover : "transparent" }
                            contentItem: ColumnLayout {
                                spacing: 6
                                Rectangle {
                                    Layout.alignment: Qt.AlignHCenter
                                    Layout.topMargin: 6
                                    Layout.preferredWidth: 44
                                    Layout.preferredHeight: 44
                                    radius: 12
                                    color: accentSurfaceBase
                                    border.color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.7)
                                    Image {
                                        id: appTileIcon
                                        anchors.centerIn: parent
                                        source: appTile.modelData.iconUrl || ""
                                        sourceSize.width: 32
                                        sourceSize.height: 32
                                        asynchronous: true
                                        visible: status === Image.Ready
                                    }
                                    Label {
                                        anchors.centerIn: parent
                                        visible: !appTileIcon.visible
                                        text: (appTile.modelData.name || "?").charAt(0).toUpperCase()
                                        color: accentGlow
                                        font.bold: true
                                        font.pixelSize: 18
                                    }
                                }
                                Label {
                                    text: appTile.modelData.name
                                    color: "#FFF3E6"
                                    font.pixelSize: 12
                                    elide: Text.ElideRight
                                    horizontalAlignment: Text.AlignHCenter
                                    Layout.fillWidth: true
                                    Layout.leftMargin: 4
                                    Layout.rightMargin: 4
                                }
                            }
                        }
                    }
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
                RowLayout {
                    Layout.fillWidth: true
                    ThemedButton {
                        text: "Install this site"
                        enabled: !window.currentIsHome && currentView && /^https?:/.test(String(currentView.url))
                        onClicked: { webAppsPopup.close(); window.installCurrentAsApp() }
                    }
                    Item { Layout.fillWidth: true }
                    ThemedButton { text: "Manage…"; onClicked: { webAppsPopup.close(); manageAppsDialog.open() } }
                }
            }
        }
    }

    Component {
        id: appIconGrabber
        Image {
            id: grabber
            x: -1000
            y: -1000
            width: 128
            height: 128
            fillMode: Image.PreserveAspectFit
            mipmap: true
            property string pageUrl: ""
            property string pageTitle: ""
            function finish(iconPath) {
                browserBackend.installAsApp(pageUrl, pageTitle, iconPath, "")
                destroy()
            }
            onStatusChanged: {
                if (status === Image.Error) {
                    finish("")
                    return
                }
                if (status !== Image.Ready) {
                    return
                }
                var grabbing = grabToImage(function(result) {
                    var tmpPath = StandardPaths.writableLocation(StandardPaths.TempLocation).toString().replace(/^file:\/\//, "") + "/reyos-webapp-icon-" + Date.now() + ".png"
                    grabber.finish(result.saveToFile(tmpPath) ? tmpPath : "")
                })
                if (!grabbing) {
                    finish("")
                }
            }
        }
    }

    Popup {
        id: browserMenu
        parent: window.contentItem
        x: Math.max(8, window.contentItem.width - width - 10)
        y: 4
        width: 290
        height: Math.min(window.contentItem.height - 12, menuColumn.implicitHeight + 16)
        padding: 8
        modal: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 12 }
        // The full menu is ~760 px tall: in a shorter window the rows shrink,
        // and below that it scrolls (Quit used to be cut off at the bottom).
        readonly property bool compact: window.contentItem.height < 790

        component MenuDivider: Rectangle {
            Layout.fillWidth: true
            Layout.topMargin: 4
            Layout.bottomMargin: 4
            implicitHeight: 1
            color: accentBorder
            opacity: 0.7
        }

        contentItem: Flickable {
            clip: true
            contentHeight: menuColumn.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            ColumnLayout {
                id: menuColumn
                width: parent.width
                spacing: 2

                MenuRow {

                    compact: browserMenu.compact
                    text: "New Tab"
                    iconSource: Qt.resolvedUrl("../icons/reyos-plus.svg")
                    shortcutText: "Ctrl+T"
                    hoverColor: accentSurfaceHover
                    onClicked: { browserMenu.close(); window.addTab() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Reopen Closed Tab"
                    iconSource: Qt.resolvedUrl("../icons/reyos-history.svg")
                    shortcutText: "Ctrl+Shift+T"
                    hoverColor: accentSurfaceHover
                    onClicked: { browserMenu.close(); window.reopenClosedTab() }
                }

                MenuDivider {}

                MenuRow {

                    compact: browserMenu.compact
                    text: "Bookmarks"
                    iconSource: Qt.resolvedUrl("../icons/reyos-bookmark.svg")
                    hoverColor: accentSurfaceHover
                    onClicked: { browserMenu.close(); bookmarksDialog.open() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Downloads"
                    iconSource: Qt.resolvedUrl("../icons/reyos-download.svg")
                    shortcutText: window.activeDownloadCount > 0 ? window.activeDownloadCount + " active" : ""
                    hoverColor: accentSurfaceHover
                    onClicked: { browserMenu.close(); downloadsDialog.open() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Session History"
                    iconSource: Qt.resolvedUrl("../icons/reyos-history.svg")
                    hoverColor: accentSurfaceHover
                    onClicked: { browserMenu.close(); historyDialog.open() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Passwords"
                    iconSource: Qt.resolvedUrl("../icons/reyos-password.svg")
                    hoverColor: accentSurfaceHover
                    onClicked: { browserMenu.close(); passwordsDialog.open() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Install This Site as an App"
                    visible: browserBackend.webAppsSupported
                    iconSource: Qt.resolvedUrl("../icons/reyos-webapp.svg")
                    hoverColor: accentSurfaceHover
                    enabled: !window.currentIsHome
                    onClicked: { browserMenu.close(); window.installCurrentAsApp() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Manage Web Apps"
                    visible: browserBackend.webAppsSupported
                    iconSource: Qt.resolvedUrl("../icons/reyos-webapp.svg")
                    hoverColor: accentSurfaceHover
                    onClicked: { browserMenu.close(); manageAppsDialog.open() }
                }

                MenuDivider {}

                MenuRow {

                    compact: browserMenu.compact
                    text: "Privacy & Shields"
                    iconSource: Qt.resolvedUrl("../icons/reyos-shields.svg")
                    hoverColor: accentSurfaceHover
                    onClicked: { browserMenu.close(); siteSafetyDialog.open() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Low Memory Mode"
                    iconSource: Qt.resolvedUrl("../icons/reyos-memory.svg")
                    hoverColor: accentSurfaceHover
                    accent: accentColor
                    toggle: true
                    on: browserBackend.lowMemoryMode
                    onClicked: browserBackend.toggleLowMemoryMode()
                }

                MenuDivider {}

                MenuRow {

                    compact: browserMenu.compact
                    text: window.readerIsActive() ? "Exit Reader Mode" : "Reader Mode"
                    iconSource: Qt.resolvedUrl("../icons/reyos-reader.svg")
                    shortcutText: "Ctrl+Shift+R"
                    hoverColor: accentSurfaceHover
                    enabled: !window.currentIsHome
                    onClicked: { browserMenu.close(); window.openReaderMode() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Find in Page"
                    iconSource: Qt.resolvedUrl("../icons/reyos-find.svg")
                    shortcutText: "Ctrl+F"
                    hoverColor: accentSurfaceHover
                    enabled: !window.currentIsHome
                    onClicked: { browserMenu.close(); window.openFind() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Print…"
                    iconSource: Qt.resolvedUrl("../icons/reyos-print.svg")
                    shortcutText: "Ctrl+P"
                    hoverColor: accentSurfaceHover
                    enabled: !window.currentIsHome && !printPreview.visible
                    onClicked: { browserMenu.close(); window.printPage(currentView, "print") }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Save Page as PDF…"
                    iconSource: Qt.resolvedUrl("../icons/reyos-download.svg")
                    hoverColor: accentSurfaceHover
                    enabled: !window.currentIsHome && !printPreview.visible
                    onClicked: { browserMenu.close(); window.printPage(currentView, "save") }
                }

                MenuDivider {}

                MenuRow {

                    compact: browserMenu.compact
                    text: "Settings"
                    iconSource: Qt.resolvedUrl("../icons/reyos-settings.svg")
                    hoverColor: accentSurfaceHover
                    onClicked: { browserMenu.close(); settingsDialog.open() }
                }
                MenuRow {
                    compact: browserMenu.compact
                    text: "Quit Reyva"
                    iconSource: Qt.resolvedUrl("../icons/reyos-quit.svg")
                    shortcutText: "Ctrl+Q"
                    hoverColor: accentSurfaceHover
                    onClicked: Qt.quit()
                }
            }
        }
    }

    Dialog {
        id: historyDialog
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        width: Math.min(560, window.width - 48)
        height: Math.min(470, window.height - 72)
        anchors.centerIn: parent
        padding: 20
        topPadding: 14
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        header: DialogHeader {
            title: "Session History"
            subtitle: "Only this browser session · cleared when Reyva closes"
            onCloseClicked: historyDialog.close()
        }
        contentItem: ColumnLayout {
            spacing: 10
            Label { visible: sessionHistory.count === 0; text: "No pages visited in this session"; color: "#F4D5A8"; Layout.fillWidth: true }
            ListView {
                model: sessionHistory
                clip: true
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 3
                delegate: ItemDelegate {
                    required property string pageUrl
                    required property string pageTitle
                    width: ListView.view.width
                    text: pageTitle
                    onClicked: window.openHistoryPage(pageUrl)
                    contentItem: ColumnLayout {
                        spacing: 2
                        Label { text: pageTitle; color: "#FFF3E6"; elide: Text.ElideRight; Layout.fillWidth: true }
                        Label { text: pageUrl; color: "#D7C1AA"; font.pixelSize: 11; elide: Text.ElideRight; Layout.fillWidth: true }
                    }
                    background: Rectangle { color: hovered ? accentSurfaceHover : accentSurfaceBase; radius: 7 }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ThemedButton { text: "Clear Session History"; enabled: sessionHistory.count > 0; onClicked: sessionHistory.clear() }
            }
        }
    }

    Dialog {
        id: findDialog
        modal: false
        width: 430
        x: Math.max(12, window.width - width - 24)
        y: 92
        padding: 10
        leftPadding: 12
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        onClosed: {
            window.findInPage("", false)
            window.findMatchCount = 0
        }
        contentItem: RowLayout {
            spacing: 8
            ThemedField {
                id: findField
                Layout.fillWidth: true
                placeholderText: "Find in page"
                onTextChanged: window.findInPage(text, false)
                onAccepted: window.findInPage(text, false)
            }
            Label { text: findField.text.length ? window.findMatchCount + " found" : ""; color: "#F4D5A8"; font.pixelSize: 12 }
            ToolButton { text: "‹"; font.pixelSize: 23; palette.buttonText: "#FFFFFF"; enabled: findField.text.length > 0; onClicked: window.findInPage(findField.text, true); ToolTip.visible: hovered; ToolTip.text: "Previous match" }
            ToolButton { text: "›"; font.pixelSize: 23; palette.buttonText: "#FFFFFF"; enabled: findField.text.length > 0; onClicked: window.findInPage(findField.text, false); ToolTip.visible: hovered; ToolTip.text: "Next match" }
            ToolButton { text: "×"; font.pixelSize: 20; palette.buttonText: "#FFFFFF"; onClicked: findDialog.close(); ToolTip.visible: hovered; ToolTip.text: "Close find" }
        }
    }

    Dialog {
        id: permissionDialog
        property var permissionRequest: null
        property string site: "This website"
        property string what: ""
        property bool answered: false
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        width: Math.min(440, window.width - 32)
        anchors.centerIn: parent
        padding: 20
        topPadding: 14
        closePolicy: Popup.CloseOnEscape
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        header: DialogHeader {
            title: "Permission request"
            subtitle: permissionDialog.site
            onCloseClicked: permissionDialog.close()
        }
        function answer(allow) {
            answered = true
            if (permissionRequest) {
                if (allow) permissionRequest.grant()
                else permissionRequest.deny()
            }
            close()
        }
        onClosed: {
            // Closed without an answer (Esc, ✕): the site is told no.
            if (!answered && permissionRequest) {
                permissionRequest.deny()
            }
            permissionRequest = null
            Qt.callLater(window.showNextPermission)
        }
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                text: "<b>" + permissionDialog.site + "</b> wants to " + permissionDialog.what + "."
                textFormat: Text.StyledText
                wrapMode: Text.Wrap
                color: "#FFF3E6"
                Layout.fillWidth: true
            }
            Label {
                text: "Allowing lasts until Reyva closes. You can take it back in Privacy & Shields."
                wrapMode: Text.Wrap
                color: "#D7C1AA"
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ThemedButton { text: "Block"; onClicked: permissionDialog.answer(false) }
                ThemedButton { text: "Allow this session"; onClicked: permissionDialog.answer(true) }
            }
        }
    }

    // Settings: a header that stays put (title, version, ✕), then cards of
    // rows: what a setting is on the left, its control on the right.
    Dialog {
        id: settingsDialog
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        parent: Overlay.overlay
        width: Math.min(600, window.width - 48)
        height: Math.min(settingsColumn.implicitHeight + settingsHeader.implicitHeight + 44, window.height - 72)
        anchors.centerIn: parent
        padding: 0
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }

        component SettingsSection: ColumnLayout {
            id: section
            property string title
            default property alias content: sectionCard.data
            Layout.fillWidth: true
            spacing: 6
            Label {
                text: section.title.toUpperCase()
                font.pixelSize: 11
                font.bold: true
                font.letterSpacing: 1
                color: "#D7C1AA"
                Layout.leftMargin: 4
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: sectionCard.implicitHeight + 8
                radius: 10
                color: accentSurfaceBase
                border.color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6)
                ColumnLayout {
                    id: sectionCard
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 4
                    spacing: 0
                }
            }
        }

        // One setting: name + explanation on the left, its control on the
        // right; a hairline above every row but the first.
        component SettingRow: Item {
            id: row
            property string label
            property string description
            property bool first: false
            default property alias control: controlSlot.data
            Layout.fillWidth: true
            implicitHeight: Math.max(rowText.implicitHeight, controlSlot.implicitHeight) + 24
            Rectangle {
                visible: !row.first
                anchors.top: parent.top
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: 12
                anchors.rightMargin: 12
                height: 1
                color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.45)
            }
            ColumnLayout {
                id: rowText
                anchors.left: parent.left
                anchors.right: controlSlot.left
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 12
                anchors.rightMargin: 16
                spacing: 3
                Label { text: row.label; color: "#FFF3E6"; font.pixelSize: 14; Layout.fillWidth: true; wrapMode: Text.Wrap }
                Label { visible: row.description.length > 0; text: row.description; color: "#D7C1AA"; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.Wrap }
            }
            Item {
                id: controlSlot
                anchors.right: parent.right
                anchors.rightMargin: 12
                anchors.verticalCenter: parent.verticalCenter
                implicitWidth: childrenRect.width
                implicitHeight: childrenRect.height
                width: implicitWidth
                height: implicitHeight
            }
        }

        component ThemedButton: Button {
            id: themedButton
            leftPadding: 14
            rightPadding: 14
            contentItem: Text {
                text: themedButton.text
                color: themedButton.enabled ? "#FFF3E6" : "#9F8873"
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight
            }
            background: Rectangle {
                implicitHeight: 32
                implicitWidth: 90
                radius: 7
                color: themedButton.hovered ? accentSurfaceHover : accentSurfaceRaised
                border.color: accentBorder
            }
        }

        // The Web Apps / Bookmarks dialog header: big title, one-line
        // subtitle, round close button, thin divider. Replaces Dialog's
        // default `title:` header, whose square background covered the
        // dialog's rounded top corners.
        component DialogHeader: Item {
            id: dialogHeader
            property string title
            property string subtitle
            signal closeClicked()
            implicitHeight: 66
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 12
                spacing: 8
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Label { text: dialogHeader.title; font.bold: true; font.pixelSize: 19; color: "#FFF3E6"; elide: Text.ElideRight; Layout.fillWidth: true }
                    Label { visible: text.length > 0; text: dialogHeader.subtitle; color: "#D7C1AA"; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
                }
                ToolButton {
                    implicitWidth: 34
                    implicitHeight: 34
                    onClicked: dialogHeader.closeClicked()
                    contentItem: Text { text: "✕"; color: "#FFF3E6"; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 17; color: parent.hovered ? accentSurfaceHover : "transparent" }
                }
            }
            Rectangle { anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right; height: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
        }

        // Shown wherever a password would be saved while there is no KDE
        // Wallet yet (fresh installs have none): the steps to make one.
        component WalletSetupNote: Rectangle {
            implicitHeight: walletNoteText.implicitHeight + 20
            radius: 8
            color: accentSurfaceBase
            border.color: accentBorder
            Label {
                id: walletNoteText
                anchors.fill: parent
                anchors.margins: 10
                text: browserBackend.passwordWalletSetupNote()
                color: "#F4D5A8"
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
        }

        // Same look as the Bookmarks / Passwords search fields.
        component ThemedField: TextField {
            id: themedField
            placeholderTextColor: "#9F8873"
            color: "#FFF3E6"
            leftPadding: 12
            selectByMouse: true
            background: Rectangle { implicitHeight: 34; radius: 8; color: accentSurfaceBase; border.color: themedField.activeFocus ? accentColor : accentBorder }
        }

        // A real on/off switch: accent track with the knob on the right when
        // on, a dark track with the knob on the left when off.
        component ThemedSwitch: Switch {
            id: themedSwitch
            padding: 0
            spacing: 0
            text: ""
            implicitWidth: 42
            implicitHeight: 24
            indicator: Rectangle {
                x: 0
                y: (themedSwitch.height - height) / 2
                implicitWidth: 42
                implicitHeight: 24
                radius: 12
                color: themedSwitch.checked ? accentColor : accentHoverStrong
                border.color: themedSwitch.checked ? accentColor : accentBorder
                Behavior on color { ColorAnimation { duration: 120 } }
                Rectangle {
                    width: 18
                    height: 18
                    radius: 9
                    y: 3
                    x: themedSwitch.checked ? parent.width - width - 3 : 3
                    color: themedSwitch.checked ? "#FFF3E6" : "#D7C1AA"
                    Behavior on x { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                }
            }
            contentItem: Item {}
        }

        header: Item {
            id: settingsHeader
            implicitHeight: 84
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 12
                spacing: 14
                Image {
                    source: Qt.resolvedUrl("../assets/reyos-browser-logo.png")
                    sourceSize.width: 44
                    sourceSize.height: 44
                    Layout.preferredWidth: 44
                    Layout.preferredHeight: 44
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Label { text: "Settings"; font.bold: true; font.pixelSize: 19; color: "#FFF3E6" }
                    Label { text: "Reyva " + browserBackend.appVersion + " · " + browserBackend.installKind; color: "#D7C1AA"; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
                }
                ToolButton {
                    Layout.alignment: Qt.AlignTop
                    Layout.topMargin: 10
                    implicitWidth: 34
                    implicitHeight: 34
                    onClicked: settingsDialog.close()
                    contentItem: Text { text: "✕"; color: "#FFF3E6"; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 17; color: parent.hovered ? accentSurfaceHover : "transparent" }
                    ToolTip.visible: hovered
                    ToolTip.text: "Close"
                }
            }
            Rectangle { anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right; height: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
        }

        contentItem: Flickable {
            id: settingsFlick
            clip: true
            contentHeight: settingsColumn.implicitHeight + 40
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            ColumnLayout {
                id: settingsColumn
                x: 20
                y: 18
                width: settingsFlick.width - 40
                spacing: 18

                Label {
                    text: "History, cookies and site data are cleared when Reyva closes. These settings are kept."
                    wrapMode: Text.Wrap
                    color: "#D7C1AA"
                    font.pixelSize: 13
                    Layout.fillWidth: true
                }

                SettingsSection {
                    title: "Search"
                    SettingRow {
                        first: true
                        label: "Search engine"
                        description: "For the address bar and the New Tab page."
                        ComboBox {
                            id: searchEnginePicker
                            model: ["DuckDuckGo", "Startpage"]
                            currentIndex: browserBackend.searchEngine === "Startpage" ? 1 : 0
                            Layout.preferredWidth: 170
                            contentItem: Text {
                                leftPadding: 10
                                rightPadding: searchEnginePicker.indicator.width + 10
                                text: searchEnginePicker.displayText
                                color: "#FFF3E6"
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                            }
                            background: Rectangle { implicitHeight: 34; color: accentSurfaceRaised; border.color: accentBorder; radius: 7 }
                            popup: Popup {
                                y: searchEnginePicker.height - 1
                                width: searchEnginePicker.width
                                implicitHeight: contentItem.implicitHeight
                                padding: 4
                                background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; radius: 7 }
                                contentItem: ListView {
                                    clip: true
                                    implicitHeight: contentHeight
                                    model: searchEnginePicker.popup.visible ? searchEnginePicker.delegateModel : null
                                    currentIndex: searchEnginePicker.highlightedIndex
                                }
                            }
                            delegate: ItemDelegate {
                                required property var modelData
                                required property int index
                                width: searchEnginePicker.width - 8
                                height: 34
                                highlighted: searchEnginePicker.highlightedIndex === index
                                contentItem: Text { text: modelData; color: "#FFF3E6"; verticalAlignment: Text.AlignVCenter; leftPadding: 8 }
                                background: Rectangle { color: highlighted ? accentSurfaceHover : "transparent"; radius: 5 }
                            }
                            onActivated: browserBackend.setSearchEngine(currentText)
                        }
                    }
                }

                SettingsSection {
                    title: "Privacy & Shields"
                    SettingRow {
                        first: true
                        label: "Block ads and trackers"
                        description: browserBackend.blockedRequestCount + " blocked this session"
                        ThemedSwitch {
                            checked: browserBackend.shieldsEnabled
                            onToggled: {
                                if (checked !== browserBackend.shieldsEnabled) {
                                    browserBackend.toggleShields()
                                }
                            }
                        }
                    }
                    SettingRow {
                        label: "Filter list"
                        description: (shieldsUpdateStatus.text.length > 0 ? shieldsUpdateStatus.text + " · " : "")
                                     + browserBackend.shieldsDomainCount + " domains · updated " + browserBackend.shieldsLastUpdated
                        ThemedButton { text: browserBackend.shieldsUpdating ? "Updating…" : "Update"; enabled: !browserBackend.shieldsUpdating; onClicked: browserBackend.updateShieldsFilterList() }
                    }
                    SettingRow {
                        label: "Update the filter list automatically"
                        description: browserBackend.shieldsAutoUpdate ? "Downloads the latest list once a week." : "Off: the list only changes when you press Update."
                        ThemedSwitch {
                            checked: browserBackend.shieldsAutoUpdate
                            onToggled: {
                                if (checked !== browserBackend.shieldsAutoUpdate) {
                                    browserBackend.toggleShieldsAutoUpdate()
                                }
                            }
                        }
                    }
                    Item { visible: false; Label { id: shieldsUpdateStatus } }
                    Connections {
                        target: browserBackend
                        function onShieldsUpdateFinished(ok, message) {
                            shieldsUpdateStatus.text = message
                        }
                    }
                }

                SettingsSection {
                    title: "Downloads"
                    SettingRow {
                        first: true
                        label: "Ask where to save each file"
                        description: browserBackend.askDownloadLocation ? "You pick a folder for every download." : "Off: downloads go to your Downloads folder."
                        ThemedSwitch {
                            checked: browserBackend.askDownloadLocation
                            onToggled: {
                                if (checked !== browserBackend.askDownloadLocation) {
                                    browserBackend.toggleAskDownloadLocation()
                                }
                            }
                        }
                    }
                }

                SettingsSection {
                    title: "Tabs"
                    SettingRow {
                        first: true
                        label: "Tabs on the side"
                        description: "Show tabs in a list on the left instead of along the top. The button next to + folds the list down to site icons. Ctrl+Shift+A searches your open tabs either way."
                        ThemedSwitch {
                            checked: window.verticalTabs
                            onToggled: browserBackend.setTabLayout(checked ? "vertical" : "horizontal")
                        }
                    }
                }

                SettingsSection {
                    title: "After a crash"
                    SettingRow {
                        first: true
                        label: "Restore tabs after a crash"
                        description: browserBackend.crashRecovery
                            ? "On: while Reyva runs, the addresses and titles of your open tabs are kept in a file on this computer (never page contents, cookies, form data or passwords). It's deleted when Reyva closes normally. After a crash you're asked whether to reopen them."
                            : "Off: nothing about your tabs is written anywhere. Reyva is private by default."
                        ThemedSwitch {
                            checked: browserBackend.crashRecovery
                            onToggled: {
                                if (checked !== browserBackend.crashRecovery) {
                                    browserBackend.toggleCrashRecovery()
                                }
                            }
                        }
                    }
                }

                SettingsSection {
                    title: "Performance"
                    SettingRow {
                        first: true
                        label: "Low Memory Mode"
                        description: "Freezes tabs you haven't used for a few minutes and unloads long-unused ones. Pinned tabs keep running."
                        ThemedSwitch {
                            checked: browserBackend.lowMemoryMode
                            onToggled: {
                                if (checked !== browserBackend.lowMemoryMode) {
                                    browserBackend.toggleLowMemoryMode()
                                }
                            }
                        }
                    }
                }

                SettingsSection {
                    title: "Your data"
                    SettingRow {
                        first: true
                        label: "Bookmarks"
                        ThemedButton { text: "Open"; onClicked: { settingsDialog.close(); bookmarksDialog.open() } }
                    }
                    SettingRow {
                        label: "Passwords"
                        ThemedButton { text: "Open"; onClicked: { settingsDialog.close(); passwordsDialog.open() } }
                    }
                    SettingRow {
                        visible: browserBackend.webAppsSupported
                        label: "Web Apps"
                        description: "Sites you installed as apps."
                        ThemedButton { text: "Open"; onClicked: { settingsDialog.close(); manageAppsDialog.open() } }
                    }
                }

                SettingsSection {
                    title: "About"
                    SettingRow {
                        first: true
                        label: "Reyva " + browserBackend.appVersion
                        description: browserBackend.engineVersion
                        ThemedButton { text: "What's new"; onClicked: { settingsDialog.close(); window.openInNewTab("https://reyos.reyapps.com/#browser", true) } }
                    }
                    SettingRow {
                        label: "Welcome tour"
                        description: "Import bookmarks or passwords and pick a search engine again."
                        ThemedButton { text: "Show again"; onClicked: { settingsDialog.close(); welcome.open() } }
                    }
                    SettingRow {
                        label: "Something not working?"
                        ThemedButton { text: "Report a problem"; onClicked: { settingsDialog.close(); window.openInNewTab("https://github.com/Reypaulino/ReyOS/issues", true) } }
                    }
                }
            }
        }
    }

    function humanSize(bytes) {
        if (bytes <= 0) return "0 B"
        var units = ["B", "KB", "MB", "GB", "TB"]
        var i = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)))
        var v = bytes / Math.pow(1024, i)
        return (i === 0 ? v : v.toFixed(v < 10 ? 1 : 0)) + " " + units[i]
    }

    // Downloads: a panel under the toolbar button. Each file shows its
    // type, name, progress in MB/GB, and Open / Show in Folder when done.
    Dialog {
        id: downloadsDialog
        parent: window.contentItem
        modal: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        width: Math.min(460, window.width - 24)
        height: Math.max(230, Math.min(520, downloads.count * 96 + 120))
        x: Math.max(12, window.contentItem.width - width - 12)
        y: 4
        padding: 0
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; radius: 14 }
        header: Item {
            implicitHeight: 58
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 18
                anchors.rightMargin: 10
                spacing: 8
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    Label { text: "Downloads"; font.bold: true; font.pixelSize: 17; color: "#FFF3E6" }
                    Label {
                        text: window.activeDownloadCount > 0 ? window.activeDownloadCount + " in progress"
                              : (browserBackend.askDownloadLocation ? "Asks where to save each file" : "Saved to your Downloads folder")
                        color: "#D7C1AA"; font.pixelSize: 12
                    }
                }
                ThemedButton { text: "Clear"; visible: window.finishedDownloadCount > 0; onClicked: window.clearFinishedDownloads()
                    ToolTip.visible: hovered; ToolTip.text: "Remove finished, cancelled and failed downloads from this list (the files stay)" }
                ThemedButton { text: "Open folder"; onClicked: browserBackend.showInFolder(window.downloadsPath) }
                ToolButton {
                    implicitWidth: 34
                    implicitHeight: 34
                    onClicked: downloadsDialog.close()
                    contentItem: Text { text: "✕"; color: "#FFF3E6"; font.pixelSize: 15; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 17; color: parent.hovered ? accentSurfaceHover : "transparent" }
                }
            }
            Rectangle { anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right; height: 1; color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.6) }
        }
        contentItem: Item {
            ColumnLayout {
                anchors.centerIn: parent
                visible: downloads.count === 0
                spacing: 6
                Image {
                    source: Qt.resolvedUrl("../icons/reyos-download.svg")
                    visible: status === Image.Ready
                    sourceSize.width: 36
                    sourceSize.height: 36
                    opacity: 0.6
                    Layout.alignment: Qt.AlignHCenter
                }
                Label { text: "No downloads yet"; color: "#FFF3E6"; font.pixelSize: 14; Layout.alignment: Qt.AlignHCenter }
                Label { text: "Files you download in this session show up here."; color: "#D7C1AA"; font.pixelSize: 12; Layout.alignment: Qt.AlignHCenter }
            }
            ListView {
                anchors.fill: parent
                anchors.margins: 12
                visible: downloads.count > 0
                clip: true
                spacing: 8
                model: downloads
                ScrollBar.vertical: ScrollBar {}
                delegate: Rectangle {
                    id: dlRow
                    required property int downloadId
                    required property string name
                    required property string status
                    required property double receivedBytes
                    required property double totalBytes
                    required property bool finished
                    required property bool completed
                    required property string path
                    required property string shownPath
                    readonly property bool failed: finished && !completed && status.indexOf("Moving") !== 0
                    readonly property string ext: name.indexOf(".") > 0 ? name.split(".").pop().toUpperCase().slice(0, 4) : "FILE"
                    width: ListView.view.width
                    height: 84
                    radius: 10
                    color: accentSurfaceBase
                    border.color: Qt.rgba(accentBorder.r, accentBorder.g, accentBorder.b, 0.5)
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 12
                        Rectangle {
                            Layout.preferredWidth: 42
                            Layout.preferredHeight: 50
                            radius: 6
                            color: accentSurfaceHover
                            border.color: dlRow.failed ? "#E07A6A" : accentBorder
                            Label { anchors.centerIn: parent; text: dlRow.ext; color: dlRow.failed ? "#E07A6A" : accentGlow; font.bold: true; font.pixelSize: 11 }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 5
                            Label { text: dlRow.name; color: "#FFF3E6"; font.pixelSize: 14; elide: Text.ElideMiddle; Layout.fillWidth: true }
                            // Thin accent bar while downloading.
                            Rectangle {
                                visible: !dlRow.finished
                                Layout.fillWidth: true
                                implicitHeight: 4
                                radius: 2
                                color: accentHoverStrong
                                Rectangle {
                                    height: parent.height
                                    radius: 2
                                    color: accentColor
                                    width: dlRow.totalBytes > 0 ? parent.width * Math.min(1, dlRow.receivedBytes / dlRow.totalBytes) : parent.width * 0.15
                                }
                            }
                            Label {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                font.pixelSize: 12
                                color: dlRow.completed ? "#9AD8AE" : (dlRow.failed ? "#E07A6A" : "#D7C1AA")
                                text: !dlRow.finished
                                      ? (dlRow.totalBytes > 0 ? window.humanSize(dlRow.receivedBytes) + " of " + window.humanSize(dlRow.totalBytes)
                                                                + " · " + Math.round(100 * dlRow.receivedBytes / dlRow.totalBytes) + "%"
                                                              : "Starting…")
                                      : (dlRow.completed ? window.humanSize(dlRow.totalBytes > 0 ? dlRow.totalBytes : dlRow.receivedBytes) + " · "
                                                           + (dlRow.shownPath.indexOf(window.downloadsPath + "/") === 0 ? "in Downloads" : "saved in " + dlRow.shownPath.split("/").slice(-2, -1)[0])
                                                         : dlRow.status)
                            }
                        }
                        ThemedButton { visible: !dlRow.finished; text: "Cancel"; onClicked: window.cancelDownload(dlRow.downloadId) }
                        ThemedButton { visible: dlRow.completed; text: "Open"; onClicked: window.openDownload(dlRow.path) }
                        ThemedButton { visible: dlRow.completed; text: "Show"; onClicked: browserBackend.showInFolder(dlRow.shownPath)
                            ToolTip.visible: hovered; ToolTip.text: "Show in Folder" }
                        ToolButton {
                            visible: dlRow.finished
                            implicitWidth: 30
                            implicitHeight: 30
                            onClicked: window.removeDownloadRow(dlRow.downloadId)
                            contentItem: Text { text: "✕"; color: "#FFF3E6"; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            background: Rectangle { radius: 15; color: parent.hovered ? accentSurfaceHover : "transparent" }
                            ToolTip.visible: hovered
                            ToolTip.text: "Remove from the list (the file stays)"
                        }
                    }
                }
            }
        }
    }

    StackLayout {
        anchors.fill: parent
        anchors.leftMargin: window.sideTabsWidth
        currentIndex: tabBar.currentIndex

        Repeater {
            id: pages
            model: tabs
            delegate: WebEngineView {
                required property int index
                required property string pageUrl
                required property string pageTitle
                required property string readerOriginalUrl
                required property bool keepAlive

                id: browserView
                property bool selected: index === tabBar.currentIndex
                // Set when Reyva asked for https:// and the site didn't answer.
                property string insecureOfferUrl: ""

                function updateLifecycle() {
                    if (selected || keepAlive || !browserBackend.lowMemoryMode) {
                        lifecycleTimer.stop()
                        lifecycleState = WebEngineView.LifecycleState.Active
                        return
                    }
                    lifecycleTimer.restart()
                }

                onSelectedChanged: {
                    if (!selected && isFullScreen) {
                        triggerWebAction(WebEngineView.ExitFullScreen)
                    }
                    updateLifecycle()
                }
                Component.onDestruction: if (isFullScreen) window.setPageFullScreen(false)
                onKeepAliveChanged: updateLifecycle()
                Component.onCompleted: updateLifecycle()

                Connections {
                    target: browserBackend
                    function onLowMemoryChanged() {
                        browserView.updateLifecycle()
                    }
                }

                Timer {
                    id: lifecycleTimer
                    interval: browserView.lifecycleState === WebEngineView.LifecycleState.Active ? 120000 : 480000
                    repeat: false
                    onTriggered: {
                        if (browserView.selected || browserView.keepAlive || !browserBackend.lowMemoryMode) {
                            return
                        }
                        if (browserView.lifecycleState === WebEngineView.LifecycleState.Active) {
                            if (browserView.recommendedState !== WebEngineView.LifecycleState.Active) {
                                browserView.lifecycleState = WebEngineView.LifecycleState.Frozen
                            }
                            lifecycleTimer.restart()
                        } else if (browserView.lifecycleState === WebEngineView.LifecycleState.Frozen) {
                            if (browserView.recommendedState === WebEngineView.LifecycleState.Discarded) {
                                browserView.lifecycleState = WebEngineView.LifecycleState.Discarded
                            } else {
                                // A temporarily protected tab may become
                                // discardable later; recheck Qt's recommendation.
                                lifecycleTimer.restart()
                            }
                        }
                    }
                }

                // HTTPS didn't work for this site: offer plain HTTP, for this
                // site and this session only.
                Rectangle {
                    visible: browserView.insecureOfferUrl.length > 0
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    implicitHeight: insecureRow.implicitHeight + 20
                    color: accentSurfaceRaised
                    border.color: accentBorder
                    z: 5
                    RowLayout {
                        id: insecureRow
                        anchors.fill: parent
                        anchors.margins: 10
                        anchors.leftMargin: 16
                        spacing: 10
                        Image { source: Qt.resolvedUrl("../icons/reyos-warning.svg"); sourceSize.width: 20; sourceSize.height: 20 }
                        Label {
                            text: "This site didn't answer over a secure (HTTPS) connection. You can open it over HTTP, which isn't encrypted: others on your network could see or change what you send."
                            color: "#FFF3E6"
                            wrapMode: Text.Wrap
                            Layout.fillWidth: true
                        }
                        Button {
                            text: "Open over HTTP"
                            onClicked: {
                                var target = browserBackend.allowInsecureSite(browserView.insecureOfferUrl)
                                browserView.insecureOfferUrl = ""
                                if (target.length) browserView.url = target
                            }
                        }
                        Button { text: "Dismiss"; onClicked: browserView.insecureOfferUrl = "" }
                    }
                }

                // One bridge per tab, answering only for that tab's own address.
                // The channel lives in an isolated script world, so the page's
                // own scripts can't reach it at all.
                QtObject {
                    id: tabPasswordBridge
                    WebChannel.id: "passwordBridge"
                    function reportFormSubmit(origin, username, password) {
                        passwordBridge.reportFormSubmit(origin, username, password, browserView.url.toString())
                    }
                    function credentialsFor(origin) {
                        return passwordBridge.credentialsFor(origin, browserView.url.toString())
                    }
                }

                profile: privateProfile
                webChannelWorld: WebEngineScript.ApplicationWorld
                webChannel: WebChannel {
                    registeredObjects: [tabPasswordBridge]
                }
                userScripts.collection: [
                    {
                        name: "reyos-fingerprint-protection",
                        sourceCode: browserBackend.fingerprintScriptSource,
                        injectionPoint: WebEngineScript.DocumentCreation,
                        worldId: WebEngineScript.MainWorld,
                        runsOnSubFrames: true
                    }
                ]
                url: pageUrl
                settings.javascriptCanOpenWindows: false
                settings.pdfViewerEnabled: true
                // pdfViewerEnabled alone isn't enough on this QtWebEngine build --
                // confirmed live (standalone PySide6 repro) that Chromium's internal
                // PDF viewer stays gated off and every PDF falls through to a plain
                // download unless pluginsEnabled is also true. Not a real plugin
                // security surface today (NPAPI/Pepper plugins are long gone from
                // Chromium) -- this attribute just also happens to gate the PDF
                // viewer's internal MIME handler extension.
                settings.pluginsEnabled: true
                settings.fullScreenSupportEnabled: true

                // Set on a tab opened by a page: the tab to go back to.
                property int openerIndex: -1
                onNewWindowRequested: function(request) { window.openRequestedTab(request) }
                onFullScreenRequested: function(request) {
                    request.accept()
                    window.setPageFullScreen(request.toggleOn)
                }
                onPermissionRequested: function(permission) {
                    window.requestPermission(permission)
                }
                // window.print() from the page, or the PDF viewer's print button.
                onPrintRequested: window.printPage(browserView, "print")
                onPrintRequestedByFrame: function(frame) { window.printPage(browserView, "print") }
                onPdfPrintingFinished: function(filePath, success) { window.printFinished(browserView, filePath, success) }
                onContextMenuRequested: function(request) {
                    request.accepted = true
                    pageContextMenu.request = request
                    pageContextMenu.view = browserView
                    pageContextMenu.popup()
                }
                onUrlChanged: {
                    tabs.setProperty(index, "pageUrl", url.toString())
                    window.recordHistory(url.toString(), title)
                    if (index === tabBar.currentIndex) {
                        window.syncCurrentSite()
                    }
                }
                onTitleChanged: {
                    tabs.setProperty(index, "pageTitle", window.isHomeUrl(url.toString()) ? "New Tab" : (title || "New Tab"))
                    window.updateHistoryTitle(url.toString(), title)
                }
                onLoadingChanged: function(loadRequest) {
                    if (loadRequest.status === WebEngineLoadingInfo.LoadFailedStatus
                            && browserBackend.httpsUpgradeFailed(loadRequest.url.toString())) {
                        insecureOfferUrl = loadRequest.url.toString()
                    } else if (loadRequest.status === WebEngineLoadingInfo.LoadStartedStatus
                               && insecureOfferUrl.length && loadRequest.url.toString() !== insecureOfferUrl) {
                        insecureOfferUrl = ""
                    }
                    // A start URL that doesn't redirect never sends another
                    // urlChanged once its tab is current, so the address bar
                    // stayed on the placeholder (e.g. "https://example.com/a%20b?x=1").
                    if (index === tabBar.currentIndex && loadRequest.status !== WebEngineLoadingInfo.LoadStartedStatus) {
                        window.syncCurrentSite()
                    }
                    if (loadRequest.status === WebEngineLoadingInfo.LoadSucceededStatus && /^https?:/.test(String(url))) {
                        runJavaScript(browserBackend.passwordScriptSource, WebEngineScript.ApplicationWorld, function() {})
                    }
                }
            }
        }
    }
    // Tabs on the side (Settings > Tabs). Same tab list and actions as the
    // strip on top; no extra pages are created for it.
    Rectangle {
        id: sideTabs
        visible: window.sideTabsWidth > 0
        x: 0
        y: 0
        width: window.sideTabsWidth
        height: parent.height
        color: accentSurfaceWindow
        z: 2
        Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: accentSurfaceBase }

        Loader {
            anchors.fill: parent
            anchors.margins: 8
            anchors.rightMargin: 9
            active: sideTabs.visible
            sourceComponent: sideTabListComponent
        }
    }

    Component {
        id: sideTabListComponent
        ListView {
            id: sideTabList
            clip: true
            spacing: 3
            model: tabs
            currentIndex: tabBar.currentIndex
            keyNavigationEnabled: false
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            Accessible.name: "Open tabs"
            Accessible.role: Accessible.PageTabList
            delegate: ItemDelegate {
                id: sideTab
                required property int index
                required property string pageTitle
                required property bool keepAlive
                readonly property bool isCurrent: index === tabBar.currentIndex
                readonly property var view: pages.itemAt(index)
                readonly property string sleep: window.lifecycleName(view)
                width: ListView.view.width
                implicitHeight: 40
                hoverEnabled: true
                focusPolicy: Qt.NoFocus
                padding: 0
                onClicked: tabBar.currentIndex = index
                readonly property bool folded: window.sideTabsCollapsed
                ToolTip.visible: folded && hovered
                ToolTip.delay: 300
                ToolTip.text: pageTitle
                Accessible.name: pageTitle + (sleep === "frozen" ? ", sleeping" : (sleep === "discarded" ? ", unloaded" : ""))
                Accessible.role: Accessible.PageTab
                Accessible.selected: isCurrent
                background: Rectangle {
                    radius: 9
                    color: sideTab.isCurrent ? accentSurfaceToolbar : (sideTab.hovered ? accentSurfaceBase : "transparent")
                    border.width: sideTab.isCurrent ? 1 : 0
                    border.color: Qt.rgba(accentColor.r, accentColor.g, accentColor.b, 0.5)
                }
                contentItem: RowLayout {
                    spacing: 6
                    Item {
                        Layout.leftMargin: sideTab.folded ? (sideTab.width - 16) / 2 : 8
                        Layout.preferredWidth: 16
                        Layout.preferredHeight: 16
                        Image {
                            id: sideFavicon
                            anchors.fill: parent
                            source: sideTab.view && !window.isHomeUrl(sideTab.view.url.toString()) ? sideTab.view.icon : ""
                            sourceSize.width: 16
                            sourceSize.height: 16
                            visible: status === Image.Ready
                        }
                        Image {
                            anchors.fill: parent
                            visible: sideFavicon.status !== Image.Ready
                            source: sideTab.view && window.isHomeUrl(sideTab.view.url.toString()) ? Qt.resolvedUrl("../assets/reyos-browser-logo.png") : Qt.resolvedUrl("../icons/reyos-globe.svg")
                            sourceSize.width: 16
                            sourceSize.height: 16
                            opacity: 0.85
                        }
                    }
                    Label {
                        visible: !sideTab.folded
                        text: sideTab.pageTitle
                        color: sideTab.isCurrent ? "#FFF3E6" : "#C9B6A3"
                        font.pixelSize: 13
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                    Item { visible: sideTab.folded; Layout.fillWidth: true }
                    Label {
                        visible: sideTab.sleep.length > 0 && !sideTab.folded
                        text: sideTab.sleep === "discarded" ? "◌" : "❄"
                        color: "#F4D5A8"
                        font.pixelSize: 14
                        ToolTip.visible: sideSleepHover.hovered
                        ToolTip.text: sideTab.sleep === "discarded" ? "Unloaded to save memory — reloads when selected" : "Paused to save memory"
                        HoverHandler { id: sideSleepHover }
                    }
                    ToolButton {
                        visible: !sideTab.folded && (sideTab.keepAlive || sideTab.hovered)
                        focusPolicy: Qt.NoFocus
                        icon.source: Qt.resolvedUrl("../icons/reyos-pin.svg")
                        icon.width: 14
                        icon.height: 14
                        icon.color: sideTab.keepAlive ? accentGlow : "#C9B6A3"
                        implicitWidth: 22
                        implicitHeight: 22
                        padding: 0
                        background: Rectangle { radius: 6; color: parent.hovered ? accentHoverStrong : "transparent" }
                        onClicked: tabs.setProperty(sideTab.index, "keepAlive", !sideTab.keepAlive)
                        ToolTip.visible: hovered
                        ToolTip.text: sideTab.keepAlive ? "Keep running: On" : "Keep this tab running in the background"
                        Accessible.name: "Keep tab running in background"
                    }
                    ToolButton {
                        visible: !sideTab.folded
                        focusPolicy: Qt.NoFocus
                        icon.source: Qt.resolvedUrl("../icons/reyos-close.svg")
                        icon.width: 12
                        icon.height: 12
                        icon.color: sideTab.isCurrent || hovered ? "#FFF3E6" : "#C9B6A3"
                        implicitWidth: 22
                        implicitHeight: 22
                        padding: 0
                        Layout.rightMargin: 4
                        background: Rectangle { radius: 6; color: parent.hovered ? accentHoverStrong : "transparent" }
                        onClicked: window.closeTab(sideTab.index)
                        Accessible.name: "Close tab"
                    }
                }
            }
        }
    }

    // After a crash, with "Restore tabs after a crash" on.
    Rectangle {
        id: recoveryBar
        property var pending: null
        visible: pending !== null
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.leftMargin: window.sideTabsWidth
        implicitHeight: recoveryRow.implicitHeight + 20
        color: accentSurfaceRaised
        border.color: accentBorder
        z: 40
        function finish(restore) {
            var data = pending
            pending = null
            if (restore) window.restoreSession(data)
            browserBackend.finishRecovery()
        }
        RowLayout {
            id: recoveryRow
            anchors.fill: parent
            anchors.margins: 10
            anchors.leftMargin: 16
            spacing: 10
            Label {
                text: recoveryBar.pending ? "Reyva didn't close properly. Reopen the " + recoveryBar.pending.tabs.length
                                            + (recoveryBar.pending.tabs.length === 1 ? " tab" : " tabs") + " you had open?" : ""
                color: "#FFF3E6"
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Button { text: "Restore"; onClicked: recoveryBar.finish(true) }
            Button { text: "Discard"; onClicked: recoveryBar.finish(false) }
        }
    }

    // Ctrl+Shift+A: find an open tab by its title or address and go to it.
    Popup {
        id: tabSearch
        parent: window.contentItem
        x: (parent.width - width) / 2
        y: 8
        width: Math.min(560, parent.width - 32)
        height: Math.min(tabSearchColumn.implicitHeight + 24, parent.height - 24)
        padding: 12
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        property var results: []
        property int highlighted: 0
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        function refresh() {
            results = browserBackend.dashboardResults(tabSearchField.text.trim(), window.tabSnapshot(), "tab")
            highlighted = Math.min(highlighted, Math.max(0, results.length - 1))
        }
        function activate(row) {
            var entry = results[row]
            if (!entry) return
            close()
            tabBar.currentIndex = entry.index
        }
        onAboutToShow: {
            tabSearchField.text = ""
            highlighted = 0
            refresh()
        }
        onOpened: tabSearchField.forceActiveFocus()
        contentItem: ColumnLayout {
            id: tabSearchColumn
            spacing: 6
            ThemedField {
                id: tabSearchField
                Layout.fillWidth: true
                placeholderText: "Search open tabs"
                onTextChanged: { tabSearch.highlighted = 0; tabSearch.refresh() }
                onAccepted: tabSearch.activate(tabSearch.highlighted)
                Keys.onDownPressed: tabSearch.highlighted = Math.min(tabSearch.results.length - 1, tabSearch.highlighted + 1)
                Keys.onUpPressed: tabSearch.highlighted = Math.max(0, tabSearch.highlighted - 1)
                Accessible.name: "Search open tabs"
            }
            Label {
                visible: tabSearch.results.length === 0
                text: tabSearchField.text.trim().length ? "No other open tab matches" : "No other open tabs"
                color: "#9F8873"
                font.pixelSize: 12
                Layout.margins: 6
            }
            ListView {
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(contentHeight, 420)
                clip: true
                spacing: 2
                model: tabSearch.results
                delegate: ResultRow {
                    required property var modelData
                    required property int index
                    width: ListView.view.width
                    theme: window.reyvaTheme
                    kind: "tab"
                    title: modelData.title
                    detail: modelData.detail
                    sleepState: modelData.state || ""
                    current: index === tabSearch.highlighted
                    onClicked: tabSearch.activate(index)
                }
            }
        }
    }

    // Created only while it's shown.
    Loader {
        id: welcome
        // The whole window, toolbar and tab strip included (the tour lights them up).
        parent: Overlay.overlay
        anchors.fill: parent
        z: 60
        active: false
        function open() {
            active = true
            item.open()
        }
        sourceComponent: WelcomeWizard {
            theme: window.reyvaTheme
            onClosed: welcome.active = false
            steps: {
                var list = [
                    { target: null, title: "Welcome to Reyva", extra: "",
                      body: "Reyva is <b>private by default</b>: history, cookies and site data stay in memory and are cleared when Reyva closes. "
                          + "No account and no telemetry. Want a quick look around? It takes under a minute, and you can bring your bookmarks along the way." },
                    { target: newTabPage.visible ? newTabPage.searchBoxItem : null, title: "One box for everything", extra: "",
                      body: "Type here to find a tab you already have open, a bookmark or one of your web apps; pick one with ↑ ↓ and Enter. "
                          + "Press Enter on plain text to search the web: only what you typed is sent." },
                    { target: addressFrame, title: "Address bar and search", extra: "search",
                      body: "Type an address or a search. The lock shows a secure connection; the app button at the end installs the site as an app. Pick your search engine:" },
                    { target: tabStrip, title: "Your tabs", extra: "",
                      body: "Tabs you haven't used for a few minutes go to sleep (❄) to save memory, and wake when you click them. "
                          + "Pin a tab to keep it running (music, calls). <b>Ctrl+Shift+A</b> or the magnifier searches your open tabs." },
                    { target: shieldsButton, title: "Shields", extra: "",
                      body: "Blocks known ads and trackers on every site. Open it to see what was blocked, turn it off for a site that looks broken, "
                          + "and see or reset what a site may use (camera, location…)." }
                ]
                if (browserBackend.webAppsSupported) {
                    list.push({ target: webAppsButton, title: "Web apps", extra: "",
                                body: "Sites you install as apps open from here, each in its own window and signed in like a normal app. "
                                    + "They also appear in your app launcher." })
                }
                list.push({ target: browserMenuButton, title: "Bring your bookmarks and passwords", extra: "import",
                            body: "Bookmarks, passwords, downloads, history and Settings are in this menu. Reyva can't read another browser's data directly, "
                                + "so export it there, then choose the file here." })
                list.push({ target: null, title: "You're all set", extra: "",
                            body: "Settings has more: tabs on the side, Low Memory Mode, and an opt-in to reopen your tabs after a crash. "
                                + "You can take this tour again from Settings › Welcome tour." })
                return list
            }
        }
    }

    PrintPreview {
        id: printPreview
        anchors.fill: parent
        z: 50
        theme: theme
    }
    NewTabPage {
        id: newTabPage
        anchors.fill: parent
        anchors.leftMargin: window.sideTabsWidth
        visible: window.currentIsHome && !window.readerIsActive()
        theme: theme
        shortcuts: browserBackend.shortcuts
        searchEngine: browserBackend.searchEngine
        appsAvailable: browserBackend.webAppsSupported
        onResultsWanted: function(text, kind) {
            results = text.length || kind !== "all" ? browserBackend.dashboardResults(text, window.tabSnapshot(), kind) : []
        }
        onTabActivated: function(index) { window.activateTab(index) }
        onBookmarkOpened: function(url) { window.openBookmarkUrl(url) }
        onAppLaunched: function(appId) { browserBackend.launchInstalledWebApp(appId) }
        onSearchRequested: function(text) { window.openAddress(text) }
        onShortcutOpened: function(url) { window.openBookmarkUrl(url) }
        onAddShortcutRequested: window.openShortcutDialog(-1)
        onEditShortcutRequested: function(index) { window.openShortcutDialog(index) }
        onRemoveShortcutRequested: function(index) { browserBackend.removeShortcut(index) }
    }

    Dialog {
        id: shortcutDialog
        property int editIndex: -1
        property string errorText: ""
        modal: true
        Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.55) }
        width: Math.min(420, window.width - 32)
        anchors.centerIn: parent
        padding: 20
        topPadding: 14
        background: Rectangle { color: accentSurfaceRaised; border.color: accentBorder; border.width: 1; radius: 14 }
        header: DialogHeader {
            title: shortcutDialog.editIndex >= 0 ? "Edit Shortcut" : "Add Shortcut"
            subtitle: "A site on your new tab page"
            onCloseClicked: shortcutDialog.close()
        }

        function save() {
            if (browserBackend.updateShortcut(editIndex, shortcutNameField.text, shortcutUrlField.text)) {
                close()
            } else {
                errorText = "Enter a web address, for example github.com"
            }
        }

        contentItem: ColumnLayout {
            spacing: 8
            Label { text: "Name"; color: "#D7C1AA" }
            ThemedField {
                id: shortcutNameField
                Layout.fillWidth: true
                placeholderText: "GitHub"
                onAccepted: shortcutDialog.save()
            }
            Label { text: "Address"; color: "#D7C1AA"; Layout.topMargin: 4 }
            ThemedField {
                id: shortcutUrlField
                Layout.fillWidth: true
                placeholderText: "github.com"
                onTextChanged: shortcutDialog.errorText = ""
                onAccepted: shortcutDialog.save()
            }
            Label {
                visible: shortcutDialog.errorText.length > 0
                text: shortcutDialog.errorText
                color: accentGlow
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Label {
                text: "Shortcuts open in a normal private tab. They are saved on this computer, like bookmarks."
                color: "#9F8873"
                font.pixelSize: 12
                wrapMode: Text.Wrap
                Layout.fillWidth: true
                Layout.topMargin: 4
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 6
                Item { Layout.fillWidth: true }
                ThemedButton { text: "Cancel"; onClicked: shortcutDialog.close() }
                ThemedButton {
                    text: shortcutDialog.editIndex >= 0 ? "Save" : "Add"
                    enabled: shortcutUrlField.text.trim().length > 0
                    onClicked: shortcutDialog.save()
                }
            }
        }
    }

    Menu {
        id: pageContextMenu
        property var request: null
        property var view: null
        readonly property string linkUrl: request ? String(request.linkUrl) : ""
        readonly property string mediaUrl: request ? String(request.mediaUrl) : ""
        readonly property bool hasSelection: request ? request.selectedText.length > 0 : false
        readonly property bool editable: request ? request.isContentEditable : false
        readonly property bool isImage: request ? request.mediaType === ContextMenuRequest.MediaTypeImage : false
        readonly property bool plainPage: !linkUrl && !hasSelection && !editable && !isImage

        function act(action) {
            if (view) {
                view.triggerWebAction(action)
            }
        }

        MenuItem { text: "Back"; visible: pageContextMenu.plainPage; height: visible ? implicitHeight : 0; enabled: pageContextMenu.view && pageContextMenu.view.canGoBack; onTriggered: pageContextMenu.view.goBack() }
        MenuItem { text: "Forward"; visible: pageContextMenu.plainPage; height: visible ? implicitHeight : 0; enabled: pageContextMenu.view && pageContextMenu.view.canGoForward; onTriggered: pageContextMenu.view.goForward() }
        MenuItem { text: "Reload"; visible: pageContextMenu.plainPage; height: visible ? implicitHeight : 0; onTriggered: pageContextMenu.view.reload() }

        MenuItem { text: "Open Link in New Tab"; visible: pageContextMenu.linkUrl.length > 0; height: visible ? implicitHeight : 0; onTriggered: window.openInNewTab(pageContextMenu.linkUrl) }
        MenuItem { text: "Copy Link Address"; visible: pageContextMenu.linkUrl.length > 0; height: visible ? implicitHeight : 0; onTriggered: pageContextMenu.act(WebEngineView.CopyLinkToClipboard) }
        MenuItem { text: "Save Link As…"; visible: pageContextMenu.linkUrl.length > 0; height: visible ? implicitHeight : 0; onTriggered: pageContextMenu.act(WebEngineView.DownloadLinkToDisk) }

        MenuItem { text: "Open Image in New Tab"; visible: pageContextMenu.isImage; height: visible ? implicitHeight : 0; onTriggered: window.openInNewTab(pageContextMenu.mediaUrl) }
        MenuItem { text: "Copy Image"; visible: pageContextMenu.isImage; height: visible ? implicitHeight : 0; onTriggered: pageContextMenu.act(WebEngineView.CopyImageToClipboard) }
        MenuItem { text: "Save Image As…"; visible: pageContextMenu.isImage; height: visible ? implicitHeight : 0; onTriggered: pageContextMenu.act(WebEngineView.DownloadImageToDisk) }

        MenuItem { text: "Cut"; visible: pageContextMenu.editable; height: visible ? implicitHeight : 0; enabled: pageContextMenu.hasSelection; onTriggered: pageContextMenu.act(WebEngineView.Cut) }
        MenuItem { text: "Copy"; visible: pageContextMenu.hasSelection || pageContextMenu.editable; height: visible ? implicitHeight : 0; enabled: pageContextMenu.hasSelection; onTriggered: pageContextMenu.act(WebEngineView.Copy) }
        MenuItem { text: "Paste"; visible: pageContextMenu.editable; height: visible ? implicitHeight : 0; onTriggered: pageContextMenu.act(WebEngineView.Paste) }
        MenuItem { text: "Select All"; visible: pageContextMenu.editable; height: visible ? implicitHeight : 0; onTriggered: pageContextMenu.act(WebEngineView.SelectAll) }
        MenuItem {
            text: "Search for “" + (pageContextMenu.request ? pageContextMenu.request.selectedText.slice(0, 24) : "") + (pageContextMenu.request && pageContextMenu.request.selectedText.length > 24 ? "…" : "") + "”"
            visible: pageContextMenu.hasSelection && !pageContextMenu.editable
            height: visible ? implicitHeight : 0
            onTriggered: window.openInNewTab(browserBackend.searchBase + encodeURIComponent(pageContextMenu.request.selectedText))
        }

        MenuSeparator { visible: pageContextMenu.plainPage; height: visible ? implicitHeight : 0 }
        MenuItem { text: "Save Page As…"; visible: pageContextMenu.plainPage; height: visible ? implicitHeight : 0; onTriggered: pageContextMenu.act(WebEngineView.SavePage) }
        MenuItem { text: "View Page Source"; visible: pageContextMenu.plainPage; height: visible ? implicitHeight : 0; onTriggered: window.openInNewTab("view-source:" + pageContextMenu.view.url) }

        background: Rectangle {
            implicitWidth: 230
            color: accentSurfaceRaised
            border.color: accentBorder
            border.width: 1
            radius: 10
        }
    }

}
