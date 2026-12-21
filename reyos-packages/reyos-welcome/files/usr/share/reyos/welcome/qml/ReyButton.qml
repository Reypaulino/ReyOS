import QtQuick
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

// ReyOS-styled button. The KDE desktop style drew plain white buttons on the
// dark Welcome pages, and flat buttons as near-invisible dark text.
// kind: "primary" (accent fill), "secondary" (outlined), "link" (text only).
Controls.Button {
    id: control
    property string kind: "secondary"

    padding: Kirigami.Units.largeSpacing
    leftPadding: kind === "link" ? Kirigami.Units.smallSpacing : Kirigami.Units.largeSpacing * 2
    rightPadding: leftPadding
    implicitHeight: Math.max(36, contentItem.implicitHeight + topPadding + bottomPadding)
    font.bold: kind === "primary"
    hoverEnabled: true

    contentItem: Item {
      implicitWidth: contentRow.implicitWidth
      implicitHeight: contentRow.implicitHeight
      Row {
        id: contentRow
        anchors.centerIn: parent
        spacing: Kirigami.Units.smallSpacing
        Kirigami.Icon {
            visible: control.icon.name !== ""
            source: control.icon.name
            width: Kirigami.Units.iconSizes.small
            height: width
            anchors.verticalCenter: parent.verticalCenter
            color: label.color
        }
        Text {
            id: label
            text: control.text
            font: control.font
            color: !control.enabled ? Qt.rgba(ReyOSStyle.text.r, ReyOSStyle.text.g, ReyOSStyle.text.b, 0.4)
                 : control.kind === "primary" ? ReyOSStyle.textOnAccent
                 : control.kind === "link" ? (control.hovered ? ReyOSStyle.text : ReyOSStyle.accent)
                 : ReyOSStyle.text
            verticalAlignment: Text.AlignVCenter
            anchors.verticalCenter: parent.verticalCenter
        }
      }
    }

    background: Rectangle {
        radius: 8
        color: control.kind === "primary"
               ? (control.down ? Qt.darker(ReyOSStyle.accent, 1.2) : control.hovered ? Qt.lighter(ReyOSStyle.accent, 1.12) : ReyOSStyle.accent)
               : control.kind === "link" ? "transparent"
               : (control.down ? ReyOSStyle.border : control.hovered ? ReyOSStyle.surfaceHover : ReyOSStyle.surface)
        opacity: control.enabled ? 1 : 0.5
        border.width: control.visualFocus ? 2 : (control.kind === "secondary" ? 1 : 0)
        border.color: control.visualFocus ? ReyOSStyle.text : ReyOSStyle.border
    }
}
