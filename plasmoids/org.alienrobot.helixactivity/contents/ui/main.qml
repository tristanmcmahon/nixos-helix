import QtQuick
import QtQuick.Controls as QQC2
import org.kde.plasma.plasmoid

PlasmoidItem {
    id: root
    readonly property string base: "http://127.0.0.1:19999/api/v1/"
    property string gpuChart: ""
    property string llmChart: ""
    property bool llmLegacy: false
    property var values: [null, null, null]
    property var pending: null
    property double nextDiscovery: 0
    readonly property var names: ["Local LLM", "CPU", "GPU"]
    readonly property var thresholds: [5, 10, 5]
    readonly property int lampSize: 18
    toolTipMainText: "Helix activity"
    toolTipSubText: "Local Netdata · five-second sampling"

    function setValue(index, value) {
        var copy = values.slice()
        copy[index] = value
        values = copy
    }
    function query(path, done) {
        var x = new XMLHttpRequest()
        pending = x
        x.onreadystatechange = function() {
            if (x.readyState !== XMLHttpRequest.DONE || pending !== x)
                return
            timeout.stop()
            pending = null
            var data = null
            try {
                if (x.status === 200)
                    data = JSON.parse(x.responseText)
            } catch (_) {}
            done(data)
        }
        timeout.callback = done
        try {
            x.open("GET", base + path)
            timeout.restart()
            x.send()
        } catch (_) {
            timeout.stop()
            pending = null
            done(null)
        }
    }
    function readMetric(chart, dimension, cpu, done) {
        if (!chart) { done(null); return }
        query("data?chart=" + encodeURIComponent(chart) +
              "&after=-15&points=3&format=json&options=seconds", function(p) {
            if (!p || !Array.isArray(p.labels) || !Array.isArray(p.data)) {
                done(null); return
            }
            var now = Date.now()/1000
            var row = p.data.filter(function(r) {
                return Array.isArray(r) && typeof r[0] === "number" &&
                       r[0] >= now-15 && r[0] <= now+5
            }).sort(function(a,b){return b[0]-a[0]})[0]
            if (!row) { done(null); return }
            function valid(v) { return typeof v === "number" && isFinite(v) && v >= 0 }
            if (cpu) {
                var idle = p.labels.indexOf("idle")
                if (idle > 0 && valid(row[idle]) && row[idle] <= 100) {
                    done(100-row[idle]); return
                }
                var sum = 0, count = 0
                for (var i=1; i<p.labels.length; i++) {
                    if (p.labels[i] === "idle") continue
                    if (!valid(row[i])) { done(null); return }
                    sum += row[i]; count++
                }
                done(count && (chart !== "system.cpu" || sum <= 100.5) ?
                     (chart === "system.cpu" ? Math.min(sum,100) : sum) : null)
            } else {
                var j = p.labels.indexOf(dimension)
                done(j > 0 && valid(row[j]) ? row[j] : null)
            }
        })
    }
    function pollLlm() {
        if (!llmChart) { setValue(0, null); return }
        readMetric(llmChart, "ollama", !llmLegacy, function(v) {
            setValue(0, v)
            if (v === null) llmChart = ""
        })
    }
    function pollGpu() {
        if ((!gpuChart || !llmChart) && Date.now() >= nextDiscovery) {
            nextDiscovery = Date.now() + 60000
            query("charts", function(p) {
                var ids = p && p.charts ? Object.keys(p.charts).filter(function(k) {
                    return p.charts[k].context === "nvidia_smi.gpu_utilization"
                }) : []
                // Helix has one GPU. Ambiguous discovery remains unknown.
                gpuChart = ids.length === 1 ? ids[0] : ""
                var charts = p && p.charts ? p.charts : {}
                var llm = Object.keys(charts).filter(function(k) {
                    var c = charts[k]
                    return c.context === "app.cpu_utilization" && c.chart_labels &&
                           c.chart_labels.app_group === "ollama"
                })
                llmLegacy = Boolean(llm.length !== 1 && charts["apps.cpu"] &&
                    charts["apps.cpu"].dimensions && charts["apps.cpu"].dimensions.ollama)
                llmChart = llm.length === 1 ? llm[0] : llmLegacy ? "apps.cpu" : ""
                pollGpu()
            })
            return
        }
        readMetric(gpuChart, "gpu", false, function(v) {
            setValue(2, v !== null && v <= 100 ? v : null)
            if (v === null) gpuChart = ""
            pollLlm()
        })
    }
    function poll() {
        if (pending) return
        readMetric("system.cpu", "", true, function(v) {
            setValue(1, v)
            pollGpu()
        })
    }
    Timer {
        interval: 5000
        repeat: true
        running: true
        triggeredOnStart: true
        onTriggered: root.poll()
    }
    Timer {
        id: timeout
        property var callback
        interval: 1500
        onTriggered: {
            var x = root.pending
            root.pending = null
            if (x) x.abort()
            callback(null)
        }
    }
    compactRepresentation: Item {
        implicitWidth: 3*root.lampSize + 12
        implicitHeight: root.lampSize + 8
        Row {
            anchors.centerIn: parent
            spacing: 6
            Repeater {
                model: 3
                delegate: Rectangle {
                    required property int index
                    readonly property var value: root.values[index]
                    readonly property bool active: value !== null && value > root.thresholds[index]
                    width: root.lampSize
                    height: width
                    radius: width/2
                    color: "#151a14"
                    border.width: 1
                    border.color: active ? "#ba987e" : "#5a5754"
                    Rectangle {
                        anchors.centerIn: parent
                        width: parent.width * 0.45
                        height: width
                        radius: width/2
                        color: parent.value === null ? "#777777" :
                               parent.active ? "#ba987e" : "#3a342e"
                        opacity: parent.value === null ? 0.35 : 1
                    }
                    MouseArea {
                        anchors.fill: parent
                        hoverEnabled: true
                        QQC2.ToolTip.visible: containsMouse
                        QQC2.ToolTip.text: root.names[parent.index] + (parent.index === 0 ? " (Ollama CPU proxy)" : "") + " · " +
                            (parent.value === null ? "unavailable / unqualified" :
                             Math.round(parent.value) + (parent.index === 0 ? "% of one core" : "%"))
                    }
                }
            }
        }
    }
}
