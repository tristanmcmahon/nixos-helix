#!/usr/bin/env python3
"""Patch only presentation anchors in the packaged Plasma 6 greeters.

Every replacement is required to match exactly once. A changed upstream UI
must be reviewed, not silently installed as a partially patched greeter.
"""

import argparse
from pathlib import Path


def replace_once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError(f"expected one upstream greeter anchor: {old!r}")
    return source.replace(old, new, 1)


POWER_ANCHOR = "        RowLayout {\n            id: footer"
POWER_COMMON = """        HelixPowerButton {
            id: helixPowerButton
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            anchors.margins: Kirigami.Units.smallSpacing
            z: 3
"""
POWER_LOCK = """            sleepAvailable: root.suspendToRamSupported
            hibernateAvailable: root.suspendToDiskSupported
            switchUserAvailable: sessionManagement.canSwitchUser
            restartAvailable: sessionManagement.canReboot
            shutdownAvailable: sessionManagement.canShutdown
            onRestartRequested: sessionManagement.requestReboot(SessionManagement.Skip)
            onShutdownRequested: sessionManagement.requestShutdown(SessionManagement.Skip)
            onSleepRequested: root.suspendToRam()
            onHibernateRequested: root.suspendToDisk()
            onSwitchUserRequested: sessionManagement.switchUser()
"""
POWER_LOGIN = """            enabled: footer.enabled
            sleepAvailable: sddm.canSuspend
            hibernateAvailable: sddm.canHibernate
            restartAvailable: sddm.canReboot
            shutdownAvailable: sddm.canPowerOff
            onSleepRequested: sddm.suspend()
            onHibernateRequested: sddm.hibernate()
            onRestartRequested: sddm.reboot()
            onShutdownRequested: sddm.powerOff()
"""


def patch(source: str, surface: str) -> str:
    if surface not in ("lock", "login"):
        raise ValueError(f"unknown greeter surface: {surface}")
    # Plasma 6.8 replaced the lockscreen's local suspend/keyboard APIs.
    # Recognize only the reviewed upstream anchors; an unknown version fails.
    modern_lock = surface == "lock" and "Keyboards.KWinVirtualKeyboard.visible)" in source
    modern_login = surface == "login" and "inputPanel.keyboardVisible || config.type" in source
    lock_power = POWER_LOCK
    if modern_lock:
        for old, new in (
            ("root.suspendToRamSupported", "sessionManagement.canSuspend"),
            ("root.suspendToDiskSupported", "sessionManagement.canHibernate"),
            ("root.suspendToRam()", "sessionManagement.suspend()"),
            ("root.suspendToDisk()", "sessionManagement.hibernate()"),
        ):
            lock_power = replace_once(lock_power, old, new)
    source = replace_once(source, "        WallpaperFader {", "        HelixWallpaperFader {")
    source = replace_once(
        source,
        POWER_ANCHOR,
        POWER_COMMON + (lock_power if surface == "lock" else POWER_LOGIN) + "        }\n\n" + POWER_ANCHOR,
    )
    source = replace_once(
        source,
        "                margins: Kirigami.Units.smallSpacing",
        "                margins: Kirigami.Units.smallSpacing\n"
        "                leftMargin: helixPowerButton.width + Kirigami.Units.smallSpacing * 3",
    )
    if surface == "lock":
        keyboard = "Keyboards.KWinVirtualKeyboard.visible" if modern_lock else "inputPanel.keyboardActive"
        condition = f"containsMouse && (mainStack.depth > 1 || mainBlock.mainPasswordBox.text.length > 0 || {keyboard})"
        source = replace_once(
            source,
            f"property bool blockUI: {condition}",
            f"property bool blockUI: helixPowerButton.menuOpen || ({condition})",
        )
        source = replace_once(
            source,
            "                showUserList: userList.y + mainStack.y > 0",
            "                showUserList: false\n                actionItemsVisible: false",
        )
        if modern_lock:
            # Preserve 6.8's active-screen monitor and Escape/password clearing.
            # Never keep an inactive screen active merely to retain a popup.
            if source.count("ScreenLocker.ActiveScreenMonitor {") != 1:
                raise ValueError("expected one reviewed active-screen monitor")
        else:
            source = replace_once(
                source,
                "            uiVisible = false;\n        }\n        Keys.onEscapePressed:",
                "            if (!helixPowerButton.menuOpen) uiVisible = false;\n        }\n        Keys.onEscapePressed:",
            )
    else:
        keyboard = "inputPanel.keyboardVisible" if modern_login else "inputPanel.keyboardActive"
        condition = f'mainStack.depth > 1 || userListComponent.mainPasswordBox.text.length > 0 || {keyboard} || config.type !== "image"'
        source = replace_once(
            source,
            f"property bool blockUI: {condition}",
            f"property bool blockUI: helixPowerButton.menuOpen || {condition}",
        )
        # Hide the single-user avatar visually without changing showUserList:
        # Login.qml uses that property to decide how to obtain the username.
        source = replace_once(
            source,
            "        QQC2.StackView {\n            id: mainStack",
            """        Binding {
            target: userListComponent.userList
            property: "visible"
            value: userListComponent.showUserList && userModel.count > 1 && userListComponent.userList.y > 0
        }

        QQC2.StackView {
            id: mainStack""",
        )
        # Keep the native alternate-user screen and its List Users action.
        source = replace_once(
            source,
            f"                actionItemsVisible: !{keyboard}\n                actionItems: [\n                    ActionButton {{\n                        icon.name: \"system-hibernate\"",
            "                actionItemsVisible: false\n                actionItems: [\n                    ActionButton {\n                        icon.name: \"system-hibernate\"",
        )
        # Native Other... is an account-selection action, not a power action.
        # Expose it as a compact footer control when the existing row is hidden.
        source = replace_once(
            source,
            "            SessionButton {\n                id: sessionButton",
            """            PlasmaComponents3.ToolButton {
                text: qsTr("Other user")
                icon.name: "system-user-prompt"
                visible: mainStack.depth === 1 && !userListComponent.showUsernamePrompt
                onClicked: mainStack.push(userPromptComponent)
                Layout.fillHeight: true
            }

            SessionButton {
                id: sessionButton""",
        )
    return source


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("surface", choices=("lock", "login"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    original = args.path.read_text(encoding="utf-8")
    args.path.write_text(patch(original, args.surface), encoding="utf-8")
