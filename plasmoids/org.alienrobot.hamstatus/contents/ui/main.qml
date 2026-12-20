import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.plasmoid

PlasmoidItem {
    id: root

    // The compact size, defined once. Plasma sizes a panel applet from the Layout hints on the root PlasmoidItem, not
    // from the compact item's implicit size: without them it allots a square icon cell, which only ever suited the
    // narrow vertical panel and made the four pips overflow into their neighbours in a horizontal panel.
    readonly property real compactWidth: verticalPanel
        ? Math.ceil(pipSize + 2 * compactSidePadding)
        : Math.ceil(groups.length * pipSize + (groups.length - 1) * horizontalGap + 2 * compactSidePadding)
    readonly property real compactHeight: verticalPanel
        ? Math.ceil(groups.length * pipSize + (groups.length - 1) * verticalGap + 8 * verticalScale)
        : Math.ceil(pipSize + 8 * verticalScale)
    Layout.minimumWidth: compactWidth
    Layout.preferredWidth: compactWidth
    Layout.minimumHeight: compactHeight
    Layout.preferredHeight: compactHeight

    readonly property real horizontalScale: Math.max(0.5, Math.min(2.0,
        plasmoid.configuration.horizontalScalePercent / 100.0))
    readonly property real verticalScale: Math.max(0.5, Math.min(2.0,
        plasmoid.configuration.verticalScalePercent / 100.0))
    readonly property real pipSize: Math.max(14, Math.round(18 * Math.min(horizontalScale, verticalScale)))
    readonly property real horizontalGap: Math.max(3, Math.round(6 * horizontalScale))
    readonly property real verticalGap: Math.max(3, Math.round(6 * verticalScale))
    readonly property real compactSidePadding: Math.max(6, Math.round(10 * horizontalScale))
    readonly property color phosphorGreen: "#78ff6b"
    readonly property color phosphorAmber: "#e6b85c"
    readonly property color phosphorRed: "#ff6654"
    readonly property color phosphorDim: "#63745d"
    readonly property color bezelDark: "#151a14"
    readonly property bool verticalPanel: plasmoid.formFactor === PlasmaCore.Types.Vertical

    property var serviceState: ({})
    property bool authorityReachable: false
    property bool requestInFlight: false
    property var currentRequest: null
    property int selectedGroup: 0
    property double lastUpdatedEpoch: 0
    // Wall clock for the popup's feed-age text; advanced only while the popup is open.
    property real nowEpoch: Date.now() / 1000

    readonly property var groups: [
        {
            key: "arr",
            label: "ARR",
            services: [
                { key: "sonarr", label: "Sonarr", detail: "television", url: "https://sonarr.home.alienrobot.org" },
                { key: "radarr", label: "Radarr", detail: "movies", url: "https://radarr.home.alienrobot.org" },
                { key: "whisparr", label: "Whisparr", detail: "adult media", url: "https://xxx.home.alienrobot.org" },
                { key: "prowlarr", label: "Prowlarr", detail: "indexers", url: "https://prowlarr.home.alienrobot.org" }
            ]
        },
        {
            key: "media",
            label: "MEDIA",
            services: [
                { key: "plex", label: "Plex", detail: "library", url: "http://plex.home.alienrobot.org:32400/web" },
                { key: "seerr", label: "Seerr", detail: "requests", url: "https://seerr.home.alienrobot.org" },
                { key: "mylar", label: "Mylar", detail: "comics", url: "https://mylar.home.alienrobot.org" },
                { key: "books", label: "LazyLibrarian", detail: "books", url: "https://books.home.alienrobot.org" }
            ]
        },
        {
            key: "downloads",
            label: "GET",
            services: [
                { key: "sab", label: "SABnzbd", detail: "usenet", url: "https://sab.home.alienrobot.org" },
                { key: "deluge", label: "Deluge", detail: "torrents", url: "https://deluge.home.alienrobot.org" }
            ]
        },
        {
            key: "system",
            label: "SYS",
            services: [
                { key: "netdata", label: "Netdata", detail: "telemetry", url: "https://netdata.home.alienrobot.org" },
                { key: "pihole", label: "Pi-hole", detail: "DNS", url: "https://pihole.home.alienrobot.org/admin/" },
                { key: "dsm", label: "DSM", detail: "NAS", url: "https://dsm.home.alienrobot.org" }
            ]
        }
    ]

    activationTogglesExpanded: false
    toolTipMainText: i18n("alienrobot service health")
    toolTipSubText: root.overallSummary()

    // Panel jewels: smoked glass and muted celadon, cooler and dimmer than the phosphor used in the popup.
    function jewelTone(status) {
        if (status === "up")
            return {top: "#9bbcab", bottom: "#5b806f", glow: 0.7};
        if (status === "degraded")
            return {top: "#bfa873", bottom: "#826d3e", glow: 0.6};
        if (status === "down")
            return {top: "#bf7f77", bottom: "#7d4440", glow: 0.6};
        return {top: "#3c4348", bottom: "#21272a", glow: 0};
    }

    function statusColor(status) {
        if (status === "up")
            return phosphorGreen;
        if (status === "degraded")
            return phosphorAmber;
        if (status === "down")
            return phosphorRed;
        return phosphorDim;
    }

    function serviceStatus(key) {
        if (!authorityReachable)
            return "unknown";
        const value = serviceState[key];
        if (value === true)
            return "up";
        if (value === false)
            return "down";
        return "unknown";
    }

    function groupStatus(groupIndex) {
        if (!authorityReachable)
            return "unknown";

        const services = groups[groupIndex].services;
        let known = 0;
        let up = 0;
        for (let i = 0; i < services.length; ++i) {
            const value = serviceState[services[i].key];
            if (value === true || value === false) {
                known += 1;
                if (value === true)
                    up += 1;
            }
        }

        if (known === 0)
            return "unknown";
        if (known === services.length && up === services.length)
            return "up";
        if (known === services.length && up === 0)
            return "down";
        return "degraded";
    }

    function statusLabel(status) {
        if (status === "up")
            return i18n("healthy");
        if (status === "degraded")
            return i18n("degraded");
        if (status === "down")
            return i18n("down");
        return i18n("unknown");
    }

    function overallSummary() {
        if (!authorityReachable)
            return i18n("health authority unavailable");

        let degraded = 0;
        let down = 0;
        let unknown = 0;
        for (let i = 0; i < groups.length; ++i) {
            const state = groupStatus(i);
            if (state === "degraded")
                degraded += 1;
            else if (state === "down")
                down += 1;
            else if (state === "unknown")
                unknown += 1;
        }
        if (down > 0)
            return i18np("%1 group down", "%1 groups down", down);
        if (degraded > 0)
            return i18np("%1 group degraded", "%1 groups degraded", degraded);
        // A group with no known services must never read as healthy.
        if (unknown > 0)
            return i18np("%1 group unknown", "%1 groups unknown", unknown);
        return i18n("all groups healthy");
    }

    // The non-up services of one group, in table order, e.g. "Sonarr down, Prowlarr unknown".
    // Empty when every service is up or the authority is unreachable (the lamp already says unknown).
    function groupDetail(groupIndex) {
        if (!authorityReachable)
            return "";
        const services = groups[groupIndex].services;
        const parts = [];
        for (let i = 0; i < services.length; ++i) {
            const state = serviceStatus(services[i].key);
            if (state !== "up")
                parts.push(services[i].label + " " + statusLabel(state));
        }
        return parts.join(", ");
    }

    // Age of the last successful poll, for the popup footer. Negative ages (clock stepped back) read as "just now".
    function ageText(now) {
        if (lastUpdatedEpoch === 0)
            return i18n("never");
        const age = Math.max(0, now - lastUpdatedEpoch);
        if (age < 5)
            return i18n("just now");
        if (age < 60)
            return i18n("%1 s ago", Math.floor(age));
        if (age < 3600)
            return i18n("%1 min ago", Math.floor(age / 60));
        return i18n("%1 h ago", Math.floor(age / 3600));
    }

    function finishRequest(success, payload) {
        requestWatchdog.stop();
        requestInFlight = false;
        currentRequest = null;

        if (!success) {
            authorityReachable = false;
            return;
        }

        serviceState = payload;
        authorityReachable = true;
        lastUpdatedEpoch = Date.now() / 1000;
    }

    function refresh() {
        if (requestInFlight)
            return;

        const endpoint = String(plasmoid.configuration.endpoint || "").trim();
        if (!endpoint) {
            authorityReachable = false;
            return;
        }

        const request = new XMLHttpRequest();
        currentRequest = request;
        requestInFlight = true;
        request.onreadystatechange = function() {
            if (request.readyState !== XMLHttpRequest.DONE)
                return;

            if (request.status < 200 || request.status >= 300) {
                root.finishRequest(false, null);
                return;
            }

            try {
                const payload = JSON.parse(request.responseText);
                if (!payload || typeof payload !== "object" || Array.isArray(payload))
                    throw new Error("invalid service payload");
                root.finishRequest(true, payload);
            } catch (_) {
                root.finishRequest(false, null);
            }
        };

        try {
            request.open("GET", endpoint);
            request.setRequestHeader("Accept", "application/json");
            requestWatchdog.restart();
            request.send();
        } catch (_) {
            root.finishRequest(false, null);
        }
    }

    Timer {
        id: pollTimer
        interval: Math.max(5, plasmoid.configuration.pollSeconds) * 1000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }

    Timer {
        id: requestWatchdog
        interval: 3000
        repeat: false
        onTriggered: {
            if (root.currentRequest)
                root.currentRequest.abort();
            root.currentRequest = null;
            root.requestInFlight = false;
            root.authorityReachable = false;
        }
    }

    // Ticks only while the popup is expanded. Expansion is the PlasmoidItem's (root) property in Plasma 6;
    // the attached Applet has none, so a binding to it would never run. It never issues requests.
    Timer {
        id: ageTimer
        interval: 5000
        running: root.expanded
        repeat: true
        triggeredOnStart: true
        onTriggered: root.nowEpoch = Date.now() / 1000
    }

    compactRepresentation: Component {
        Item {
            implicitWidth: root.compactWidth
            implicitHeight: root.compactHeight

            Flow {
                anchors.centerIn: parent
                width: root.verticalPanel ? root.pipSize
                    : root.groups.length * root.pipSize + (root.groups.length - 1) * root.horizontalGap
                height: root.verticalPanel
                    ? root.groups.length * root.pipSize + (root.groups.length - 1) * root.verticalGap
                    : root.pipSize
                flow: root.verticalPanel ? Flow.TopToBottom : Flow.LeftToRight
                spacing: root.verticalPanel ? root.verticalGap : root.horizontalGap

                Repeater {
                    model: root.groups.length

                    delegate: Item {
                        id: pip
                        required property int index
                        readonly property var group: root.groups[index]
                        readonly property string state: root.groupStatus(index)

                        width: root.pipSize
                        height: root.pipSize

                        Item {
                            id: jewel
                            anchors.centerIn: parent
                            readonly property real d: Math.round(root.pipSize * 0.68)
                            width: d
                            height: d
                            // A softly shaded glass bead: no outline, no rings; a vertical tone gradient, a faint specular, and (only when
                            // lit) a very soft halo. Drawn directly: a custom component type, inline or in a separate file, stops these
                            // applets from loading under Plasma.
                            readonly property color toneTop: root.jewelTone(pip.state).top
                            readonly property color toneBottom: root.jewelTone(pip.state).bottom
                            readonly property real glowAmount: root.jewelTone(pip.state).glow
                            readonly property real specAmount: pip.state === "unknown" ? 0.08 : 0.16
                            readonly property real bodyAlpha: pip.state === "unknown" ? 0.8 : 0.92
                            Rectangle {
                                anchors.centerIn: parent
                                visible: jewel.glowAmount > 0
                                width: jewel.d * 1.55
                                height: width
                                radius: width / 2
                                color: jewel.toneBottom
                                opacity: Math.min(0.18, jewel.glowAmount * 0.15)
                            }
                            Rectangle {
                                anchors.fill: parent
                                radius: width / 2
                                opacity: jewel.bodyAlpha
                                gradient: Gradient {
                                    GradientStop { position: 0.0; color: jewel.toneTop }
                                    GradientStop { position: 1.0; color: jewel.toneBottom }
                                }
                            }
                            Rectangle {
                                visible: jewel.specAmount > 0
                                x: jewel.d * 0.24
                                y: jewel.d * 0.13
                                width: jewel.d * 0.40
                                height: jewel.d * 0.24
                                radius: height / 2
                                color: "white"
                                opacity: jewel.specAmount * jewel.bodyAlpha
                            }
                        }

                        Timer {
                            id: singleClickTimer
                            interval: 250
                            repeat: false
                            onTriggered: {
                                root.selectedGroup = parent.index;
                                root.expanded = true;
                            }
                        }

                        MouseArea {
                            id: pipMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor

                            onClicked: singleClickTimer.restart()

                            onDoubleClicked: function(mouse) {
                                singleClickTimer.stop();
                                mouse.accepted = true;
                                Qt.openUrlExternally("https://home.alienrobot.org");
                            }

                            QQC2.ToolTip.visible: containsMouse
                            QQC2.ToolTip.delay: 350
                            QQC2.ToolTip.text: parent.group.label + " · " + root.statusLabel(parent.state)
                                + (root.groupDetail(parent.index) ? ": " + root.groupDetail(parent.index) : "")
                        }
                    }
                }
            }
        }
    }

    fullRepresentation: Component {
        Item {
            implicitWidth: Math.round(320 * root.horizontalScale)
            implicitHeight: Math.round(250 * root.verticalScale)

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: Math.max(8, Math.round(10 * root.horizontalScale))
                spacing: Math.max(6, Math.round(8 * root.verticalScale))

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Math.max(4, Math.round(6 * root.horizontalScale))

                    Repeater {
                        model: root.groups.length

                        delegate: Rectangle {
                            required property int index
                            readonly property var group: root.groups[index]
                            readonly property string state: root.groupStatus(index)

                            Layout.fillWidth: true
                            Layout.preferredHeight: Math.round(30 * root.verticalScale)
                            radius: 5
                            color: index === root.selectedGroup
                                ? Kirigami.Theme.highlightColor
                                : "transparent"
                            border.width: index === root.selectedGroup ? 0 : 1
                            border.color: Kirigami.Theme.disabledTextColor

                            RowLayout {
                                anchors.centerIn: parent
                                spacing: Math.max(3, Math.round(4 * root.horizontalScale))

                                Item {
                                    width: Math.max(12, Math.round(15 * Math.min(root.horizontalScale, root.verticalScale)))
                                    height: width

                                    Rectangle {
                                        anchors.fill: parent
                                        radius: width / 2
                                        color: root.bezelDark
                                        border.width: 1
                                        border.color: Qt.darker(root.statusColor(parent.parent.parent.state), 1.55)
                                    }

                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: parent.width * 0.62
                                        height: width
                                        radius: width / 2
                                        color: "transparent"
                                        border.width: 1
                                        border.color: root.statusColor(parent.parent.parent.state)
                                    }

                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: parent.width * 0.26
                                        height: width
                                        radius: width / 2
                                        color: root.statusColor(parent.parent.parent.state)
                                    }
                                }

                                Text {
                                    text: parent.parent.group.label
                                    color: index === root.selectedGroup
                                        ? Kirigami.Theme.highlightedTextColor
                                        : Kirigami.Theme.textColor
                                    font.bold: index === root.selectedGroup
                                    font.pixelSize: Math.max(9, Math.round(11 * root.verticalScale))
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.selectedGroup = parent.index
                            }
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    height: 1
                    color: Kirigami.Theme.disabledTextColor
                    opacity: 0.35
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: Math.max(3, Math.round(4 * root.verticalScale))

                    Repeater {
                        model: root.groups[root.selectedGroup].services

                        delegate: Rectangle {
                            id: serviceRow
                            required property var modelData
                            readonly property string state: root.serviceStatus(modelData.key)

                            Layout.fillWidth: true
                            Layout.preferredHeight: Math.round(38 * root.verticalScale)
                            radius: 5
                            color: rowMouse.containsMouse ? Kirigami.Theme.hoverColor : "transparent"

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: Math.round(8 * root.horizontalScale)
                                anchors.rightMargin: Math.round(8 * root.horizontalScale)
                                spacing: Math.max(7, Math.round(9 * root.horizontalScale))

                                Item {
                                    width: Math.max(12, Math.round(15 * Math.min(root.horizontalScale, root.verticalScale)))
                                    height: width

                                    Rectangle {
                                        anchors.fill: parent
                                        radius: width / 2
                                        color: root.bezelDark
                                        border.width: 1
                                        border.color: Qt.darker(root.statusColor(serviceRow.state), 1.55)
                                    }

                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: parent.width * 0.60
                                        height: width
                                        radius: width / 2
                                        color: "transparent"
                                        border.width: 1
                                        border.color: root.statusColor(serviceRow.state)
                                        opacity: serviceRow.state === "unknown" ? 0.45 : 0.95
                                    }

                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: parent.width * 0.24
                                        height: width
                                        radius: width / 2
                                        color: root.statusColor(serviceRow.state)
                                        opacity: serviceRow.state === "unknown" ? 0.45 : 1.0
                                    }
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0

                                    Text {
                                        Layout.fillWidth: true
                                        text: serviceRow.modelData.label
                                        color: Kirigami.Theme.textColor
                                        elide: Text.ElideRight
                                        font.pixelSize: Math.max(10, Math.round(12 * root.verticalScale))
                                    }

                                    Text {
                                        Layout.fillWidth: true
                                        text: serviceRow.modelData.detail + " · " + root.statusLabel(serviceRow.state)
                                        color: Kirigami.Theme.disabledTextColor
                                        elide: Text.ElideRight
                                        font.pixelSize: Math.max(8, Math.round(10 * root.verticalScale))
                                    }
                                }

                                Text {
                                    text: "↗"
                                    color: Kirigami.Theme.disabledTextColor
                                    font.pixelSize: Math.max(10, Math.round(13 * root.verticalScale))
                                }
                            }

                            MouseArea {
                                id: rowMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: Qt.openUrlExternally(serviceRow.modelData.url)
                            }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true

                    Text {
                        Layout.fillWidth: true
                        text: root.authorityReachable
                            ? i18n("hamFence · updated %1", root.ageText(root.nowEpoch))
                            : i18n("hamFence feed unavailable · last good %1", root.ageText(root.nowEpoch))
                        color: root.authorityReachable
                            ? Kirigami.Theme.disabledTextColor
                            : Kirigami.Theme.negativeTextColor
                        font.pixelSize: Math.max(8, Math.round(9 * root.verticalScale))
                        elide: Text.ElideRight
                    }

                    Text {
                        text: "↻"
                        color: Kirigami.Theme.textColor
                        font.pixelSize: Math.max(11, Math.round(14 * root.verticalScale))

                        MouseArea {
                            anchors.fill: parent
                            anchors.margins: -6
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.refresh()

                            QQC2.ToolTip.visible: containsMouse
                            QQC2.ToolTip.text: i18n("Refresh now")
                        }
                    }
                }
            }
        }
    }
}
