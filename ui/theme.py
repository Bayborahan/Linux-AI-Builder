def generate_theme(theme_mode="dark", font_size=12):
    is_light = (theme_mode == "light")

    if is_light:
        bg_main = "#f1f5f9"
        bg_sub = "#ffffff"
        bg_card = "#e2e8f0"
        border_col = "#cbd5e1"
        text_main = "#0f172a"
        text_muted = "#64748b"
        accent_blue = "#0284c7"
        tab_active_bg = "#ffffff"
        btn_action_bg = "#ffffff"
        btn_action_hover = "#f8fafc"
        tooltip_bg = "#ffffff"
        tooltip_fg = "#0f172a"
        tooltip_border = "#94a3b8"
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

    return f"""
QMainWindow {{
    background-color: {bg_main};
}}

QWidget {{
    font-family: 'Inter', 'Ubuntu', 'Segoe UI', sans-serif;
    color: {text_main};
    font-size: {font_size}px;
}}

/* =========================================================================
   TOOLTIP DÜZELTMESİ: Siyah metin sorununu gideren net renk tanımları
   ========================================================================= */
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
    background: rgba(125, 125, 125, 0.1);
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
    background-color: {bg_card};
    border: 1px solid {border_col};
    border-radius: 6px;
    padding: 4px 10px;
    font-family: 'DejaVu Sans Mono', monospace;
    font-size: {font_size - 1}px;
    color: #c084fc;
}}

QComboBox, QLineEdit {{
    background-color: {bg_card};
    border: 1px solid {border_col};
    border-radius: 6px;
    padding: 6px 10px;
    color: {text_main};
    font-size: {font_size}px;
}}
QComboBox:focus, QLineEdit:focus {{
    border: 1px solid {accent_blue};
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
"""

DARK_THEME_QSS = generate_theme("dark", 12)
