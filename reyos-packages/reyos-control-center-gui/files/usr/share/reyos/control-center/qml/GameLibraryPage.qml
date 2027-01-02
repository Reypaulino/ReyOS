import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: libraryPage
    title: "ReyOS Games"
    padding: Kirigami.Units.largeSpacing

    property var allGames: []
    readonly property alias gamesGrid: grid
    property var gamesByPath: ({})
    property string viewMode: "home"
    property bool viewReady: false
    readonly property int pageSize: 48
    property int pageIndex: 0
    property int filteredCount: 0
    readonly property int totalPages: Math.max(1, Math.ceil(filteredCount / pageSize))
    property var filteredGames: []
    property var recentPaths: []
    property var featuredGame: null
    property bool hasRecentGames: false
    property string controllerSignature: ""
    function refreshControllers() {
        var pads = backend.controllers()
        var sig = JSON.stringify(pads)
        if (sig !== controllerSignature) {
            controllerSignature = sig
            controllers = pads
        }
    }
    readonly property var viewModes: ["home", "library", "consoles", "settings"]
    function goTo(mode) {
        if (mode === viewMode) return
        viewMode = mode
        mainTabs.currentIndex = viewModes.indexOf(mode)
        applyFilter(true)
        syncTab()
    }
    function chooseConsole(id) {
        filterChosen = true
        gameSearch = ""
        viewMode = "library"
        mainTabs.currentIndex = viewModes.indexOf("library")
        if (gameFilter !== id) gameFilter = id  // filters and sets the tab
        else { applyFilter(true); syncTab() }
        searchDelay.stop()
    }
    Timer {
        interval: 1800
        repeat: true
        running: viewReady && libraryPage.Window.window && libraryPage.Window.window.active
        onTriggered: refreshControllers()
    }
    Timer {
        id: searchDelay
        interval: 180
        repeat: false
        onTriggered: applyFilter(true)
    }
    // An update replaced the running kernel and its modules are gone, so a
    // controller connected now gets no driver (laptop 2026-11-16).
    property bool kernelModulesMissing: backend.kernelRestart().modulesMissing
    Timer {
        interval: 60000
        repeat: true
        running: true
        onTriggered: kernelModulesMissing = backend.kernelRestart().modulesMissing
    }
    property var systems: []
    property string gameFilter: ""
    property string gameSearch: ""
    property bool boxart: true
    // "Add games": progress text/percent while busy (percent < 0 = no
    // estimate), then the result and the downloads that may be deleted.
    property bool adding: false
    property string addText: ""
    property real addPercent: -1
    property var addOriginals: []
    property var controllers: []
    readonly property var unconfiguredPad: controllers.find(function (c) { return !c.configured }) || null
    property var setupPad: ({})
    // "Play on another device": only when Remote Play is installed and its
    // switch (Control Center → Gaming → Remote Play) is on.
    property bool showRemotePlay: remotePlay.showInGames()

    // The step-by-step setup runs right here (same steps as Control Center).
    function setUpController(pad) {
        controllers = backend.controllers()
        var p = pad || backend.player1Controller()
        if (!p || !p.path) {
            applicationWindow().notify("No controller found. Plug one in, or pair it in Control Center > Bluetooth.", false)
            return
        }
        // One window at a time: the button window would cover the setup.
        reopenButtons = buttonsDialog.visible
        // The system you're looking at: the button window's, else the chosen console's.
        var system = reopenButtons ? buttonsDialog.layout : (consoleFilter !== "" ? backend.buttonLayout(consoleFilter) : null)
        buttonsDialog.close()
        setupDialog.start(p, system)
    }
    property bool reopenButtons: false

    ControllerSetupDialog {
        id: setupDialog
        onFinished: function (ok, message) {
            controllers = backend.controllers()
            if (reopenButtons) { reopenButtons = false; buttonsDialog.changed(); buttonsDialog.open() }
            if (message) applicationWindow().notify(message, ok)
        }
    }

    // Tabs: All, Windows games, Emulators; on Emulators a dropdown picks one
    // console. gameFilter: "" (all), "pc", "emu" (every console) or a
    // console's id. The "(needs a fast PC)" hint stays on the Gaming page.
    property var consoleSystems: {
        var list = []
        for (var i = 0; i < systems.length; i++)
            if (systems[i].id !== "pc" && systems[i].games > 0)
                list.push({ id: systems[i].id, games: systems[i].games,
                            label: systems[i].name.replace(/ \(needs a fast PC\)/, "") + "  " + systems[i].games })
        return list
    }
    readonly property int consoleTotal: consoleSystems.reduce(function (n, s) { return n + s.games }, 0)
    readonly property int pcTotal: allGames.length - consoleTotal
    // Always all three, so Windows games can be found before the first one
    // is added (an empty tab explains how).
    property var gameTabs: [{ id: "", label: "All  " + allGames.length },
                            { id: "pc", label: "Windows games  " + pcTotal },
                            { id: "emu", label: "Emulators  " + consoleTotal }]
    readonly property string tabFilter: gameFilter === "" || gameFilter === "pc" ? gameFilter : "emu"
    // The one console shown, if any ("" on All / Windows games / every console).
    readonly property string consoleFilter: tabFilter === "emu" && gameFilter !== "emu" ? gameFilter : ""
    property bool filterChosen: false

    function filterValid(f) {
        return f === "" || f === "pc" || f === "emu"
               || consoleSystems.some(function (s) { return s.id === f })
    }

    function startAdding(text) {
        adding = true
        addText = text
        addPercent = -1
        addOriginals = []
        addResult.visible = false
    }

    function addGames() {
        if (adding) return
        startAdding("Choose games to add...")
        backend.addGames()
    }

    readonly property var resolutionNames: ({ 1: "Original", 2: "2×", 3: "3×", 4: "4×" })
    property int defaultResolution: 1

    // A game's own 3D resolution (0 = Control Center's). Applies the next
    // time the game starts.
    // The card on screen and the whole list, so a change isn't lost on the
    // next page or search.
    function updateGame(path, key, value) {
        if (gamesByPath[path]) gamesByPath[path][key] = value
        for (var i = 0; i < gameModel.count; i++)
            if (gameModel.get(i).path === path) gameModel.setProperty(i, key, value)
    }

    function setResolution(index, path, value) {
        backend.setGameResolution(path, value)
        updateGame(path, "resolution", value)
        applicationWindow().notify(value === 0 ? "This game follows Control Center's 3D resolution again."
                                   : "3D resolution for this game: " + resolutionNames[value] + ". Close the game and start it again to see it.")
    }

    function addPcGame() {
        if (adding) return
        startAdding("Getting ready to add a PC game...")
        backend.addPcGame()
    }

    // A PC game's own graphics card ("" = Control Center's choice), like
    // the 3D resolution above. Applies the next time the game starts.
    property string defaultGpu: "nvidia"
    readonly property var gpuNames: ({ nvidia: "NVIDIA", builtin: "built-in" })
    function setGpu(index, path, value) {
        backend.setGameGpu(path, value)
        updateGame(path, "gpu", value)
        applicationWindow().notify(value === "" ? "This game follows Control Center's graphics card again."
                                   : "Graphics card for this game: " + gpuNames[value] + ". It applies the next time it starts.")
    }

    function shrinkGame(path, title) {
        if (adding) return
        startAdding("Shrinking " + title + "...")
        backend.shrinkGame(path)
    }

    // Global setup actions now live in Settings, leaving Home and Library
    // free of installation and troubleshooting controls.

    property string gamesSignature: ""
    property bool reloading: false

    function reload() {
        showRemotePlay = remotePlay.showInGames()
        var games = backend.emulationGames()
        // Keep the scroll position on unchanged focus-change rescans.
        var sig = JSON.stringify(games)
        systems = backend.emulationSystems()
        refreshControllers()
        defaultResolution = backend.defaultResolution()
        defaultGpu = backend.defaultGpu()
        boxart = backend.boxartEnabled()
        recentPaths = backend.recentGames()
        if (sig !== gamesSignature) {
            gamesSignature = sig
            // Plain JS objects: the backend's list hands out a new copy of a
            // game on each read, so changes to one (its cover) were lost.
            var list = JSON.parse(sig)
            allGames = list
            var lookup = Object.create(null)
            for (var i = 0; i < list.length; i++) lookup[list[i].path] = list[i]
            gamesByPath = lookup
            if (gameFilter !== "" && (!filterChosen || !filterValid(gameFilter))) {
                // Filtered once, below: twice would lose which game was
                // selected and leave another one in its place.
                reloading = true
                gameFilter = ""
                reloading = false
                pageIndex = 0
            }
            applyFilter(false)
            syncTab()
        } else {
            requestCovers()
        }
    }

    function requestCovers() {
        if (!boxart || (viewMode !== "home" && viewMode !== "library")) return
        var paths = []
        if (viewMode === "home" && featuredGame) paths.push(featuredGame.path)
        for (var i = 0; i < gameModel.count; i++) paths.push(gameModel.get(i).path)
        backend.fetchCoversFor(paths)
    }

    function applyFilter(resetPage) {
        if (!viewReady) return
        if (resetPage) pageIndex = 0
        if (viewMode === "home") {
            var recent = recentPaths.map(function (p) { return gamesByPath[p] })
                                    .filter(function (g) { return !!g })
            hasRecentGames = recent.length > 0
            featuredGame = recent.find(function (g) { return g.playable }) || recent[0]
                           || allGames.find(function (g) { return g.playable }) || allGames[0] || null
            var homeGames = (recent.length ? recent.concat(allGames) : allGames)
            var shown = Object.create(null)
            if (featuredGame) shown[featuredGame.path] = true
            var cards = []
            for (var j = 0; j < homeGames.length && cards.length < 6; j++) {
                if (!shown[homeGames[j].path]) {
                    shown[homeGames[j].path] = true
                    cards.push(homeGames[j])
                }
            }
            fillGrid(cards, resetPage)
            return
        }
        if (viewMode !== "library") {
            gameModel.clear()
            backend.fetchCoversFor([])  // stop downloads nobody is looking at
            return
        }

        var q = gameSearch.trim().toLowerCase()
        // Global search across all systems; filtering never loads cover files.
        var matches = allGames.filter(function (g) {
            return q !== "" ? (g.title + " " + g.system + " " + g.short).toLowerCase().indexOf(q) >= 0
                            : gameFilter === "" || g.systemId === gameFilter
                              || (gameFilter === "emu" && g.systemId !== "pc")
        })
        filteredGames = matches
        filteredCount = matches.length
        pageIndex = Math.min(pageIndex, Math.max(0, Math.ceil(matches.length / pageSize) - 1))
        showPage(resetPage)
    }

    function fillGrid(cards, resetScroll) {
        var oldY = grid.contentY
        var old = gameModel.get(grid.currentIndex)
        var oldPath = old ? old.path : ""
        gameModel.clear()
        for (var i = 0; i < cards.length; i++) gameModel.append(cards[i])
        if (resetScroll) {
            grid.currentIndex = cards.length ? 0 : -1
            grid.positionViewAtBeginning()
        } else {
            // Keep the same game selected, or none if it's gone: Enter must
            // never start another game than the one that was picked.
            grid.currentIndex = cards.findIndex(function (g) { return g.path === oldPath })
            grid.forceLayout()
            grid.contentY = Math.max(grid.originY, Math.min(oldY, grid.originY + Math.max(0, grid.contentHeight - grid.height)))
            if (grid.activeFocus && grid.currentIndex >= 0) grid.positionViewAtIndex(grid.currentIndex, GridView.Contain)
        }
        requestCovers()
    }

    function showPage(resetScroll) {
        var start = pageIndex * pageSize
        fillGrid(filteredGames.slice(start, start + pageSize), resetScroll)
    }

    function turnPage(index) {
        var next = Math.max(0, Math.min(totalPages - 1, index))
        if (pageIndex === next) return
        pageIndex = next
        showPage(true)
    }

    // Set, not bound: clicking a tab breaks a currentIndex binding, after
    // which the highlighted tab and the listed games could disagree.
    // From gameFilter itself: inside onGameFilterChanged the tabFilter and
    // consoleFilter bindings can still hold the old value (seen in testing:
    // the old tab stayed highlighted, the dropdown kept "All consoles").
    function syncTab() {
        var tab = gameFilter === "" || gameFilter === "pc" ? gameFilter : "emu"
        systemTabs.currentIndex = Math.max(0, gameTabs.findIndex(function (t) { return t.id === tab }))
        var console = tab === "emu" && gameFilter !== "emu" ? gameFilter : ""
        consolePicker.currentIndex = Math.max(0, consoleSystems.findIndex(function (s) { return s.id === console }) + 1)
    }

    onGameFilterChanged: { if (viewReady && !reloading) { applyFilter(true); syncTab() } }
    onGameSearchChanged: { if (viewReady) searchDelay.restart() }
    Component.onCompleted: {
        viewReady = true
        reload()
        var start = backend.startWith()
        if (start === "add") addGames()
        else if (start === "shrink" && !adding) {
            startAdding("Shrinking your games...")
            backend.shrinkAll()
        }
        else if (start.indexOf("buttons:") === 0) buttonsDialog.openFor(start.slice(8))
        else if (start === "library") goTo("library")
    }

    // Also rescan when the window comes back to the front (a game added
    // while it was open in the background, or an emulator just installed).
    Connections {
        target: libraryPage.Window.window
        function onActiveChanged() { if (libraryPage.Window.window.active) reload() }
    }

    ListModel { id: gameModel }

    // A system's buttons: which button on your controller does each
    // console button, changed here (a swap, so nothing is doubled). Same
    // settings as Control Center > Gaming > Button layout.
    Kirigami.Dialog {
        id: buttonsDialog
        property string systemId: ""
        property var layout: ({})
        function openFor(id) {
            systemId = id
            changed()
            open()
        }
        function changed() {
            layout = backend.buttonLayout(systemId)
            pad = backend.player1Controller()
        }
        property var pad: ({})
        title: "Controller: " + (layout.name || "").replace(" (needs a fast PC)", "")
        preferredWidth: Kirigami.Units.gridUnit * 24
        maximumWidth: Kirigami.Units.gridUnit * 24
        padding: Kirigami.Units.largeSpacing * 2
        standardButtons: Kirigami.Dialog.Close
        customFooterActions: [
            Kirigami.Action {
                text: "Reset"
                icon.name: "edit-undo"
                visible: buttonsDialog.layout.custom === true
                onTriggered: {
                    backend.resetButtons(buttonsDialog.systemId)
                    buttonsDialog.changed()
                    applicationWindow().notify((buttonsDialog.layout.name || "") + " buttons are back to the usual layout.")
                }
            }
        ]

        ColumnLayout {
            spacing: Kirigami.Units.largeSpacing

            // Your controller first: set it up here before changing buttons.
            RowLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.largeSpacing
                Kirigami.Icon {
                    source: "input-gamepad"
                    Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                    Layout.preferredHeight: Kirigami.Units.iconSizes.medium
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    Controls.Label {
                        Layout.fillWidth: true
                        text: buttonsDialog.pad.name || "No controller found"
                        font.bold: true
                        elide: Text.ElideRight
                    }
                    Controls.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        opacity: 0.7
                        text: !buttonsDialog.pad.name ? "Plug one in, or pair it in Control Center > Bluetooth."
                              : buttonsDialog.pad.configured ? "Set up for games." : "Not set up yet: press Set up and follow the steps."
                        color: buttonsDialog.pad.name && !buttonsDialog.pad.configured ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.textColor
                    }
                }
                Controls.Button {
                    text: buttonsDialog.pad.configured ? "Set up again" : "Set up"
                    icon.name: "input-gamepad"
                    highlighted: !!buttonsDialog.pad.name && !buttonsDialog.pad.configured
                    enabled: !!buttonsDialog.pad.path
                    onClicked: setUpController(buttonsDialog.pad)
                }
            }

            Kirigami.Separator { Layout.fillWidth: true }

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                opacity: 0.75
                text: (buttonsDialog.layout.rows || []).length === 0 ? "This system has no button layout to change."
                      : "Left: the " + (buttonsDialog.layout.name || "console").replace(" (needs a fast PC)", "") + " button. Right: the button you press for it. Picking one that's taken swaps the two."
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: Kirigami.Units.largeSpacing * 2
                rowSpacing: Kirigami.Units.smallSpacing

                Repeater {
                    model: buttonsDialog.layout.rows || []
                    delegate: Controls.Label {
                        Layout.row: index
                        Layout.column: 0
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 7
                        text: modelData.console
                        font.bold: true
                        elide: Text.ElideRight
                    }
                }
                Repeater {
                    model: buttonsDialog.layout.rows || []
                    delegate: Item {
                        Layout.row: index
                        Layout.column: 1
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 12
                        implicitHeight: combo.implicitHeight
                        Controls.Label {
                            anchors.verticalCenter: parent.verticalCenter
                            visible: !modelData.movable
                            text: modelData.yours
                            opacity: 0.7
                        }
                        Controls.ComboBox {
                            id: combo
                            visible: modelData.movable
                            anchors.left: parent.left
                            anchors.right: parent.right
                            wheelEnabled: false
                            model: buttonsDialog.layout.choices || []
                            textRole: "label"
                            currentIndex: Math.max(0, (buttonsDialog.layout.choices || []).findIndex(function (c) { return c.key === modelData.pad }))
                            onActivated: {
                                var choice = buttonsDialog.layout.choices[currentIndex]
                                backend.setButton(buttonsDialog.systemId, modelData.key, choice.key)
                                // Before changed(): that rebuilds this list, and the message got lost.
                                applicationWindow().notify((buttonsDialog.layout.name || "") + " " + modelData.console + " is now " + choice.label
                                                           + " on your controller. Close the game and start it again to use it.")
                                buttonsDialog.changed()
                            }
                        }
                    }
                }
            }

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                visible: !!buttonsDialog.layout.note
                text: buttonsDialog.layout.note || ""
                opacity: 0.75
            }
        }
    }

    Kirigami.Dialog {
        id: remotePlayDialog
        title: "Play on another device"
        preferredWidth: Kirigami.Units.gridUnit * 34
        padding: Kirigami.Units.largeSpacing
        standardButtons: Kirigami.Dialog.Close
        customFooterActions: [
            Kirigami.Action {
                text: "Don't show this here"
                icon.name: "view-hidden"
                tooltip: "Hides this button. Turn it back on in Control Center → Gaming → Remote Play."
                onTriggered: {
                    remotePlay.setShowInGames(false)
                    showRemotePlay = false
                    remotePlayDialog.close()
                }
            },
            Kirigami.Action {
                text: "More settings"
                icon.name: "configure"
                onTriggered: backend.openRemotePlaySetup()
            }
        ]
        // A fixed width: the panel's help text would otherwise ask for a
        // window as wide as its longest paragraph.
        Item {
            implicitWidth: Kirigami.Units.gridUnit * 32
            implicitHeight: remotePlayPanel.implicitHeight
            RemotePlayPanel {
                id: remotePlayPanel
                width: parent.width
                allowInstall: false
                showGamesSwitch: false
            }
        }
    }

    // Adding a PC game ends with this window, not just a line at the top.
    Kirigami.PromptDialog {
        id: pcAddDialog
        property bool ok: true
        property string path: ""
        title: ok ? "Game added" : "Couldn't add the game"
        standardButtons: Kirigami.Dialog.Ok
        customFooterActions: [
            Kirigami.Action {
                text: "Play now"
                icon.name: "media-playback-start"
                visible: pcAddDialog.ok && pcAddDialog.path !== ""
                onTriggered: {
                    pcAddDialog.close()
                    backend.launchGame("pc", pcAddDialog.path)
                }
            }
        ]
    }

    // Right-click > Scan for viruses (Windows games): result window.
    property bool gameScanning: false
    Kirigami.PromptDialog {
        id: scanDialog
        property var report: ({ findings: [] })
        title: report.status === "found" ? "Threat found"
               : report.status === "suspicious" ? "Looks suspicious"
               : report.status === "clean" ? "No known threats found"
               : report.status === "no_scanner" ? "Malware scanner not set up"
               : "Not verified"
        subtitle: report.status === "no_scanner"
                  ? "Install it in Control Center → Security → Malware scan (about 300 MB), then scan again."
                  : (report.summary || "") + (report.status === "found" || report.status === "suspicious"
                     ? "\n\n" + report.findings.map(function (f) {
                           return f.path + "\n   " + (f.severity === "suspicious" ? "Suspicious: " + f.reason + " (" + f.signature + ")"
                                                                               : f.signature) }).join("\n")
                     : report.status === "clean" ? "\nA scan finds known threats only: it isn't a guarantee." : "")
        standardButtons: Kirigami.Dialog.Close
        customFooterActions: [
            Kirigami.Action {
                text: "Move to quarantine"
                icon.name: "security-medium"
                visible: scanDialog.report.status === "found" || scanDialog.report.status === "suspicious"
                onTriggered: {
                    var msgs = []
                    for (var i = 0; i < scanDialog.report.findings.length; i++) {
                        var f = scanDialog.report.findings[i]
                        msgs.push(backend.quarantineFile(f.path, f.signature).message)
                    }
                    scanDialog.close()
                    applicationWindow().notify(msgs.join(" "))
                }
            },
            Kirigami.Action {
                text: "Set up the scanner"
                icon.name: "security-high"
                visible: scanDialog.report.status === "no_scanner"
                onTriggered: { scanDialog.close(); backend.openSecurity() }
            }
        ]
    }

    // Right-click > Uninstall… (Windows games): what goes, with sizes,
    // measured in the background first.
    function sizeText(n) {
        return n >= 1073741824 ? (n / 1073741824).toFixed(1) + " GB" : Math.max(1, Math.round(n / 1048576)) + " MB"
    }
    Kirigami.Dialog {
        id: uninstallDialog
        property var info: ({})
        property bool measuring: true
        property bool working: false
        property string title_: ""
        property string path: ""
        function openFor(forPath, title) {
            path = forPath
            info = {}
            title_ = title
            measuring = true
            working = false
            prefixBox.checked = true
            filesBox.checked = false
            savesBox.checked = true
            open()
            backend.uninstallInfo(path)
        }
        readonly property bool savesAtRisk: (info.saves || []).length > 0 && (prefixBox.checked || filesBox.checked)
        title: "Uninstall " + title_ + "?"
        preferredWidth: Kirigami.Units.gridUnit * 30
        padding: Kirigami.Units.largeSpacing * 2
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: uninstallDialog.working ? "Uninstalling…" : "Uninstall"
                icon.name: "edit-delete"
                enabled: !uninstallDialog.measuring && !uninstallDialog.working && uninstallDialog.info.ok === true
                         && !uninstallDialog.info.running
                onTriggered: {
                    uninstallDialog.working = true
                    backend.uninstallGame(uninstallDialog.path, prefixBox.checked && prefixBox.visible,
                                          filesBox.checked && filesBox.visible, savesBox.checked)
                }
            }
        ]

        ColumnLayout {
            spacing: Kirigami.Units.largeSpacing

            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                visible: uninstallDialog.measuring
                text: "Checking how much space it takes…"
                opacity: 0.75
            }
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                visible: !uninstallDialog.measuring
                text: uninstallDialog.info.ok === false ? uninstallDialog.info.message
                      : uninstallDialog.info.running ? uninstallDialog.title_ + " is running. Close it first, then uninstall it."
                      : "Always removed: the game from your library and from Lutris, its box art and its ReyOS settings."
                color: uninstallDialog.info.running || uninstallDialog.info.ok === false ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
            }
            Controls.CheckBox {
                id: prefixBox
                Layout.fillWidth: true
                visible: !uninstallDialog.measuring && !!uninstallDialog.info.prefix
                text: (uninstallDialog.info.installedInPrefix ? "Delete the installed game and its Windows folder ("
                                                              : "Delete its Windows folder (Wine prefix, ")
                      + sizeText(uninstallDialog.info.prefixSize || 0) + ")"
                Controls.ToolTip.visible: hovered
                Controls.ToolTip.text: uninstallDialog.info.prefix || ""
            }
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                visible: !uninstallDialog.measuring && !!uninstallDialog.info.prefixShared
                text: "Its Windows folder is shared with another game, so it stays."
                opacity: 0.75
            }
            Controls.CheckBox {
                id: filesBox
                Layout.fillWidth: true
                visible: !uninstallDialog.measuring && !!uninstallDialog.info.gameDir
                text: "Also delete the game files (" + sizeText(uninstallDialog.info.gameDirSize || 0) + ")"
            }
            Controls.Label {
                Layout.fillWidth: true
                Layout.leftMargin: Kirigami.Units.gridUnit * 2
                visible: filesBox.visible
                wrapMode: Text.WrapAnywhere
                text: (uninstallDialog.info.gameDir || "").replace(/^\/home\/[^\/]+/, "~")
                opacity: 0.7
            }
            Controls.CheckBox {
                id: savesBox
                Layout.fillWidth: true
                visible: !uninstallDialog.measuring && uninstallDialog.savesAtRisk
                text: "Keep my saves (copied to " + (uninstallDialog.info.savesDir || "").replace(/^\/home\/[^\/]+/, "~") + ")"
            }
            Controls.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                visible: savesBox.visible && !savesBox.checked
                text: "Saves kept in the game's Windows folder or game folder are deleted with it."
                color: Kirigami.Theme.neutralTextColor
            }
        }
    }

    Connections {
        target: backend
        function onGamesChanged() { reload() }
        function onRecentGamesChanged() {
            recentPaths = backend.recentGames()
            if (viewMode === "home") Qt.callLater(function () { if (viewMode === "home") applyFilter(false) })
        }
        function onUninstallInfoReady(info) {
            // A late answer about a game whose window was closed meanwhile
            // must not decide what this window deletes.
            if (info.path !== uninstallDialog.path) return
            uninstallDialog.info = info
            uninstallDialog.measuring = false
        }
        function onUninstallFinished(ok, text) {
            uninstallDialog.close()
            applicationWindow().notify(text, ok)
        }
        function onGameScanFinished(report) {
            gameScanning = false
            scanDialog.report = report
            scanDialog.open()
        }
        function onPcAddFinished(ok, text, path) {
            adding = false
            if (text === "") return  // cancelled in a dialog
            if (ok) chooseConsole("pc")
            pcAddDialog.ok = ok
            pcAddDialog.path = path
            pcAddDialog.subtitle = text
            pcAddDialog.open()
        }
        function onAddProgress(text, percent) {
            addText = text
            addPercent = percent
        }
        function onAddFinished(ok, text, originals) {
            adding = false
            if (text === "") return  // cancelled in the file picker
            addOriginals = originals
            addResult.type = ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
            addResult.text = text + (originals.length > 0 ? " You can delete the original files now; the game stays in the library." : "")
            addResult.visible = true
        }
        function onCoverReady(path, cover) {
            updateGame(path, "cover", cover)
            if (featuredGame && featuredGame.path === path)
                featuredGame = Object.assign({}, featuredGame, { cover: cover })
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Kirigami.Units.largeSpacing

        Controls.TabBar {
            id: mainTabs
            Layout.fillWidth: true
            // Also the arrow keys, which change the tab without a click.
            onCurrentIndexChanged: if (viewReady && currentIndex >= 0) goTo(viewModes[currentIndex])
            Repeater {
                model: [{ id: "home", label: "Home" }, { id: "library", label: "Library" },
                        { id: "consoles", label: "Consoles" }, { id: "settings", label: "Settings" }]
                Controls.TabButton {
                    text: modelData.label
                    onClicked: goTo(modelData.id)
                }
            }
        }

        // Adding a game: unpack, shrink, check. Takes a few minutes per game.
        ColumnLayout {
            visible: adding
            Layout.fillWidth: true
            Controls.Label {
                Layout.fillWidth: true
                text: addText
                wrapMode: Text.Wrap
            }
            // Not Controls.ProgressBar: under the KDE style it repaints the
            // window nonstop (see ReyOSProgressBar.qml).
            ReyOSProgressBar {
                Layout.fillWidth: true
                from: 0
                to: 100
                value: Math.max(0, addPercent)
                indeterminate: addPercent < 0
            }
        }

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: kernelModulesMissing
            type: Kirigami.MessageType.Warning
            text: "Controller drivers can't load until you restart: a system update installed a new Linux kernel."
            actions: [
                Kirigami.Action {
                    text: "Restart now"
                    icon.name: "system-reboot"
                    onTriggered: backend.restartNow()
                }
            ]
        }

        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: viewMode !== "home" && unconfiguredPad !== null
            type: Kirigami.MessageType.Information
            text: unconfiguredPad ? unconfiguredPad.name + " isn't set up for games yet." : ""
            actions: [
                Kirigami.Action {
                    text: "Set up"
                    icon.name: "input-gamepad"
                    onTriggered: setUpController(unconfiguredPad)
                }
            ]
        }

        Kirigami.InlineMessage {
            id: addResult
            Layout.fillWidth: true
            visible: false
            showCloseButton: true
            actions: [
                Kirigami.Action {
                    text: "Delete original files"
                    icon.name: "edit-delete"
                    visible: addOriginals.length > 0
                    onTriggered: {
                        var n = backend.deleteOriginals(addOriginals)
                        applicationWindow().notify(n + (n === 1 ? " original file deleted." : " original files deleted."))
                        addOriginals = []
                        addResult.text = n + (n === 1 ? " original file deleted." : " original files deleted.")
                    }
                }
            ]
        }

        // Home is a compact dashboard; the library's same grid below is
        // limited to six items, never the entire collection.
        GridLayout {
            id: homeDashboard
            visible: viewMode === "home"
            Layout.fillWidth: true
            columns: width > Kirigami.Units.gridUnit * 41 ? 2 : 1
            readonly property bool compact: columns === 1
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.largeSpacing
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredWidth: Kirigami.Units.gridUnit * 30
                Layout.preferredHeight: Kirigami.Units.gridUnit * (homeDashboard.compact ? 7.5 : 9)
                radius: Kirigami.Units.cornerRadius * 2
                color: Kirigami.Theme.alternateBackgroundColor
                RowLayout {
                    anchors.fill: parent
                    anchors.margins: Kirigami.Units.largeSpacing * (homeDashboard.compact ? 1 : 2)
                    spacing: Kirigami.Units.largeSpacing * 2
                    Rectangle {
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 6
                        Layout.fillHeight: true
                        radius: Kirigami.Units.cornerRadius
                        color: Kirigami.Theme.backgroundColor
                        Kirigami.Icon {
                            anchors.centerIn: parent
                            width: Kirigami.Units.iconSizes.huge
                            height: width
                            source: "applications-games"
                            visible: featureCover.status !== Image.Ready
                        }
                        Image {
                            id: featureCover
                            anchors.fill: parent
                            source: featuredGame && featuredGame.cover ? "file://" + featuredGame.cover : ""
                            fillMode: Image.PreserveAspectFit
                            sourceSize.width: 240
                            sourceSize.height: 320
                            asynchronous: true
                            cache: false
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing
                        Controls.Label {
                            Layout.fillWidth: true
                            text: hasRecentGames ? "Recently launched" : "Your game library"
                            font.bold: true
                            color: Kirigami.Theme.highlightColor
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            text: featuredGame ? featuredGame.title : "Ready to play"
                            font.pointSize: Kirigami.Theme.defaultFont.pointSize * 1.55
                            font.bold: true
                            wrapMode: Text.Wrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            text: featuredGame ? featuredGame.system.replace(/ \(needs a fast PC\)/, "") : "Add your first game in Settings."
                            wrapMode: Text.Wrap
                            elide: Text.ElideRight
                            maximumLineCount: 2
                            opacity: 0.75
                        }
                        RowLayout {
                            Controls.Button {
                                text: featuredGame ? "Play" : "Add games"
                                highlighted: true
                                icon.name: featuredGame ? "media-playback-start" : "list-add"
                                enabled: !featuredGame || featuredGame.playable
                                onClicked: {
                                    if (featuredGame) backend.launchGame(featuredGame.systemId, featuredGame.path)
                                    else goTo("settings")
                                }
                            }
                            Controls.Button {
                                text: "Library"
                                flat: true
                                icon.name: "view-grid"
                                onClicked: goTo("library")
                            }
                        }
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredWidth: Kirigami.Units.gridUnit * 16
                // Tall enough for its text, whatever the font or pad count.
                Layout.preferredHeight: homeDashboard.compact
                    ? padInfo.implicitHeight + Kirigami.Units.largeSpacing * 2
                    : Math.max(Kirigami.Units.gridUnit * 9, padInfo.implicitHeight + Kirigami.Units.largeSpacing * 4)
                radius: Kirigami.Units.cornerRadius * 2
                color: Kirigami.Theme.alternateBackgroundColor
                RowLayout {
                    anchors.fill: parent
                    anchors.margins: Kirigami.Units.largeSpacing * (homeDashboard.compact ? 1 : 2)
                    spacing: Kirigami.Units.largeSpacing
                    Kirigami.Icon {
                        Layout.preferredWidth: homeDashboard.compact ? Kirigami.Units.iconSizes.medium : Kirigami.Units.iconSizes.huge
                        Layout.preferredHeight: width
                        source: "input-gamepad"
                        color: controllers.length ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.disabledTextColor
                    }
                    ColumnLayout {
                        id: padInfo
                        Layout.fillWidth: true
                        spacing: 3
                        Controls.Label {
                            Layout.fillWidth: true
                            text: controllers.length ? controllers.length + (controllers.length === 1 ? " controller connected" : " controllers connected") : "No controller connected"
                            color: controllers.length ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.textColor
                            font.bold: true
                            elide: Text.ElideRight
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            text: controllers.length ? controllers.slice(0, 3).map(function (c) { return c.name }).join(homeDashboard.compact ? ", " : "\n") +
                                  (controllers.length > 3 ? (homeDashboard.compact ? ", +" : "\n+") + (controllers.length - 3) + " more" : "") : "Pair a Bluetooth controller or plug it in."
                            wrapMode: Text.Wrap
                            maximumLineCount: homeDashboard.compact ? 1 : 4
                            elide: Text.ElideRight
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            visible: unconfiguredPad !== null
                            text: "Setup needed"
                            color: Kirigami.Theme.neutralTextColor
                        }
                        Controls.Button {
                            visible: !homeDashboard.compact
                            text: "Controller settings"
                            icon.name: "configure"
                            flat: true
                            onClicked: goTo("settings")
                        }
                    }
                    Controls.Button {
                        visible: homeDashboard.compact
                        text: "Settings"
                        Accessible.name: "Controller settings"
                        icon.name: "configure"
                        flat: true
                        onClicked: goTo("settings")
                    }
                }
            }
        }

        RowLayout {
            visible: viewMode === "home" && allGames.length > 0
            Layout.fillWidth: true
            Kirigami.Heading {
                Layout.fillWidth: true
                level: 2
                text: hasRecentGames ? "Jump back in" : "Your games"
            }
            Controls.Button {
                text: "View library"
                flat: true
                icon.name: "go-next"
                onClicked: goTo("library")
            }
        }

        Controls.ScrollView {
            id: consolesScroll
            visible: viewMode === "consoles"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth
            ColumnLayout {
                width: consolesScroll.availableWidth
                spacing: Kirigami.Units.largeSpacing
                Kirigami.Heading { level: 2; text: "Consoles" }
                GridLayout {
                    Layout.fillWidth: true
                    columns: Math.max(1, Math.floor(width / (Kirigami.Units.gridUnit * 15)))
                    columnSpacing: Kirigami.Units.largeSpacing
                    rowSpacing: Kirigami.Units.largeSpacing
                    Repeater {
                        model: systems
                        delegate: Controls.Button {
                            Layout.fillWidth: true
                            Layout.preferredHeight: Kirigami.Units.gridUnit * 5
                            text: modelData.name.replace(/ \(needs a fast PC\)/, "") + "\n" + modelData.games +
                                  (modelData.games === 1 ? " game" : " games")
                            icon.name: modelData.id === "pc" ? "computer" : "input-gamepad"
                            onClicked: {
                                if (modelData.games || modelData.id === "pc") chooseConsole(modelData.id)
                                else goTo("settings")
                            }
                        }
                    }
                }
                Controls.Button {
                    text: "Manage emulators"
                    icon.name: "configure"
                    onClicked: goTo("settings")
                }
            }
        }

        Controls.ScrollView {
            id: prefsScroll
            visible: viewMode === "settings"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth
            ColumnLayout {
                width: prefsScroll.availableWidth
                spacing: Kirigami.Units.largeSpacing
                Kirigami.Heading { level: 2; text: "Game library" }
                Controls.Frame {
                    Layout.fillWidth: true
                    ColumnLayout {
                        anchors.fill: parent
                        Controls.Label { Layout.fillWidth: true; text: "Import PC and console games"; font.bold: true }
                        Flow {
                            Layout.fillWidth: true
                            Layout.preferredHeight: implicitHeight
                            spacing: Kirigami.Units.smallSpacing
                            Controls.Button {
                                text: "Add PC game…"
                                icon.name: "applications-games"
                                highlighted: true
                                enabled: !adding
                                onClicked: addPcGame()
                            }
                            Controls.Button {
                                text: "Add console games…"
                                icon.name: "list-add"
                                enabled: !adding
                                onClicked: addGames()
                            }
                            Controls.Button {
                                text: "Open games folder"
                                icon.name: "folder-open"
                                onClicked: backend.openGamesFolder("")
                            }
                            Controls.Button {
                                text: "Refresh library"
                                icon.name: "view-refresh"
                                onClicked: { gamesSignature = ""; reload(); applicationWindow().notify("Game library refreshed.", true) }
                            }
                        }
                        Controls.Switch {
                            text: "Download game covers"
                            checked: boxart
                            onToggled: {
                                boxart = checked
                                backend.setBoxart(checked)
                            }
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            wrapMode: Text.Wrap
                            opacity: 0.75
                            text: "Covers are looked up by game name for the games on the current page: on thumbnails.libretro.com, and on lutris.net for Windows games. Your own cover image with the same name as the game (next to it, or in ~/Games/Covers/<system>/) is always used first."
                        }
                    }
                }
                Kirigami.Heading { level: 2; text: "Emulators & performance" }
                Controls.Frame {
                    Layout.fillWidth: true
                    ColumnLayout {
                        anchors.fill: parent
                        Controls.Label {
                            Layout.fillWidth: true
                            text: "Install emulators, manage BIOS files, change the game storage location, resolution, graphics card, Steam, GameMode and MangoHud in Gaming Setup."
                            wrapMode: Text.Wrap
                        }
                        Flow {
                            Layout.fillWidth: true
                            Layout.preferredHeight: implicitHeight
                            spacing: Kirigami.Units.smallSpacing
                            Controls.Button { text: "Gaming setup"; icon.name: "configure"; onClicked: backend.openSetup() }
                            Controls.Button { text: "Lutris settings"; icon.name: "applications-games"; onClicked: backend.openLutris() }
                        }
                    }
                }
                Kirigami.Heading { level: 2; text: "Controllers" }
                Controls.Frame {
                    Layout.fillWidth: true
                    ColumnLayout {
                        anchors.fill: parent
                        Controls.Label {
                            Layout.fillWidth: true
                            text: controllers.length ? controllers.length + " connected" : "No controller connected"
                            color: controllers.length ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.textColor
                            font.bold: true
                        }
                        Repeater {
                            model: controllers
                            RowLayout {
                                Layout.fillWidth: true
                                Kirigami.Icon {
                                    source: "input-gamepad"
                                    Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                                    Layout.preferredHeight: width
                                }
                                Controls.Label {
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    text: modelData.name + (modelData.configured ? " — ready" : " — setup needed")
                                }
                                Controls.Button {
                                    text: modelData.configured ? "Set up again" : "Set up"
                                    onClicked: setUpController(modelData)
                                }
                            }
                        }
                        Controls.Button {
                            text: "Controller layouts and Bluetooth"
                            icon.name: "configure"
                            onClicked: backend.openSetup()
                        }
                    }
                }
                Kirigami.Heading { level: 2; text: "Remote Play" }
                Controls.Frame {
                    Layout.fillWidth: true
                    ColumnLayout {
                        anchors.fill: parent
                        Controls.Label {
                            Layout.fillWidth: true
                            text: "Stream games running on this PC to a TV, phone or tablet with Sunshine and Moonlight."
                            wrapMode: Text.Wrap
                        }
                        Controls.Button {
                            text: showRemotePlay ? "Play on another device…" : "Remote Play setup"
                            icon.name: "video-display"
                            onClicked: {
                                if (showRemotePlay) { remotePlayDialog.open(); remotePlayPanel.refresh() }
                                else backend.openRemotePlaySetup()
                            }
                        }
                    }
                }
            }
        }

        RowLayout {
            visible: viewMode === "library"
            Layout.fillWidth: true
            spacing: Kirigami.Units.largeSpacing
            Kirigami.SearchField {
                Layout.fillWidth: true
                placeholderText: "Search all games..."
                text: gameSearch
                onTextChanged: gameSearch = text
            }
            Controls.Label {
                text: allGames.length + " games"
                opacity: 0.75
            }
            Controls.Button {
                // The chosen console's folder, or the Windows games folder.
                icon.name: "folder-open"
                text: libraryPage.width > 620 ? "Open folder" : ""
                Accessible.name: "Open games folder"
                Controls.ToolTip.visible: hovered && text === ""
                Controls.ToolTip.text: "Open games folder"
                onClicked: backend.openGamesFolder(gameFilter === "emu" ? "" : gameFilter)
            }
            Controls.Button {
                icon.name: "view-refresh"
                text: "Refresh"
                onClicked: { gamesSignature = ""; reload() }
            }
        }

        // All, Windows games, Emulators.
        Controls.TabBar {
            id: systemTabs
            visible: viewMode === "library" && allGames.length > 0 && gameSearch === ""
            Layout.fillWidth: true
            // Arrow keys change the tab without a click.
            onCurrentIndexChanged: {
                if (!viewReady || currentIndex < 0) return
                var id = gameTabs[currentIndex].id
                if (id !== (gameFilter === "" || gameFilter === "pc" ? gameFilter : "emu")) {
                    filterChosen = true
                    gameFilter = id
                }
            }
            Repeater {
                // A count, not gameTabs: new game counts would rebuild the
                // buttons and move the current tab.
                model: 3
                Controls.TabButton {
                    text: gameTabs[index].label
                    width: implicitWidth
                    onClicked: { filterChosen = true; gameFilter = gameTabs[index].id }
                }
            }
        }

        // Emulators: every console, or one picked here.
        RowLayout {
            visible: viewMode === "library" && gameSearch === "" && consoleSystems.length > 0 && tabFilter === "emu"
            spacing: Kirigami.Units.largeSpacing
            Controls.Label { text: "Console:" }
            Controls.ComboBox {
                id: consolePicker
                Layout.preferredWidth: Kirigami.Units.gridUnit * 16
                model: [{ id: "emu", label: "All consoles  " + consoleTotal }].concat(consoleSystems)
                textRole: "label"
                onActivated: function (i) { filterChosen = true; gameFilter = model[i].id }
            }
        }

        // In an Item that takes the free space: the message alone doesn't
        // grow, and the layout then spread the rows above it apart.
        Item {
            visible: (viewMode === "library" || viewMode === "home") && allGames.length === 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            Kirigami.PlaceholderMessage {
                anchors.centerIn: parent
                width: parent.width - Kirigami.Units.gridUnit * 4
                // No room for the icon under Home's cards in a small window.
                icon.name: parent.height > Kirigami.Units.gridUnit * 14 ? "input-gaming" : ""
                text: "No games yet"
                explanation: systems.some(function (s) { return s.installed })
                             ? "Open Settings to add PC or console games, or put them in the folder for their system under ~/Games/ROMs, then refresh the library."
                             : "First pick the systems you want to play in Control Center > Gaming, then put your games under ~/Games/ROMs."
                helpfulAction: Kirigami.Action {
                    text: "Game settings"
                    icon.name: "configure"
                    onTriggered: goTo("settings")
                }
            }
        }

        // The same for an empty Windows games tab.
        Item {
            visible: viewMode === "library" && allGames.length > 0 && gameModel.count === 0 && gameSearch === "" && gameFilter === "pc"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Kirigami.PlaceholderMessage {
                anchors.centerIn: parent
                width: parent.width - Kirigami.Units.gridUnit * 4
                icon.name: "applications-games"
                text: "No Windows games yet"
                explanation: "Add a game's installer (setup.exe) or the .exe of a game that's already installed. ReyOS sets up Lutris and Proton for you, with GameMode, the overlay and the right graphics card."
                helpfulAction: Kirigami.Action {
                    text: "Add PC game…"
                    icon.name: "list-add"
                    enabled: !adding
                    onTriggered: addPcGame()
                }
            }
        }

        Controls.Label {
            visible: viewMode === "library" && allGames.length > 0 && gameModel.count === 0 && !(gameSearch === "" && gameFilter === "pc")
            Layout.fillWidth: true
            opacity: 0.7
            text: gameSearch !== "" ? "No games match \"" + gameSearch + "\"." : "No games here."
        }

        Item {
            Layout.fillHeight: true
            visible: viewMode === "home" && allGames.length > 0 && gameModel.count === 0
        }

        GridView {
            id: grid
            visible: (viewMode === "library" || viewMode === "home") && gameModel.count > 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: gameModel
            readonly property int columns: Math.max(1, Math.floor(width / (Kirigami.Units.gridUnit * 8.5)))
            cellWidth: Math.floor(width / columns)
            readonly property real fullCellHeight: Math.min(cellWidth * 1.20, Kirigami.Units.gridUnit * 14) + Kirigami.Units.gridUnit * 3.5
            // Home in a small window: shorter cards, so a whole row fits.
            cellHeight: viewMode === "home" ? Math.min(fullCellHeight, Math.max(Kirigami.Units.gridUnit * 8, height)) : fullCellHeight
            // GridView creates only visible delegates; the model itself is
            // capped at 48 games, even for a library with thousands of ROMs.
            cacheBuffer: cellHeight
            activeFocusOnTab: true
            function launchCurrent() {
                if (currentIndex >= 0 && currentIndex < gameModel.count) {
                    var g = gameModel.get(currentIndex)
                    if (g.playable) backend.launchGame(g.systemId, g.path)
                }
            }
            Keys.onReturnPressed: launchCurrent()
            Keys.onEnterPressed: launchCurrent()
            Keys.onPressed: function (event) {
                if (event.key === Qt.Key_Menu || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier))) {
                    if (currentItem) currentItem.openMenu(false)
                    event.accepted = true
                }
            }
            Controls.ScrollBar.vertical: Controls.ScrollBar {}

            delegate: Item {
                width: grid.cellWidth
                height: grid.cellHeight
                // Made when it's first opened: a menu for every card made each
                // page change freeze the window for most of a second.
                property var gameMenu: null
                function openMenu(atMouse) {
                    // New each time: it only holds what this game can do now.
                    if (gameMenu) gameMenu.destroy()
                    gameMenu = gameMenuComponent.createObject(card)
                    if (atMouse) gameMenu.popup()
                    else gameMenu.popup(card, card.width / 4, card.height / 4)
                }
                Accessible.role: Accessible.Button
                Accessible.name: model.title + ", " + model.system.replace(/ \(needs a fast PC\)/, "")
                                 + (model.playable ? "" : ", emulator not installed")
                Accessible.focusable: true
                Accessible.focused: grid.activeFocus && grid.currentIndex === index
                Accessible.selected: grid.currentIndex === index
                Accessible.onPressAction: if (model.playable) backend.launchGame(model.systemId, model.path)

                Rectangle {
                    id: card
                    anchors.fill: parent
                    anchors.margins: Kirigami.Units.smallSpacing
                    radius: Kirigami.Units.cornerRadius * 2
                    color: hover.containsMouse || (grid.activeFocus && grid.currentIndex === index)
                           ? Kirigami.Theme.hoverColor : Kirigami.Theme.alternateBackgroundColor
                    border.width: grid.activeFocus && grid.currentIndex === index ? 2 : 0
                    border.color: Kirigami.Theme.highlightColor
                    opacity: model.playable ? 1 : 0.6

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: Kirigami.Units.smallSpacing
                        spacing: Kirigami.Units.smallSpacing

                        Item {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.minimumHeight: 1

                            // Placeholder until (or unless) box art is found.
                            Rectangle {
                                anchors.fill: parent
                                radius: Kirigami.Units.cornerRadius
                                visible: cover.status !== Image.Ready
                                color: Kirigami.Theme.backgroundColor
                                border.color: Kirigami.Theme.disabledTextColor
                                border.width: 1
                                ColumnLayout {
                                    anchors.centerIn: parent
                                    width: parent.width - Kirigami.Units.largeSpacing * 2
                                    Controls.Label {
                                        Layout.alignment: Qt.AlignHCenter
                                        text: model.short
                                        font.bold: true
                                        font.pointSize: Kirigami.Theme.defaultFont.pointSize * 2
                                        color: Kirigami.Theme.highlightColor
                                    }
                                    Controls.Label {
                                        Layout.fillWidth: true
                                        horizontalAlignment: Text.AlignHCenter
                                        wrapMode: Text.Wrap
                                        maximumLineCount: 4
                                        elide: Text.ElideRight
                                        text: model.title
                                        opacity: 0.8
                                    }
                                }
                            }
                            Image {
                                id: cover
                                anchors.fill: parent
                                source: model.cover ? "file://" + model.cover : ""
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                                sourceSize.width: Math.min(480, Math.ceil(width * 1.5))
                                sourceSize.height: Math.min(640, Math.ceil(height * 1.5))
                                cache: false
                                smooth: true
                            }
                            // Text, not a theme icon: "window" isn't in every icon
                            // theme and drew nothing on the ReyOS theme.
                            Rectangle {
                                visible: model.windowed
                                anchors.top: parent.top
                                anchors.right: parent.right
                                anchors.margins: Kirigami.Units.smallSpacing
                                width: windowedLabel.implicitWidth + Kirigami.Units.largeSpacing
                                height: windowedLabel.implicitHeight + Kirigami.Units.smallSpacing
                                radius: height / 2
                                color: Qt.rgba(0, 0, 0, 0.7)
                                Controls.Label {
                                    id: windowedLabel
                                    anchors.centerIn: parent
                                    text: "In a window"
                                    color: "white"
                                    font.pointSize: Kirigami.Theme.smallFont.pointSize
                                }
                            }
                            Rectangle {
                                anchors.centerIn: parent
                                width: Kirigami.Units.iconSizes.huge
                                height: width
                                radius: width / 2
                                color: Qt.rgba(0, 0, 0, 0.55)
                                visible: hover.containsMouse && model.playable
                                Kirigami.Icon {
                                    anchors.centerIn: parent
                                    width: Kirigami.Units.iconSizes.medium
                                    height: width
                                    source: "media-playback-start"
                                    color: "white"
                                }
                            }
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            text: model.title
                            font.bold: true
                            wrapMode: Text.Wrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            visible: true
                            text: model.playable ? model.short : "Emulator not installed"
                            opacity: 0.7
                            elide: Text.ElideRight
                        }
                    }

                    MouseArea {
                        id: hover
                        anchors.fill: parent
                        hoverEnabled: true
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        cursorShape: model.playable ? Qt.PointingHandCursor : Qt.ArrowCursor
                        onClicked: function(mouse) {
                            if (mouse.button === Qt.RightButton) openMenu(true)
                            else if (model.playable) backend.launchGame(model.systemId, model.path)
                        }
                        onPressAndHold: openMenu(true)
                    }
                    Component {
                        id: gameMenuComponent
                        Controls.Menu {
                            // Systems without a 3D resolution (NES, SNES...) don't get the submenu.
                            Component.onCompleted: {
                                if (!model.has3d) removeMenu(resolutionMenu)
                                if (!model.nvidiaAvailable) removeMenu(gpuMenu)
                                // Taken out, not hidden: the arrow keys stop on hidden entries too.
                                if (!model.shrinkable) removeItem(shrinkItem)
                                if (model.systemId !== "pc") removeItem(scanItem)
                                if (model.systemId !== "pc") removeItem(lutrisItem)
                                if (model.gamepadList !== true) removeItem(anyPadItem)
                                if (model.systemId !== "pc") removeItem(uninstallItem)
                                if (model.systemId === "pc") removeItem(windowItem)
                            }
                            width: Kirigami.Units.gridUnit * 17
                            Controls.MenuItem {
                                text: "Play"
                                icon.name: "media-playback-start"
                                enabled: model.playable
                                onTriggered: backend.launchGame(model.systemId, model.path)
                            }
                            Controls.MenuItem {
                                // Not for games that are already shrunk.
                                id: shrinkItem
                                text: "Shrink to save space"
                                icon.name: "package-x-generic"
                                enabled: !adding
                                onTriggered: shrinkGame(model.path, model.title)
                            }
                            Controls.Menu {
                                id: resolutionMenu
                                title: "3D resolution" + (model.resolution > 0 ? ": " + resolutionNames[model.resolution] : "")
                                enabled: model.resolutionSettable
                                Controls.MenuItem {
                                    text: "Same as Control Center (" + resolutionNames[defaultResolution] + ")"
                                    checkable: true
                                    checked: model.resolution === 0
                                    onTriggered: setResolution(index, model.path, 0)
                                }
                                Controls.MenuSeparator {}
                                Controls.MenuItem { text: "Original (fastest)"; checkable: true; checked: model.resolution === 1; onTriggered: setResolution(index, model.path, 1) }
                                Controls.MenuItem { text: "2×"; checkable: true; checked: model.resolution === 2; onTriggered: setResolution(index, model.path, 2) }
                                Controls.MenuItem { text: "3×"; checkable: true; checked: model.resolution === 3; onTriggered: setResolution(index, model.path, 3) }
                                Controls.MenuItem { text: "4× (sharpest)"; checkable: true; checked: model.resolution === 4; onTriggered: setResolution(index, model.path, 4) }
                            }
                            // PC (Windows) games: graphics card and Lutris
                            // instead of console buttons and the window switch.
                            Controls.Menu {
                                id: gpuMenu
                                width: Kirigami.Units.gridUnit * 19
                                title: "Graphics card" + (model.gpu !== "" ? ": " + gpuNames[model.gpu] : "")
                                Controls.MenuItem {
                                    text: "Same as Control Center (" + gpuNames[defaultGpu] + ")"
                                    checkable: true
                                    checked: model.gpu === ""
                                    onTriggered: setGpu(index, model.path, "")
                                }
                                Controls.MenuSeparator {}
                                Controls.MenuItem { text: "NVIDIA graphics card (faster)"; checkable: true; checked: model.gpu === "nvidia"; onTriggered: setGpu(index, model.path, "nvidia") }
                                Controls.MenuItem { text: "Built-in graphics (cooler, longer battery)"; checkable: true; checked: model.gpu === "builtin"; onTriggered: setGpu(index, model.path, "builtin") }
                            }
                            Controls.MenuItem {
                                id: scanItem
                                text: gameScanning ? "Scanning for viruses…" : "Scan for viruses"
                                icon.name: "security-high"
                                enabled: !gameScanning
                                onTriggered: {
                                    gameScanning = true
                                    applicationWindow().notify("Scanning " + model.title + " for viruses… this can take a few minutes.")
                                    backend.scanGame(model.path)
                                }
                            }
                            Controls.MenuItem {
                                id: lutrisItem
                                text: "Open in Lutris (more settings)"
                                icon.name: "configure"
                                onTriggered: backend.openLutris()
                            }
                            // Old Ubisoft games only take the pads on their own list.
                            Controls.MenuItem {
                                id: anyPadItem
                                text: "Let any controller work"
                                icon.name: "input-gamepad"
                                onTriggered: {
                                    var r = backend.turnOffGamepadList(model.path)
                                    applicationWindow().notify(r.message, r.ok)
                                    if (r.ok) updateGame(model.path, "gamepadList", false)
                                }
                            }
                            Controls.MenuItem {
                                text: "Controller buttons…"
                                icon.name: "input-gamepad"
                                onTriggered: buttonsDialog.openFor(model.systemId)
                            }
                            Controls.MenuItem {
                                id: uninstallItem
                                text: "Uninstall…"
                                icon.name: "edit-delete"
                                onTriggered: uninstallDialog.openFor(model.path, model.title)
                            }
                            // Not for PC games: Proton's virtual desktop fills the
                            // screen anyway (tested); a real window needs gamescope.
                            Controls.MenuItem {
                                id: windowItem
                                text: "Always play this game in a window"
                                checkable: true
                                checked: model.windowed
                                onToggled: {
                                    backend.setGameWindowed(model.path, checked)
                                    applicationWindow().notify(checked ? model.title + " will open in a window." : model.title + " no longer opens in a window.")
                                    updateGame(model.path, "windowed", checked)
                                }
                            }
                        }
                    }
                }
            }
        }

        RowLayout {
            visible: viewMode === "library" && filteredCount > 0
            Layout.fillWidth: true
            Controls.Label {
                Layout.fillWidth: true
                elide: Text.ElideRight
                text: (pageIndex * pageSize + 1) + "–" + Math.min(filteredCount, (pageIndex + 1) * pageSize)
                      + " of " + filteredCount + " games"
            }
            Controls.Button {
                text: libraryPage.width > 620 ? "Previous" : ""
                Accessible.name: "Previous page"
                icon.name: "go-previous"
                enabled: pageIndex > 0
                onClicked: turnPage(pageIndex - 1)
            }
            Controls.SpinBox {
                from: 1
                to: totalPages
                value: pageIndex + 1
                editable: true
                onValueModified: turnPage(value - 1)
                Accessible.name: "Page number"
            }
            Controls.Label { text: "/ " + totalPages }
            Controls.Button {
                text: libraryPage.width > 620 ? "Next" : ""
                Accessible.name: "Next page"
                icon.name: "go-next"
                enabled: pageIndex + 1 < totalPages
                onClicked: turnPage(pageIndex + 1)
            }
        }
    }
}
