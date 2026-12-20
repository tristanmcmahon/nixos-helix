import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

Kirigami.FormLayout {
    QQC2.Label {
        Kirigami.FormData.label: i18n("Thresholds:")
        text: i18n("Fixed. See contents/code/activity.js.")
    }
}
