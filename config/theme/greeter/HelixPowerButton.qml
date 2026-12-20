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
    readonly property bool menuOpen: powerMenu.opened || confirmation.visible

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
            onTriggered: confirmation.ask(true)
        }
        QQC2.MenuItem {
            text: qsTr("Shut Down")
            visible: button.shutdownAvailable
            enabled: visible
            height: visible ? implicitHeight : 0
            onTriggered: confirmation.ask(false)
        }
        QQC2.MenuItem {
            text: qsTr("Switch User")
            visible: button.switchUserAvailable
            enabled: visible
            height: visible ? implicitHeight : 0
            onTriggered: button.switchUserRequested()
        }
    }
    // Confirm inside the secure greeter surface, not in a separate desktop
    // window that may be obscured by the locker. Native policy still applies.
    QQC2.Dialog {
        id: confirmation
        property bool restarting: false
        function ask(restart) {
            restarting = restart
            open()
        }

        parent: QQC2.Overlay.overlay
        popupType: QQC2.Popup.Item
        // A fixed width, not derived from implicitWidth, is what actually
        // breaks the loop below: Dialog.width otherwise defaults to
        // Dialog.implicitWidth, which is itself derived from the content
        // Label's implicitWidth, so width/availableWidth on the content
        // would still read back through Dialog.implicitWidth regardless of
        // what the Label binds its own width to. Fixed at a size wide enough
        // for both confirmation strings without wrapping awkwardly; does not
        // touch authentication or power policy.
        width: Kirigami.Units.gridUnit * 16
        x: Math.round((parent.width - width) / 2)
        y: Math.round((parent.height - height) / 2)
        modal: true
        focus: true
        title: restarting ? qsTr("Restart computer?") : qsTr("Shut down computer?")
        standardButtons: QQC2.Dialog.Yes | QQC2.Dialog.No
        closePolicy: QQC2.Popup.CloseOnEscape

        contentItem: QQC2.Label {
            width: confirmation.availableWidth
            text: qsTr("Unsaved work may be lost.")
            wrapMode: Text.WordWrap
        }

        onAccepted: {
            if (restarting && button.restartAvailable)
                button.restartRequested()
            else if (!restarting && button.shutdownAvailable)
                button.shutdownRequested()
        }
    }
}
