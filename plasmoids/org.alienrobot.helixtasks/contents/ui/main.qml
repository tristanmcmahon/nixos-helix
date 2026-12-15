import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Effects
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasmoid
import org.kde.taskmanager as TaskManager

// Helix Tasks: an icon-only task manager for the Helix panel, built on Plasma's own TasksModel (pins, grouping, launching,
// activation and the window list all come from the same engine as the stock task manager).
//   - icons are desaturated and dimmed with a local image effect, so application icons elsewhere are untouched;
//   - state is a 2 px line on the panel's top edge: muted focus colour for the focused window, a much dimmer neutral line
//     for a running one, nothing for a launcher that is not running; urgent keeps its own colour.
// A custom component type stops applets loading under Plasma, so everything is drawn directly in the delegate.
PlasmoidItem {
    id: root
    readonly property int cell: 42
    readonly property int iconSize: 28
    // Left-justified and elastic: it asks for its natural width, grows into the free gap (so everything after it in the
    // panel is pushed to the right edge), and under overflow shrinks down to a single cell and clips, so it can never
    // displace the instrumentation to its right.
    Layout.fillWidth: true
    Layout.minimumWidth: cell
    Layout.preferredWidth: tasksModel.count * cell
    Layout.minimumHeight: 30
    Layout.preferredHeight: 30

    TaskManager.TasksModel {
        id: tasksModel
        groupMode: TaskManager.TasksModel.GroupApplications
        groupInline: false
        sortMode: TaskManager.TasksModel.SortManual
        separateLaunchers: false
        launchInPlace: true
        filterByVirtualDesktop: false
        filterByScreen: false
        filterByActivity: false
        filterNotMinimized: false
        launcherList: Plasmoid.configuration.launchers
    }

    compactRepresentation: Component {
        Item {
            implicitWidth: tasksModel.count * root.cell
            implicitHeight: 30
            clip: true
            Row {
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                Repeater {
                    model: tasksModel
                    delegate: Item {
                        id: task
                        width: root.cell
                        height: parent.height
                        readonly property bool hovered: mouse.containsMouse
                        readonly property bool running: !model.IsLauncher
                        readonly property bool focused: model.IsActive
                        readonly property bool urgent: model.IsDemandingAttention

                        // The icon: desaturated, dimmed when not focused, a little brighter on hover.
                        Kirigami.Icon {
                            id: ico
                            anchors.centerIn: parent
                            width: root.iconSize
                            height: root.iconSize
                            source: model.decoration
                            visible: false
                        }
                        MultiEffect {
                            anchors.centerIn: parent
                            width: root.iconSize
                            height: root.iconSize
                            source: ico
                            saturation: task.urgent ? -0.3 : -0.88
                            brightness: task.hovered ? 0.16 : (task.focused ? 0.06 : -0.02)
                            contrast: 0.10
                            // Dim by opacity (on the dark panel) rather than by darkening, so already-dark icons keep their shape.
                            opacity: task.hovered ? 1.0 : (task.focused ? 0.96 : (task.running ? 0.74 : 0.62))
                        }

                        // State: a line on the panel's upper edge, never a tile.
                        Rectangle {
                            anchors.top: parent.top
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: parent.width - 12
                            height: 2
                            color: task.urgent ? Kirigami.Theme.neutralTextColor
                                 : (task.focused ? Kirigami.Theme.focusColor : Kirigami.Theme.textColor)
                            opacity: task.urgent ? 0.95 : (task.focused ? 0.78 : (task.running ? (model.IsMinimized ? 0.12 : 0.22) : 0))
                        }

                        QQC2.Menu {
                            id: menu
                            QQC2.MenuItem {
                                text: i18n("New window")
                                onTriggered: tasksModel.requestNewInstance(tasksModel.makeModelIndex(index))
                            }
                            QQC2.MenuItem {
                                text: tasksModel.launcherPosition(model.LauncherUrlWithoutIcon) >= 0 ? i18n("Unpin") : i18n("Pin")
                                onTriggered: {
                                    var url = model.LauncherUrlWithoutIcon;
                                    if (tasksModel.launcherPosition(url) >= 0) tasksModel.requestRemoveLauncher(url);
                                    else tasksModel.requestAddLauncher(url);
                                }
                            }
                            QQC2.MenuItem {
                                text: i18n("Close")
                                enabled: task.running
                                onTriggered: tasksModel.requestClose(tasksModel.makeModelIndex(index))
                            }
                        }

                        MouseArea {
                            id: mouse
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton
                            QQC2.ToolTip.visible: containsMouse
                            QQC2.ToolTip.delay: 500
                            QQC2.ToolTip.text: model.display
                            onClicked: function(mouse) {
                                var idx = tasksModel.makeModelIndex(index);
                                if (mouse.button === Qt.RightButton) { menu.popup(); return; }
                                if (mouse.button === Qt.MiddleButton || model.IsLauncher) { tasksModel.requestNewInstance(idx); return; }
                                var target = model.IsGroupParent ? tasksModel.makeModelIndex(index, 0) : idx;
                                if (model.IsActive && !model.IsMinimized) tasksModel.requestToggleMinimized(target);
                                else tasksModel.requestActivate(target);
                            }
                        }
                    }
                }
            }
        }
    }
    fullRepresentation: Component { Item { implicitWidth: 10; implicitHeight: 10 } }
}
