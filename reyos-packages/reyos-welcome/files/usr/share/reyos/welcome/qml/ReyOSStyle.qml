pragma Singleton
import QtQuick

QtObject {
    readonly property color bg: "#15110E"
    // Falls back to the copper literal when no context property is set
    // (e.g. loaded standalone under qmlscene outside the real app).
    readonly property color accent: (typeof reyosAccentColor !== "undefined" && reyosAccentColor) ? reyosAccentColor : "#C97932"
    readonly property color text: "#FFF3E6"
    // Cards, inputs and the secondary button sit one step above bg.
    readonly property color surface: "#211A15"
    readonly property color surfaceHover: "#2B221B"
    readonly property color border: "#3A2F27"
    readonly property color muted: "#BFB2A5"   // 7.9:1 on bg, readable secondary text
    readonly property color textOnAccent: "#1A120C"
    readonly property int radius: 10
}
