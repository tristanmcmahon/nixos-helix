import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasmoid
import "../code/activity.js" as Activity

// Three label-free local activity lamps: LLM, CPU, GPU, in that order.
//
// A consumer of the existing loopback Netdata child, not a monitoring system: one small context query per lamp
// every five seconds (the child's own collection cadence), no chart catalogue, no discovery, no daemon, no
// exposed port.
//
//   CPU  system.cpu                          busy time: every returned dimension except iowait and guest*
//   GPU  nvidia_smi.gpu_utilization          the single GPU's utilisation, not allocated VRAM
//   LLM  systemd.service.cpu.utilization     ollama.service CPU, in percent of ONE core. This is a PROCESS-ACTIVITY
//        (instance systemd_ollama.cpu)       PROXY: Netdata has no inference-specific signal, and neither a loaded
//                                            model nor an available server is evidence of inference. It can miss
//                                            requests shorter than a sample and fully GPU-bound decoding at low CPU.
//
// Lamps are softly shaded glass beads: lit = muted celadon with a faint halo, idle = dark glass with a faint
// highlight, unknown (stale sample, missing chart, HTTP error) = a flatter, darker, more transparent bead with no highlight.
PlasmoidItem {
    id: root

    // Plasma sizes a panel applet from the Layout hints on the root PlasmoidItem, not from the compact item: without
    // these it allots a square icon cell (about 32 px) and the three lamps overflow into their neighbours.
    Layout.minimumWidth: 3 * lampSize + 12
    Layout.preferredWidth: 3 * lampSize + 12
    Layout.minimumHeight: lampSize + 8
    Layout.preferredHeight: lampSize + 8
    readonly property string base: "http://127.0.0.1:19999/api/v2/data"
    readonly property var names: ["Local LLM (Ollama service CPU, a process-activity proxy)", "CPU", "GPU"]
    readonly property var units: ["% of one core", "%", "%"]
    readonly property int lampSize: 18
    property var values: [null, null, null]
    property var lit: [false, false, false]
    property var streak: [0, 0, 0]
    property var pending: null
    toolTipMainText: "Helix activity"
    toolTipSubText: "Local Netdata · five-second sampling"

    function applySample(index, value) {
        var v = values.slice(), l = lit.slice(), s = streak.slice()
        var next = Activity.step({lit: l[index], streak: s[index]}, value, Activity.BANDS[index])
        v[index] = value; l[index] = next.lit; s[index] = next.streak
        values = v; lit = l; streak = s
    }

    function poll(index) {
        if (index === 0 && pending) return
        if (index >= Activity.QUERIES.length) return
        var spec = Activity.QUERIES[index]
        var x = new XMLHttpRequest()
        pending = x
        var settled = false
        function finish(value) {
            if (settled) return
            settled = true
            timeout.stop()
            pending = null
            applySample(index, value)
            poll(index + 1)
        }
        x.onreadystatechange = function() {
            if (x.readyState !== XMLHttpRequest.DONE) return
            var value = null
            try {
                if (x.status === 200)
                    value = Activity.reduce(spec, JSON.parse(x.responseText), Date.now() / 1000)
            } catch (_) {}
            finish(value)
        }
        timeout.callback = function() { try { x.abort() } catch (_) {} finish(null) }
        try {
            x.open("GET", Activity.url(base, spec))
            timeout.restart()
            x.send()
        } catch (_) {
            finish(null)
        }
    }

    Timer {
        interval: 5000
        repeat: true
        running: true
        triggeredOnStart: true
        onTriggered: root.poll(0)
    }
    Timer {
        id: timeout
        property var callback: function() {}
        interval: 1500
        onTriggered: callback()
    }

    // The lamps are the panel face; a click opens a plain readout with the labels the lamps deliberately omit.
    fullRepresentation: Component {
        Item {
            implicitWidth: Kirigami.Units.gridUnit * 22
            implicitHeight: Kirigami.Units.gridUnit * 6
            Column {
                anchors.centerIn: parent
                spacing: Kirigami.Units.smallSpacing
                Repeater {
                    model: 3
                    delegate: QQC2.Label {
                        required property int index
                        readonly property var value: root.values[index]
                        text: root.names[index] + ": " + (value === null ? "unknown (no fresh Netdata sample)" :
                              Math.round(value) + " " + root.units[index] + (root.lit[index] ? " · active" : " · idle"))
                    }
                }
            }
        }
    }

    compactRepresentation: Component {
        Item {
            implicitWidth: 3 * root.lampSize + 12
            implicitHeight: root.lampSize + 8
            Row {
                anchors.centerIn: parent
                spacing: 6
                Repeater {
                    model: 3
                    delegate: Item {
                        id: lamp
                        required property int index
                        readonly property var value: root.values[index]
                        readonly property bool known: value !== null
                        readonly property bool active: known && root.lit[index]
                        width: root.lampSize
                        height: width
                        // Active: soft celadon. Idle: dark glass with a faint highlight. Unknown: flatter, darker, more
                        // transparent, with no highlight at all.
                        Item {
                            id: jewel
                            anchors.centerIn: parent
                            readonly property real d: Math.round(root.lampSize * 0.68)
                            width: d
                            height: d
                            // A softly shaded glass bead: no outline, no rings; a vertical tone gradient, a faint specular, and (only when
                            // lit) a very soft halo. Drawn directly: a custom component type, inline or in a separate file, stops these
                            // applets from loading under Plasma.
                            readonly property color toneTop: lamp.active ? "#9cc0bd" : (lamp.known ? "#3c4348" : "#2b3135")
                            readonly property color toneBottom: lamp.active ? "#5a827f" : (lamp.known ? "#21272a" : "#1b2023")
                            readonly property real glowAmount: lamp.active ? 0.7 : 0
                            readonly property real specAmount: lamp.active ? 0.16 : (lamp.known ? 0.10 : 0)
                            readonly property real bodyAlpha: lamp.active ? 0.92 : (lamp.known ? 0.9 : 0.6)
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
                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            QQC2.ToolTip.visible: containsMouse
                            QQC2.ToolTip.text: root.names[lamp.index] + " · " + (lamp.known ?
                                Math.round(lamp.value) + " " + root.units[lamp.index] + (lamp.active ? " · active" : " · idle") :
                                "unknown (no fresh Netdata sample)")
                        }
                    }
                }
            }
        }
    }
}
