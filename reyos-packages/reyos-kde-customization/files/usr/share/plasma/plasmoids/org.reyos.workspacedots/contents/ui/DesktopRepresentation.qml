import QtQuick
import org.kde.plasma.components
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasmoid
// import QtQml.Models
// import org.kde.taskmanager as TaskManager

Rectangle {
    id: container
    z: 5
    // 2 : Pills (ReyOS default) -- drawn shapes, not font glyphs, so they stay
    // round and centred at any panel height: the current desktop is a wider
    // accent-coloured pill, the others small soft dots.
    readonly property bool isPill: indicatorType === 2 && !isAddButton
    readonly property real pillSize: Math.max(6, Math.round(plasmoid.configuration.dotSizeCustom * 0.7))
    height: plasmoid.configuration.dotSizeCustom
    width: isPill ? (isActive ? pillSize * 2.6 : pillSize) : plasmoid.configuration.dotSizeCustom
    Behavior on width { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    property int pos
    property bool boldOnActive: plasmoid.configuration.boldOnActive
    property bool italicOnActive: plasmoid.configuration.italicOnActive
    property bool highlightOnActive: plasmoid.configuration.highlightOnActive
    property bool isAddButton: false
    property bool isActive: false
    opacity: isAddButton ? 0.5: 1
    property bool hideSingleWorkspace: plasmoid.configuration.hideSingleWorkspace

    // 0 : Text
    // 1 : Numbered
    property int indicatorType: plasmoid.configuration.indicatorType
    property int activeTextYOffset: plasmoid.configuration.activeTextYOffset

    color: "transparent"
    Rectangle{
        id: rect
        height: parent.height + plasmoid.configuration.spacingVertical
        width: parent.width + plasmoid.configuration.spacingHorizontal
        anchors.centerIn: parent
        color: Kirigami.Theme.highlightColor
        visible: !container.isPill && container.isActive && container.highlightOnActive
        radius: (rect.height / 2)*plasmoid.configuration.radiusFactor
    }
    // TaskManager.ActivityInfo {
    //     id: activityInfo
    // }
    // TaskManager.TasksModel {
    //     id: taskmanager
    //     sortMode: TaskManager.TasksModel.SortVirtualDesktop
    //     groupMode: TaskManager.TasksModel.GroupDisabled
    //     // screenGeometry: plasmoid.screenGeometry
    //     activity: activityInfo.currentActivity
    //     virtualDesktop: pos
    //     // filterByScreen: plasmoid.configuration.filterByScreen
    //     filterByVirtualDesktop: true
    //     filterByActivity: true
    // }
    Rectangle {
        id: pill
        visible: container.isPill
        anchors.centerIn: parent
        width: parent.width
        height: container.pillSize
        radius: height / 2
        color: container.isActive ? Kirigami.Theme.highlightColor : Kirigami.Theme.textColor
        opacity: container.isActive ? 1 : 0.45
        Behavior on color { ColorAnimation { duration: 180 } }
        Behavior on opacity { NumberAnimation { duration: 180 } }
    }
    Text {
        id: label
        visible: !container.isPill
        anchors.centerIn: parent
        anchors.verticalCenterOffset: (isActive && indicatorType === 0) ? activeTextYOffset : 0
        font.bold: isActive && boldOnActive
        font.italic: isActive && italicOnActive
        font.pixelSize: Plasmoid.configuration.dotSizeCustom + (isAddButton ? 2 : 0)
        color: Kirigami.Theme.textColor
        text: {
            if( isAddButton ) return '+'
            if( indicatorType == 1 ) return pos+1
            return isActive ? plasmoid.configuration.activeText : plasmoid.configuration.inactiveText
        }
        onTextChanged: function(text) {
            if( text == plasmoid.configuration.activeText )
                fadeAnimation.running = true
        }
        NumberAnimation {
            id: fadeAnimation
            target: label
            property: "opacity"
            from: 1.0
            to: 0.5
            duration: 500
            running: false
            onStopped: label.opacity = 1.0
        }
    }
    MouseArea {
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton
        onWheel: wheel => wheel.accepted = false
        onClicked: isAddButton ? pagerModel.addDesktop() : pagerModel.changePage(pos)
        onContainsMouseChanged: container.opacity = containsMouse || isAddButton ? 0.5 : 1
    }
    function activate(yes, to) {
        // label.text and rect.visible are bindings on isActive, so they follow
        // style changes (Pills / Custom / Numbers) without going stale.
        isActive = yes
        z = yes ? 2 : 1
        // console.log( "Windows open on desktop "+pos+": "+taskmanager.tasks[0])
        // if( plasmoid.configuration.showOnlyWithWindows ) console.log( "Windows open on desktop "+pos+": "+taskmanager.count);
    }
}
