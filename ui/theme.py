def generate_theme(theme_mode="dark", font_size=12):
    is_light = (theme_mode == "light")

    if is_light:
        bg_main = "#f1f5f9"
        bg_sub = "#ffffff"
        bg_card = "#e2e8f0"
        border_col = "#cbd5e1"
        text_main = "#0f172a"
        text_muted = "#475569"
        accent_blue = "#0284c7"
        tab_active_bg = "#ffffff"
        btn_action_bg = "#ffffff"
        btn_action_hover = "#f8fafc"
        tooltip_bg = "#ffffff"
        tooltip_fg = "#0f172a"
        tooltip_border = "#94a3b8"
        scroll_handle = "#94a3b8"
        badge_bg = "#e2e8f0"
    else:
        bg_main = "#1e1e1e"
        bg_sub = "#252526"
        bg_card = "#141415"
        border_col = "#383838"
        text_main = "#cccccc"
        text_muted = "#94a3b8"
        accent_blue = "#38bdf8"
        tab_active_bg = "#1e1e1e"
        btn_action_bg = "#252526"
        btn_action_hover = "#323233"
        tooltip_bg = "#27272a"
        tooltip_fg = "#f4f4f5"
        tooltip_border = "#52525b"
        scroll_handle = "#3f3f46"
        badge_bg = "#18181b"

    return f"""
QMainWindow, QDialog {{
    background-color: {bg_main};
    color: {text_main};
}}

QWidget {{
    font-family: 'Inter', 'Ubuntu', 'Segoe UI', sans-serif;
    color: {text_main};
    font-size: {font_size}px;
}}

QSplitter::handle {{
    background-color: {border_col};
}}

QScrollArea, QStackedWidget {{
    background-color: {bg_main};
    border: none;
}}

QScrollArea > QWidget > QWidget {{
    background-color: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 0px;
}}
QScrollBar::handle:vertical {{
    background: {scroll_handle};
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QToolTip {{
    background-color: {tooltip_bg};
    color: {tooltip_fg};
    border: 1px solid {tooltip_border};
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 11px;
    font-weight: 500;
}}

#headerToolbar {{
    background-color: {bg_sub};
    border-bottom: 1px solid {border_col};
    min-height: 48px;
    padding: 0 10px;
}}

.iconOnlyBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 5px;
}}
.iconOnlyBtn:hover {{
    background: {btn_action_hover};
    border: 1px solid {border_col};
}}

#segmentedTabsContainer {{
    background-color: {bg_card};
    border: 1px solid {border_col};
    border-radius: 8px;
    padding: 2px;
}}

#segmentedTabBtn {{
    background: transparent;
    color: {text_muted};
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    font-size: {font_size}px;
    font-weight: 500;
}}
#segmentedTabBtn:hover {{
    color: {text_main};
    background: rgba(125, 125, 125, 0.12);
}}
#segmentedTabBtn:checked {{
    background-color: {tab_active_bg};
    color: {accent_blue};
    font-weight: 600;
}}

.actionBtn {{
    background-color: {btn_action_bg};
    color: {text_main};
    border: 1px solid {border_col};
    border-radius: 6px;
    padding: 6px 12px;
    font-size: {font_size - 1}px;
    font-weight: 500;
}}
.actionBtn:hover {{
    background-color: {btn_action_hover};
}}

#btnRun {{
    background-color: #10b981;
    color: #ffffff;
    font-weight: 600;
    font-size: {font_size}px;
    padding: 6px 14px;
    border-radius: 6px;
    border: none;
}}
#btnRun:hover {{ background-color: #059669; }}

#btnSave {{
    background-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
    font-size: {font_size}px;
    padding: 6px 14px;
    border-radius: 6px;
    border: none;
}}
#btnSave:hover {{ background-color: #1d4ed8; }}

#ramBadge {{
    background-color: {badge_bg};
    border: 1px solid {border_col};
    border-radius: 6px;
    padding: 4px 10px;
    font-family: 'DejaVu Sans Mono', monospace;
    font-size: {font_size - 1}px;
    color: {"#7c3aed" if is_light else "#c084fc"};
}}

QComboBox, QLineEdit, QTextEdit {{
    background-color: {bg_sub if is_light else bg_card};
    border: 1px solid {border_col};
    border-radius: 6px;
    padding: 6px 10px;
    color: {text_main};
    font-size: {font_size}px;
}}
QComboBox:focus, QLineEdit:focus, QTextEdit:focus {{
    border: 1px solid {accent_blue};
}}
QComboBox QAbstractItemView {{
    background-color: {bg_sub};
    color: {text_main};
    border: 1px solid {border_col};
    selection-background-color: {accent_blue};
    selection-color: #ffffff;
}}

QCheckBox {{
    color: {text_main};
    spacing: 8px;
}}

QSlider::groove:horizontal {{
    height: 4px;
    background: {border_col};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {accent_blue};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: #ffffff;
    border: 2px solid {accent_blue};
    width: 14px;
    margin-top: -5px;
    margin-bottom: -5px;
    border-radius: 7px;
}}

QTreeView {{
    background-color: {bg_sub};
    border: none;
    border-right: 1px solid {border_col};
    color: {text_main};
    font-size: {font_size}px;
}}
QTreeView::item:selected {{
    background-color: rgba(59, 130, 246, 0.2);
    color: {accent_blue};
}}

#chatSidebar {{
    background-color: {bg_main};
}}

#chatStatusBar, #chatInputContainer {{
    background-color: {bg_sub};
    border: 1px solid {border_col};
    border-radius: 6px;
}}

#terminalHeader {{
    background-color: {bg_sub};
    border-top: 1px solid {border_col};
    border-bottom: 1px solid {border_col};
}}

#editorWelcomePage {{
    background-color: {bg_main};
}}

#editorWelcomeCard {{
    background-color: {bg_sub};
    border: 1px solid {border_col};
    border-radius: 14px;
}}

#flyoutRightStack, #flyoutScroll, #flyoutPage {{
    background-color: {bg_sub if is_light else "#1e1e1e"};
}}

#flyoutCardBox {{
    background-color: {"#f8fafc" if is_light else "#18181b"};
    border: 1px solid {border_col};
    border-radius: 8px;
}}

QMenu {{
    background-color: {bg_sub};
    color: {text_main};
    border: 1px solid {border_col};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 14px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {accent_blue};
    color: #ffffff;
}}
QMenu::separator {{
    height: 1px;
    background: {border_col};
    margin: 4px 6px;
}}
"""

DARK_THEME_QSS = generate_theme("dark", 12)
