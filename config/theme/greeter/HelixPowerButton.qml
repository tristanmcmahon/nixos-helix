// Presentation only. The caller supplies upstream capability checks and actions.
import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

QQC2.ToolButton {
    id: button
    property bool sleepAvailable: false
    property bool hibernateAvailable: false
    property bool restartAvailable: false
    property bool shutdownAvailable: false
    property bool switchUserAvailable: false
    readonly property bool menuOpen: powerMenu.opened

    signal sleepRequested()
    signal hibernateRequested()
    signal restartRequested()
    signal shutdownRequested()
    signal switchUserRequested()

    visible: sleepAvailable || hibernateAvailable || restartAvailable || shutdownAvailable || switchUserAvailable
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    Accessible.name: qsTr("Power options")
    icon.name: "system-shutdown"
    icon.width: Kirigami.Units.iconSizes.smallMedium
    icon.height: Kirigami.Units.iconSizes.smallMedium
    padding: Kirigami.Units.smallSpacing * 2
    opacity: hovered || activeFocus || menuOpen ? 1 : 0.72
    background: Rectangle {
        radius: 4
        color: button.hovered || button.activeFocus || button.menuOpen ? "#303832" : "transparent"
        border.color: button.activeFocus ? "#AEB8B1" : "transparent"
    }

    onClicked: powerMenu.open()
    Keys.onReturnPressed: powerMenu.open()
    Keys.onEnterPressed: powerMenu.open()

    QQC2.Menu {
        id: powerMenu
        parent: button
        popupType: QQC2.Popup.Item
        x: 0
        y: -height

        QQC2.MenuItem {
            text: qsTr("Sleep")
            visible: button.sleepAvailable
            enabled: visible
            height: visible ? implicitHeight : 0
            onTriggered: button.sleepRequested()
        }
        QQC2.MenuItem {
            text: qsTr("Hibernate")
            visible: button.hibernateAvailable
            enabled: visible
            height: visible ? implicitHeight : 0
            onTriggered: button.hibernateRequested()
        }
        QQC2.MenuItem {
            text: qsTr("Restart")
            visible: button.restartAvailable
            enabled: visible
            height: visible ? implicitHeight : 0
            onTriggered: button.restartRequested()
        }
        QQC2.MenuItem {
            text: qsTr("Shut Down")
            visible: button.shutdownAvailable
            enabled: visible
            height: visible ? implicitHeight : 0
            onTriggered: button.shutdownRequested()
        }
        QQC2.MenuItem {
            text: qsTr("Switch User")
            visible: button.switchUserAvailable
            enabled: visible
            height: visible ? implicitHeight : 0
            onTriggered: button.switchUserRequested()
        }
    }
}
