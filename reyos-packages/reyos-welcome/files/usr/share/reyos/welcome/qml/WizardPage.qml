import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

// Shared frame for the wizard steps: step header, content, Back/Next row.
Kirigami.Page {
    id: wizardPage
    property int step: 0
    property string heading: ""
    property string subheading: ""
    property string nextText: "Next"
    property bool nextEnabled: true
    property bool showBack: true
    property alias extraButtons: extraRow.data
    default property alias content: body.data
    signal nextClicked()

    title: ""
    padding: 0
    background: Rectangle { color: ReyOSStyle.bg }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Kirigami.Units.gridUnit * 1.5
        spacing: Kirigami.Units.largeSpacing

        StepHeader {
            step: wizardPage.step
            title: wizardPage.heading
            subtitle: wizardPage.subheading
        }

        ColumnLayout {
            id: body
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: Kirigami.Units.smallSpacing
            spacing: Kirigami.Units.largeSpacing
        }

        Rectangle { Layout.fillWidth: true; height: 1; color: ReyOSStyle.border }

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.largeSpacing
            ReyButton {
                visible: wizardPage.showBack
                text: "Back"
                onClicked: applicationWindow().pageStack.pop()
            }
            RowLayout { id: extraRow; spacing: Kirigami.Units.largeSpacing }
            Item { Layout.fillWidth: true }
            ReyButton {
                kind: "primary"
                text: wizardPage.nextText
                enabled: wizardPage.nextEnabled
                onClicked: wizardPage.nextClicked()
            }
        }
    }
}
