import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as Plasma5Support

// Helix Power Knob — PROTOTYPE (hamLife #831, increment 1). Shipped by desktop/plasmoids.nix and placed in the Helix
// panel by `scripts/panel-consolidate.py add-knob --accept` (attended); still preview-only.
//
// A view over `helix-environment knob status --json`, the same state the CLI and hotkeys use
// (~/.local/state/helix/environment/knob.json plus a live read-only snapshot). It shows mode, requested and
// enforced watts, measured GPU board draw, headroom, override status and why.
//
// Profile buttons run `helix-environment knob set <mode>` WITHOUT the apply flag: the prototype only shows the plan
// the CLI would execute. Applying needs the separately reviewed helix-gpu-power-limit@.service and an
// attended activation (docs/environment-governor.md); until then this applet cannot change anything.
PlasmoidItem {
    id: root

    property var status: null
    property string plan: ""
    property string error: ""
    readonly property var gpu: status ? status.gpu : null
    readonly property var knob: status ? status.knob : null

    function w(sig) {
        if (!sig) return "unknown"
        if (sig.status !== "ok" || sig.value === null) return sig.status.toUpperCase()
        return Math.round(sig.value) + " W"
    }
    function headroom() {
        if (!gpu || gpu.board_power_w.status !== "ok" || gpu.limit_enforced_w.status !== "ok") return "unknown"
        return Math.round(gpu.limit_enforced_w.value - gpu.board_power_w.value) + " W"
    }
    function override() {
        if (!knob || !knob.mode || knob.mode === "released") return "none"
        if (knob.override_until === null || knob.override_until === undefined) return "until released"
        if (knob.override_until * 1000 <= Date.now()) return "expired"
        return "until " + Qt.formatTime(new Date(knob.override_until * 1000), "hh:mm")
    }

    toolTipMainText: "Helix power knob (prototype)"
    toolTipSubText: status ? status.decision.headline : "reading…"

    Plasma5Support.DataSource {
        id: runner
        engine: "executable"
        connectedSources: []
        onNewData: (source, data) => {
            disconnectSource(source)
            if (data["exit code"] !== 0 && source.indexOf(" set ") < 0) {
                root.error = (data.stderr || "helix-environment failed").slice(0, 200)
                return
            }
            if (source.indexOf("knob status") >= 0) {
                try { root.status = JSON.parse(data.stdout); root.error = "" } catch (e) { root.error = "unreadable status" }
            } else {
                try {
                    var r = JSON.parse(data.stdout)
                    root.plan = r.plan.refused ? ("Refused: " + r.plan.refused)
                        : ("Dry run: would run `" + r.command.join(" ") + "` (" + r.plan.why + ")")
                } catch (e) { root.plan = "unreadable plan" }
            }
        }
    }

    function refresh() { runner.connectSource("helix-environment knob status --json") }
    // Never the apply flag, deliberately: see the header (a test asserts it is absent from this file).
    function preview(mode) { runner.connectSource("helix-environment knob set " + mode + " --json") }

    // Each status call takes a full read-only snapshot, so poll quickly only while the popup is open.
    Timer { interval: root.expanded ? 5000 : 60000; running: true; repeat: true; triggeredOnStart: true; onTriggered: root.refresh() }
    onExpandedChanged: if (expanded) refresh()

    compactRepresentation: QQC2.Label {
        text: root.gpu ? root.w(root.gpu.limit_requested_w) : "…"
        MouseArea { anchors.fill: parent; onClicked: root.expanded = !root.expanded }
    }

    fullRepresentation: ColumnLayout {
        Layout.minimumWidth: Kirigami.Units.gridUnit * 22
        spacing: Kirigami.Units.smallSpacing

        Kirigami.Heading { level: 4; text: "Helix power knob — prototype, dry run only" }
        Kirigami.FormLayout {
            QQC2.Label { Kirigami.FormData.label: "Mode:"; text: root.knob && root.knob.mode ? root.knob.mode : "stock (no knob state)" }
            QQC2.Label { Kirigami.FormData.label: "Requested / enforced:"; text: root.gpu ? root.w(root.gpu.limit_requested_w) + " / " + root.w(root.gpu.limit_enforced_w) : "unknown" }
            QQC2.Label { Kirigami.FormData.label: "Measured (GPU board):"; text: root.gpu ? root.w(root.gpu.board_power_w) : "unknown" }
            QQC2.Label { Kirigami.FormData.label: "Headroom:"; text: root.headroom() }
            QQC2.Label { Kirigami.FormData.label: "Override:"; text: root.override() }
            QQC2.Label { Kirigami.FormData.label: "Why:"; text: root.status ? root.status.decision.headline : "…"; wrapMode: Text.Wrap; Layout.maximumWidth: Kirigami.Units.gridUnit * 16 }
            QQC2.Label { Kirigami.FormData.label: "Undo:"; text: root.status ? root.status.decision.undo : "…"; wrapMode: Text.Wrap; Layout.maximumWidth: Kirigami.Units.gridUnit * 16 }
            QQC2.Label { Kirigami.FormData.label: "GPU temperature:"; text: root.gpu && root.gpu.temperature_c && root.gpu.temperature_c.value !== null ? Math.round(root.gpu.temperature_c.value) + " °C" : "unknown" }
            QQC2.Label { Kirigami.FormData.label: "Governor:"; text: root.status && root.status.decision.live ? root.status.decision.live : "shadow only"; wrapMode: Text.Wrap; Layout.maximumWidth: Kirigami.Units.gridUnit * 16 }
        }
        // An interrupted knob action leaves a pending marker; recovery is a state-only CLI command, never run from here.
        QQC2.Label {
            visible: !!(root.knob && root.knob.pending)
            text: "Last knob action's outcome is unknown: run `helix-environment knob recover` in a terminal"
            color: Kirigami.Theme.neutralTextColor; wrapMode: Text.Wrap; Layout.fillWidth: true
        }
        RowLayout {
            Repeater {
                model: ["restore", "stock", "balanced", "quiet"]
                QQC2.Button { text: modelData; onClicked: root.preview(modelData) }
            }
        }
        QQC2.Label { text: root.plan; wrapMode: Text.Wrap; Layout.fillWidth: true; visible: root.plan !== "" }
        QQC2.Label { text: root.error; color: Kirigami.Theme.negativeTextColor; visible: root.error !== ""; Layout.fillWidth: true }
    }
}
