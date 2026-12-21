import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

// Step dots + title + subtitle at the top of every wizard page.
ColumnLayout {
    id: header
    property int step: 0
    property string title: ""
    property string subtitle: ""
    readonly property var steps: ["Welcome", "Look", "Apps", "Drivers", "Backup", "Install"]

    Layout.fillWidth: true
    spacing: Kirigami.Units.smallSpacing

    RowLayout {
        spacing: Kirigami.Units.smallSpacing
        Layout.bottomMargin: Kirigami.Units.largeSpacing
        Accessible.role: Accessible.StaticText
        Accessible.name: "Step " + (header.step + 1) + " of " + header.steps.length + ": " + header.steps[header.step]

        Repeater {
            model: header.steps
            delegate: RowLayout {
                required property string modelData
                required property int index
                spacing: Kirigami.Units.smallSpacing
                Rectangle {
                    visible: index > 0
                    width: 18; height: 2; radius: 1
                    color: index <= header.step ? ReyOSStyle.accent : ReyOSStyle.border
                }
                Rectangle {
                    width: 22; height: 22; radius: 11
                    color: index < header.step ? ReyOSStyle.accent : "transparent"
                    border.width: 2
                    border.color: index <= header.step ? ReyOSStyle.accent : ReyOSStyle.border
                    Text {
                        anchors.centerIn: parent
                        text: index < header.step ? "✓" : (index + 1)
                        font.pixelSize: 11
                        font.bold: true
                        color: index < header.step ? ReyOSStyle.textOnAccent : (index === header.step ? ReyOSStyle.accent : ReyOSStyle.muted)
                    }
                }
                Controls.Label {
                    text: modelData
                    visible: index === header.step
                    color: ReyOSStyle.accent
                    font.bold: true
                }
            }
        }
    }

    Controls.Label {
        text: header.title
        font.pointSize: 20
        font.bold: true
        color: ReyOSStyle.text
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
    }
    Controls.Label {
        visible: text !== ""
        text: header.subtitle
        color: ReyOSStyle.muted
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
    }
}
