import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

WizardPage {
    id: page
    step: 2
    heading: "Choose your apps"
    subheading: "Start with a preset or pick apps one by one. Everything is optional and can be added later."

    // IDs must match APP_PACMAN / APP_FLATPAK in main.py.
    property var groups: [
        { label: "ReyOS Apps", icon: "applications-utilities", apps: [
            { id: "reyos-reader", label: "ReyOS Reader", desc: "PDF & document viewer", icon: "reyos-reader", checked: true },
            { id: "reyos-device-preview", label: "ReyOS Device Preview", desc: "Preview iPhone, iPad & Apple TV layouts", icon: "reyos-device-preview", badge: "ALPHA", checked: false },
        ] },
        { label: "Gaming", icon: "applications-games", apps: [
            { id: "steam", label: "Steam", desc: "Game store & launcher", icon: "steam", checked: false },
            { id: "lutris", label: "Lutris", desc: "Non-Steam & Windows games", icon: "lutris", checked: false },
            { id: "retroarch", label: "RetroArch", desc: "Retro console emulation", icon: "retroarch", checked: false },
            { id: "perf-tools", label: "Performance Tools", desc: "GameMode, MangoHud", icon: "speedometer", checked: false },
            { id: "wine", label: "Wine", desc: "Run Windows apps & games", icon: "wine", checked: false },
        ] },
        { label: "Dev Tools", icon: "applications-development", apps: [
            { id: "vscode", label: "VS Code", desc: "Code editor", icon: "com.visualstudio.code", checked: false },
            { id: "docker", label: "Docker", desc: "Containers", icon: "docker", checked: false },
            { id: "neovim", label: "Neovim", desc: "Terminal text editor", icon: "nvim", checked: false },
            { id: "base-devel", label: "Base Dev Tools", desc: "Compilers & build tools", icon: "applications-development", checked: false },
        ] },
        { label: "Browsers", icon: "applications-internet", apps: [
            { id: "brave", label: "Brave", desc: "Privacy-focused browser", icon: "com.brave.Browser", checked: false },
            { id: "opera", label: "Opera", desc: "Feature-rich browser", icon: "com.opera.Opera", checked: false },
            { id: "chromium", label: "Chromium", desc: "Open-source Chrome base", icon: "chromium", checked: false },
        ] },
        { label: "Remote Help", icon: "krdc", apps: [
            { id: "rustdesk", label: "RustDesk", desc: "Get or give remote help", icon: "com.rustdesk.RustDesk", checked: false },
            { id: "anydesk", label: "AnyDesk", desc: "Connect to other PCs (can't share this screen yet)", icon: "com.anydesk.Anydesk", checked: false },
        ] },
        { label: "Creative", icon: "applications-graphics", apps: [
            { id: "gimp", label: "GIMP", desc: "Image editor", icon: "gimp", checked: false },
            { id: "krita", label: "Krita", desc: "Digital painting", icon: "krita", checked: false },
            { id: "obs-studio", label: "OBS Studio", desc: "Screen recording & streaming", icon: "com.obsproject.Studio", checked: false },
        ] },
        { label: "Office", icon: "applications-office", apps: [
            { id: "libreoffice", label: "LibreOffice", desc: "Documents, spreadsheets, slides", icon: "libreoffice-startcenter", checked: false },
        ] },
        { label: "System", icon: "applications-system", apps: [
            { id: "btop", label: "btop", desc: "CPU, GPU, RAM, disk & network monitor", icon: "utilities-system-monitor", checked: false },
            { id: "partitionmanager", label: "KDE Partition Manager", desc: "Disks & partitions", icon: "partitionmanager", checked: false },
            { id: "fwupd", label: "Firmware Updater", desc: "BIOS, SSD & device firmware", icon: "system-software-update", checked: false },
            { id: "filelight", label: "Filelight", desc: "See what uses disk space", icon: "filelight", checked: false },
            { id: "bleachbit", label: "BleachBit", desc: "Clean caches & temp files", icon: "bleachbit", checked: false },
        ] },
    ]

    // One tap selects a bundle; tapping it again clears that bundle.
    readonly property var presets: [
        { id: "gamer", label: "Gamer", icon: "input-gaming", apps: ["steam", "lutris", "perf-tools", "wine"] },
        { id: "developer", label: "Developer", icon: "applications-development", apps: ["vscode", "docker", "base-devel", "neovim"] },
        { id: "creator", label: "Creator", icon: "draw-brush", apps: ["gimp", "krita", "obs-studio"] },
        { id: "everyday", label: "Everyday", icon: "user-home", apps: ["libreoffice", "rustdesk", "filelight"] },
    ]

    property int revision: 0   // bumped on every change so bindings re-read groups
    function isChecked(id) {
        revision
        for (const g of groups) for (const a of g.apps) if (a.id === id) return a.checked
        return false
    }
    function setChecked(id, value) {
        for (const g of groups) for (const a of g.apps) if (a.id === id) a.checked = value
        revision++
    }
    function presetActive(p) {
        revision
        return p.apps.every(id => isChecked(id))
    }
    function selected() {
        revision
        const out = []
        for (const g of groups) for (const a of g.apps) if (a.checked) out.push({ id: a.id, label: a.label, icon: a.icon, fallback: g.icon })
        return out
    }
    readonly property int selectedCount: { revision; return selected().length }

    nextText: selectedCount > 0 ? "Next (" + selectedCount + " selected)" : "Next"
    onNextClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("DriversPage.qml"), { selectedApps: selected() })

    extraButtons: [
        ReyButton {
            kind: "link"
            text: "More apps in Discover"
            icon.name: "plasmadiscover"
            onClicked: backend.openDiscover()
        }
    ]

    // Presets
    RowLayout {
        Layout.fillWidth: true
        spacing: Kirigami.Units.largeSpacing
        Repeater {
            model: page.presets
            delegate: Controls.AbstractButton {
                id: preset
                required property var modelData
                readonly property bool active: page.presetActive(modelData)
                Layout.fillWidth: true
                Layout.preferredWidth: 1   // equal widths
                implicitHeight: 44
                hoverEnabled: true
                Accessible.role: Accessible.Button
                Accessible.name: modelData.label + " preset" + (active ? ", selected" : "")
                onClicked: {
                    const on = !active
                    for (const id of modelData.apps) page.setChecked(id, on)
                }
                background: Rectangle {
                    radius: 22
                    color: preset.active ? ReyOSStyle.accent : preset.hovered ? ReyOSStyle.surfaceHover : ReyOSStyle.surface
                    border.width: preset.visualFocus ? 2 : 1
                    border.color: preset.visualFocus ? ReyOSStyle.text : preset.active ? ReyOSStyle.accent : ReyOSStyle.border
                }
                contentItem: RowLayout {
                    spacing: Kirigami.Units.smallSpacing
                    Item { Layout.fillWidth: true }
                    Kirigami.Icon {
                        source: preset.modelData.icon
                        Layout.preferredWidth: Kirigami.Units.iconSizes.smallMedium
                        Layout.preferredHeight: Kirigami.Units.iconSizes.smallMedium
                        color: preset.active ? ReyOSStyle.textOnAccent : ReyOSStyle.text
                        isMask: true
                    }
                    Controls.Label {
                        text: preset.modelData.label
                        font.bold: true
                        color: preset.active ? ReyOSStyle.textOnAccent : ReyOSStyle.text
                    }
                    Item { Layout.fillWidth: true }
                }
            }
        }
    }

    Controls.ScrollView {
        id: scroller
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            width: scroller.availableWidth
            spacing: Kirigami.Units.largeSpacing

            Repeater {
                model: page.groups
                delegate: ColumnLayout {
                    id: groupDelegate
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing

                    Controls.Label {
                        text: groupDelegate.modelData.label.toUpperCase()
                        font.bold: true
                        font.letterSpacing: 1.5
                        font.pointSize: 9
                        color: ReyOSStyle.accent
                        Layout.topMargin: Kirigami.Units.smallSpacing
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        Layout.rightMargin: Kirigami.Units.largeSpacing   // room for the scrollbar
                        columns: scroller.availableWidth > 640 ? 2 : 1
                        columnSpacing: Kirigami.Units.largeSpacing
                        rowSpacing: Kirigami.Units.largeSpacing
                        Repeater {
                            model: groupDelegate.modelData.apps
                            delegate: AppCard {
                                required property var modelData
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1   // equal columns
                                label: modelData.label
                                desc: modelData.desc
                                iconName: modelData.icon
                                fallbackIcon: groupDelegate.modelData.icon
                                badge: modelData.badge || ""
                                checked: page.isChecked(modelData.id)
                                onClicked: page.setChecked(modelData.id, !checked)
                            }
                        }
                    }
                }
            }
        }
    }
}
