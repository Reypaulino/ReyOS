import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

// One selectable app: icon, name, short description and a check mark.
// A real button (Tab, Space, screen readers) reporting a checkbox role.
Controls.AbstractButton {
    id: card
    property string label: ""
    property string desc: ""
    property string iconName: ""
    // Apps that aren't installed yet usually have no icon in the theme.
    property string fallbackIcon: "package-x-generic"
    property string badge: ""

    // Not checkable: "checked" stays bound to the page model, so presets can
    // change it; a click asks the page to flip it instead.
    checkable: false
    hoverEnabled: true
    implicitHeight: 64
    Accessible.role: Accessible.CheckBox
    Accessible.name: label
    Accessible.description: desc
    Accessible.checked: checked

    background: Rectangle {
        radius: ReyOSStyle.radius
        color: card.checked ? Qt.rgba(ReyOSStyle.accent.r, ReyOSStyle.accent.g, ReyOSStyle.accent.b, 0.14)
             : card.hovered ? ReyOSStyle.surfaceHover : ReyOSStyle.surface
        border.width: card.visualFocus ? 2 : 1
        border.color: card.visualFocus ? ReyOSStyle.text : card.checked ? ReyOSStyle.accent : ReyOSStyle.border
    }

    contentItem: RowLayout {
        spacing: Kirigami.Units.largeSpacing
        Kirigami.Icon {
            source: card.iconName
            fallback: card.fallbackIcon
            Layout.leftMargin: Kirigami.Units.largeSpacing
            Layout.preferredWidth: Kirigami.Units.iconSizes.medium
            Layout.preferredHeight: Kirigami.Units.iconSizes.medium
        }
        ColumnLayout {
            spacing: 2
            Layout.fillWidth: true
            RowLayout {
                spacing: Kirigami.Units.smallSpacing
                Controls.Label {
                    text: card.label
                    font.bold: true
                    color: ReyOSStyle.text
                    elide: Text.ElideRight
                    Layout.fillWidth: badgeBox.visible ? false : true
                }
                Rectangle {
                    id: badgeBox
                    visible: card.badge !== ""
                    radius: 4
                    color: "transparent"
                    border.color: ReyOSStyle.accent
                    implicitWidth: badgeText.implicitWidth + 10
                    implicitHeight: badgeText.implicitHeight + 2
                    Text { id: badgeText; anchors.centerIn: parent; text: card.badge; color: ReyOSStyle.accent; font.pixelSize: 10; font.bold: true }
                }
                Item { Layout.fillWidth: true; visible: badgeBox.visible }
            }
            Controls.Label {
                text: card.desc
                color: ReyOSStyle.muted
                font.pointSize: 9
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
        }
        Rectangle {
            Layout.rightMargin: Kirigami.Units.largeSpacing
            width: 22; height: 22; radius: 6
            color: card.checked ? ReyOSStyle.accent : "transparent"
            border.width: 2
            border.color: card.checked ? ReyOSStyle.accent : ReyOSStyle.muted
            Text { anchors.centerIn: parent; visible: card.checked; text: "✓"; color: ReyOSStyle.textOnAccent; font.bold: true; font.pixelSize: 13 }
        }
    }
}
