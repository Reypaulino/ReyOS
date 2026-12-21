import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

WizardPage {
    id: page
    step: 1
    heading: "Pick your look"
    subheading: "The accent color for your desktop, windows, mouse pointer and wallpaper. You can change it later in Control Center > Looks."

    property var looks: backend.looks()
    Component.onCompleted: {
        if (applicationWindow().chosenLook === "") {
            const current = looks.find(l => l.current)
            applicationWindow().chosenLook = current ? current.id : "copper"
        }
    }

    // Look and panel choices are only committed on the last step (Install/
    // Finish), so going Back and choosing Skip doesn't apply them.
    onNextClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("SoftwarePage.qml"))

    // Scrolls when the window is small or fonts are large; the panel
    // setting and the Back/Next row stay in view.
    Controls.ScrollView {
        id: lookScroller
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth
    GridLayout {
        width: lookScroller.availableWidth - Kirigami.Units.largeSpacing
        columns: page.width > 820 ? 3 : 2
        columnSpacing: Kirigami.Units.largeSpacing
        rowSpacing: Kirigami.Units.largeSpacing

        Repeater {
            model: page.looks
            delegate: Controls.AbstractButton {
                id: lookCard
                required property var modelData
                readonly property bool selected: applicationWindow().chosenLook === modelData.id
                Layout.fillWidth: true
                Layout.preferredWidth: 1   // equal columns
                implicitHeight: 88
                hoverEnabled: true
                checked: selected
                Accessible.role: Accessible.RadioButton
                Accessible.name: modelData.name + (modelData.id === "copper" ? " (default)" : "")
                onClicked: applicationWindow().chosenLook = modelData.id

                background: Rectangle {
                    radius: ReyOSStyle.radius
                    color: lookCard.hovered ? ReyOSStyle.surfaceHover : ReyOSStyle.surface
                    border.width: lookCard.selected || lookCard.visualFocus ? 2 : 1
                    border.color: lookCard.visualFocus ? ReyOSStyle.text : lookCard.selected ? lookCard.modelData.accent : ReyOSStyle.border
                }
                contentItem: RowLayout {
                    spacing: Kirigami.Units.largeSpacing
                    // Mini window preview in the Look's colors.
                    Rectangle {
                        Layout.leftMargin: Kirigami.Units.largeSpacing
                        width: 72; height: 52; radius: 6
                        color: lookCard.modelData.background
                        border.color: Qt.lighter(lookCard.modelData.background, 1.6)
                        Rectangle { x: 0; y: 0; width: parent.width; height: 10; radius: 6; color: lookCard.modelData.accent }
                        Rectangle { x: 0; y: 5; width: parent.width; height: 5; color: lookCard.modelData.accent }
                        Rectangle { x: 8; y: 18; width: 40; height: 5; radius: 2; color: Qt.lighter(lookCard.modelData.background, 2.2) }
                        Rectangle { x: 8; y: 28; width: 28; height: 5; radius: 2; color: Qt.lighter(lookCard.modelData.background, 2.2) }
                        Rectangle { x: parent.width - 26; y: parent.height - 16; width: 18; height: 8; radius: 3; color: lookCard.modelData.accent }
                    }
                    ColumnLayout {
                        spacing: 2
                        Layout.fillWidth: true
                        Controls.Label { text: lookCard.modelData.name; font.bold: true; color: ReyOSStyle.text; Layout.fillWidth: true }
                        Controls.Label {
                            text: lookCard.modelData.id === "copper" ? "ReyOS default" : (lookCard.modelData.current ? "Current" : "")
                            visible: text !== ""
                            Layout.fillWidth: true
                            color: ReyOSStyle.muted
                            font.pointSize: 9
                        }
                    }
                    Rectangle {
                        Layout.rightMargin: Kirigami.Units.largeSpacing
                        width: 20; height: 20; radius: 10
                        color: "transparent"
                        border.width: 2
                        border.color: lookCard.selected ? lookCard.modelData.accent : ReyOSStyle.muted
                        Rectangle { anchors.centerIn: parent; width: 10; height: 10; radius: 5; visible: lookCard.selected; color: lookCard.modelData.accent }
                    }
                }
            }
        }
    }

    }

    Controls.Label {
        visible: page.looks.length === 0
        text: "No Looks are installed. ReyOS will use its Copper default."
        color: ReyOSStyle.muted
    }

    // Was a bare checkbox on the app list; it's about the desktop, so it lives here.
    Rectangle {
        Layout.fillWidth: true
        radius: ReyOSStyle.radius
        color: ReyOSStyle.surface
        border.color: ReyOSStyle.border
        implicitHeight: panelRow.implicitHeight + Kirigami.Units.largeSpacing * 2
        RowLayout {
            id: panelRow
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            ColumnLayout {
                spacing: 2
                Layout.fillWidth: true
                Controls.Label { text: "Let me rearrange the panels"; font.bold: true; color: ReyOSStyle.text }
                Controls.Label {
                    text: "Off keeps the ReyOS top bar and dock protected from accidental changes. Turn it on if you want to move or edit them."
                    color: ReyOSStyle.muted
                    font.pointSize: 9
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
            Controls.Switch {
                checked: applicationWindow().allowPanelEditing
                onToggled: applicationWindow().allowPanelEditing = checked
                Accessible.name: "Let me rearrange the panels"
            }
        }
    }
}
