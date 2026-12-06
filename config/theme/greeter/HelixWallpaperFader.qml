// Preserve upstream reveal states without rendering or blurring the wallpaper.
import QtQuick

Item {
    id: fader
    property Item source
    property Item clock
    property Item mainStack
    property Item footer
    property bool alwaysShowClock: false

    state: "on"
    states: [
        State {
            name: "on"
            PropertyChanges {
                mainStack.opacity: 1
                footer.opacity: 1
                clock.shadow.opacity: 0
                clock.opacity: 1
            }
        },
        State {
            name: "off"
            PropertyChanges {
                mainStack.opacity: 0
                footer.opacity: 0
                clock.shadow.opacity: fader.alwaysShowClock ? 1 : 0
                clock.opacity: fader.alwaysShowClock ? 1 : 0
            }
        }
    ]
}
