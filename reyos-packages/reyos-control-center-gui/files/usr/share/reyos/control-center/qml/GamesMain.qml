import QtQuick
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: gamesWindow
    title: "ReyOS Games"
    width: Kirigami.Units.gridUnit * 60
    height: Kirigami.Units.gridUnit * 40
    minimumWidth: Kirigami.Units.gridUnit * 29
    minimumHeight: Kirigami.Units.gridUnit * 28

    pageStack.initialPage: GameLibraryPage { id: library }
    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.ToolBar

    // Same change popup as Control Center.
    function notify(message, ok) { changePopup.show(message, ok) }

    ReyOSChangePopup { id: changePopup }

    PadNavigation {
        id: padNavigation
        page: library
        grid: library.gamesGrid
        targetWindow: gamesWindow
    }

    footer: Controls.ToolBar {
        visible: padNavigation.used && library.controllers.length > 0
        height: visible ? implicitHeight : 0
        contentItem: Controls.Label {
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            readonly property var names: ({
                playstation: ["✕", "○", "Options", "L1 / R1"],
                nintendo: ["A", "B", "+", "L / R"],
                xbox: ["A", "B", "Menu", "LB / RB"]
            })[library.controllers.length ? library.controllers[0].brand : ""]
                || ["Bottom button", "Right button", "Start", "Shoulder buttons"]
            text: names[0] + "  Select      " + names[1] + "  Back      " + names[2] + "  Game options      " + names[3] + "  Change tab"
        }
    }

    Connections {
        target: backend
        function onMessage(ok, text) { gamesWindow.notify(text, ok) }
    }
}
