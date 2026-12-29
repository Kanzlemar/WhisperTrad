# WhisperTrad Settings GUI (PySide6 + PyQt-Fluent-Widgets).
# Reads and writes the shared settings file through the config store, so the
# running main app (which shares the store in-process) picks changes up from
# the snapshot immediately. Not imported by the main app (which avoids the
# PySide6 dependency); run standalone, e.g.
#   python settings_gui.py [path-to-settings.json]
import os
import queue
import sys
import threading
import traceback

import audio_io
import autostart
import config_store
import gpu_info
import hotkey_chord
import model_fit
import model_hub
import model_manager as mm
import model_resolution as mr
import paths
import runtime_deps

from settings import (
    BRAND_ACCENT,
    DEFAULTS,
    LANGUAGES,
    VALID_MODEL_DEVICES,
    installed_entry,
    is_installed,
    onboarding_completed,
    start_at_login,
    ui_accent,
    ui_theme,
)

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "settings.json")


def _autostart_applied(cfg):
    """The startup channels' actual state; falls back to persisted intent.

    True when either the Run key or the Task Scheduler logon task is armed —
    the approval toggle can silently swallow the Run key (the Sep-2026
    incident), so the task is the tiebreaker, not the registry alone.
    """
    try:
        if autostart.is_enabled():
            return True
    except Exception:
        pass
    try:
        if autostart.task_is_enabled():
            return True
    except Exception:
        pass
    try:
        return start_at_login(cfg)
    except Exception:
        return False


def _have_gui():
    """True when PySide6 + qfluentwidgets are importable without error."""
    try:
        import PySide6  # noqa: F401
        import qfluentwidgets  # noqa: F401
        return True
    except Exception:
        return False


_HAS_GUI = _have_gui()


# ---- control-centre shell palette (ticket 01) ------------------------------
# One home for the shell's colour tokens. Ticket 02 extends this into the full
# dark-first tile palette; the shell chrome only reads resolved tokens from
# _palette() so no component carries raw hex of its own.
_PALETTE = {
    "dark": {
        "canvas": "#0B1220",
        "surface": "#141D2E",
        "border": "#2B3B53",
        "text": "#F1F5F9",
        "caption": "#7E8DA5",
        "accent": BRAND_ACCENT,
        "success": "#6EE7B7",
        "keycap_bg": "#202D43",
        "keycap_border": "#3D5371",
        "keycap_text": "#E8F6FF",
        "hover": "#1E2D45",
        "track": "#2B3B53",
        "danger": "#FCA5A5",
        # 模型 tab: input fields, status chips, soft fills
        "field_bg": "#0E1728",
        "field_border": "#3D5371",
        "chip_bg": "#1A2740",
        "success_bg": "#123329",
        "success_border": "#1E5A4A",
        "accent_soft": "#0F3145",
    },
    "light": {
        "canvas": "#F3F4F7",
        "surface": "#FFFFFF",
        "border": "#DDE1E8",
        "text": "#111827",
        "caption": "#6B7280",
        "accent": BRAND_ACCENT,
        "success": "#047857",
        "keycap_bg": "#EEF2F7",
        "keycap_border": "#CBD5E1",
        "keycap_text": "#111827",
        "hover": "#EEF2F7",
        "track": "#DDE1E8",
        "danger": "#B91C1C",
        "field_bg": "#FFFFFF",
        "field_border": "#CBD5E1",
        "chip_bg": "#F1F3F7",
        "success_bg": "#E6F6EF",
        "success_border": "#A7E3CC",
        "accent_soft": "#E0F6FD",
    },
}


def _is_hex_color(value):
    if not isinstance(value, str) or len(value) != 7 or not value.startswith("#"):
        return False
    try:
        int(value[1:], 16)
    except ValueError:
        return False
    return True


def _contrast_text(color):
    """Readable foreground for an accent fill (deep navy or white)."""
    return "#062333" if _relative_luminance(color) > 0.35 else "#FFFFFF"


def _palette(dark, accent=None):
    """Resolved shell palette: the token set for the theme + current accent."""
    tokens = dict(_PALETTE["dark" if dark else "light"])
    if _is_hex_color(accent):
        tokens["accent"] = accent
    tokens["on_accent"] = _contrast_text(tokens["accent"])
    # accent as *text* on the tile surface: the brand cyan is fine on the
    # dark canvas but needs a darkened variant on white (WCAG AA-ish 4.5:1).
    tokens["accent_text"] = _readable_accent(tokens["accent"], tokens["surface"])
    return tokens


def _relative_luminance(color):
    channels = [int(color[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]

    def linear(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(a, b):
    la, lb = _relative_luminance(a), _relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _readable_accent(color, surface):
    """Return accent unchanged when it reads on surface, else a darker mix."""
    if _contrast_ratio(color, surface) >= 4.5:
        return color
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    for step in range(1, 101):
        factor = 1 - step / 100.0
        candidate = "#%02X%02X%02X" % (
            round(r * factor), round(g * factor), round(b * factor))
        if _contrast_ratio(candidate, surface) >= 4.5:
            return candidate
    return "#000000"


def _gpu_compute_args(cfg, snap):
    """(requested_compute_type, supported_types) shared by GPU tile & rows."""
    requested = (cfg.get("model") or {}).get("compute_type", "auto")
    supported = (snap or {}).get("compute_types") or []
    return requested, supported


def _model_summary(model_name, compute, cfg):
    """The (display name, device label, compute type) of the 目前模型 tiles.

    ``compute`` is the combo's raw ``cuda``/``cpu`` value; the summary follows
    the (possibly unsaved) control choice, not cfg alone.
    """
    model_cfg = dict(cfg.get("model") or {})
    model_cfg["device"] = compute or "cuda"
    device_name, compute_type = mr.device_compute({"model": model_cfg})
    label = {"cuda": "CUDA", "cpu": "CPU"}.get(
        device_name, str(device_name).upper())
    return model_name or "未揀模型", label, compute_type


def _unique_device_names():
    """Input-device names with the raw 'default' entry first.

    One physical mic appears once per host API (MME/DirectSound/WASAPI/
    WDM-KS); show unique names. resolve_device picks the WASAPI variant when
    a name matches several, so order here just needs to be stable, not
    authoritative.
    """
    names = [d["name"] for d in audio_io.list_input_devices()]
    seen = set()
    uniq = []
    for name in names:
        if name not in seen:
            seen.add(name)
            uniq.append(name)
    return ["default"] + uniq


if _HAS_GUI:
    from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401
    from qfluentwidgets import (
        ColorPickerButton,
        ComboBox,
        InfoBar,
        InfoBarPosition,
        LineEdit,
        PrimaryPushButton,
        PushButton,
        SearchLineEdit,
        SwitchButton,
        Theme,
        isDarkTheme,
        setCustomStyleSheet,
        setTheme,
        setThemeColor,
    )

    _NATIVE_WIN32_ICONS = {}

    def _app_window_icon():
        """Load the bundled Concept C ``.ico`` for Qt windows (or empty)."""
        path = paths.app_icon_file()
        if os.path.isfile(path):
            return QtGui.QIcon(path)
        return QtGui.QIcon()

    def _load_native_win32_icons(path, dpi=96):
        """Load and cache Win32 (big, small) HICON handles for ``path``."""
        cached = _NATIVE_WIN32_ICONS.get((path, dpi))
        if cached is not None:
            return cached
        import ctypes
        import ctypes.wintypes as wt

        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.LoadImageW.argtypes = [
            wt.HINSTANCE, wt.LPCWSTR, wt.UINT,
            ctypes.c_int, ctypes.c_int, wt.UINT,
        ]
        u32.LoadImageW.restype = wt.HANDLE
        u32.GetSystemMetrics.argtypes = [ctypes.c_int]
        u32.GetSystemMetrics.restype = ctypes.c_int
        try:
            u32.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wt.UINT]
            u32.GetSystemMetricsForDpi.restype = ctypes.c_int
            cx_big = u32.GetSystemMetricsForDpi(11, dpi)   # SM_CXICON
            cy_big = u32.GetSystemMetricsForDpi(12, dpi)   # SM_CYICON
            cx_sm = u32.GetSystemMetricsForDpi(49, dpi)    # SM_CXSMICON
            cy_sm = u32.GetSystemMetricsForDpi(50, dpi)    # SM_CYSMICON
        except Exception:
            cx_big = u32.GetSystemMetrics(11)
            cy_big = u32.GetSystemMetrics(12)
            cx_sm = u32.GetSystemMetrics(49)
            cy_sm = u32.GetSystemMetrics(50)

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        hbig = u32.LoadImageW(None, path, IMAGE_ICON, cx_big, cy_big, LR_LOADFROMFILE)
        hsmall = u32.LoadImageW(None, path, IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE)
        result = (hbig, hsmall)
        if hbig or hsmall:
            _NATIVE_WIN32_ICONS[(path, dpi)] = result
        return result

    def _apply_native_window_icon(widget):
        """Override Qt's default ``IDI_APPLICATION`` Win32 class icon.

        PyInstaller embeds the app ``.ico`` as integer resource ``1``, whereas
        ``qwindows.dll`` only searches for string ``"IDI_ICON1"`` and falls
        back to the generic window-box icon for ``GCLP_HICON``/``GCLP_HICONSM``.
        Windows 11's taskbar reads those class icons, so ``setWindowIcon()``
        alone updates the titlebar/preview header while leaving the taskbar
        button stuck on the generic placeholder icon.
        """
        if sys.platform != "win32":
            return
        if QtGui.QGuiApplication.platformName() != "windows":
            return
        path = paths.app_icon_file()
        if not os.path.isfile(path):
            return
        try:
            import ctypes
            import ctypes.wintypes as wt

            hwnd = int(widget.winId())
            if not hwnd:
                return
            u32 = ctypes.WinDLL("user32", use_last_error=True)
            try:
                u32.GetDpiForWindow.argtypes = [wt.HWND]
                u32.GetDpiForWindow.restype = wt.UINT
                dpi = int(u32.GetDpiForWindow(hwnd) or 96)
            except Exception:
                dpi = 96
            hbig, hsmall = _load_native_win32_icons(path, dpi)
            u32.SetClassLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
            u32.SetClassLongPtrW.restype = ctypes.c_ssize_t
            u32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
            u32.SendMessageW.restype = ctypes.c_ssize_t
            WM_SETICON = 0x0080
            if hbig:
                u32.SetClassLongPtrW(hwnd, -14, hbig)      # GCLP_HICON
                u32.SendMessageW(hwnd, WM_SETICON, 1, hbig)
            if hsmall:
                u32.SetClassLongPtrW(hwnd, -34, hsmall)    # GCLP_HICONSM
                u32.SendMessageW(hwnd, WM_SETICON, 0, hsmall)
        except Exception:
            pass

    def _set_app_user_model_id():
        """Bind standalone GUI launches to WhisperTrad's taskbar identity."""
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "WhisperTrad.App")
        except Exception:
            pass

    def _theme_dark_flag(theme):
        """True/False for an explicit ui.theme, None when it follows the OS."""
        if theme == "light":
            return False
        if theme == "dark":
            return True
        return None

    def _fluent_theme(theme):
        """Map the stored ui.theme value to a qfluentwidgets Theme.

        ``system`` is Theme.AUTO: qfluentwidgets resolves it with darkdetect
        whenever setTheme() is called, so picking 跟隨系統 re-follows the OS.
        """
        dark = _theme_dark_flag(theme)
        if dark is None:
            return Theme.AUTO
        return Theme.DARK if dark else Theme.LIGHT

    class _AccentPicker(ColorPickerButton):
        """Theme-aware colour swatch whose programmatic setColor also announces
        a change.

        The stock widget only emits ``colorChanged`` from its dialog, so a
        scripted value change would otherwise bypass the footer's dirty
        tracking. The dialog path still works (a second emit for the same
        colour is harmless). ``paintEvent`` is replaced so the swatch outline
        comes from the shell palette instead of ColorPickerButton's fixed
        light/dark greys.
        """

        def __init__(self, color, title, parent=None):
            super().__init__(color, title, parent)
            self._tokens = None
            self.setFocusPolicy(QtCore.Qt.StrongFocus)
            self.setAccessibleName(title)
            self.setToolTip("撳一下揀強調色")

        def setColor(self, color):
            previous = getattr(self, "color", None)
            super().setColor(color)
            if previous is not None and QtGui.QColor(previous) != self.color:
                self.colorChanged.emit(self.color)

        def apply_tokens(self, tokens):
            self._tokens = tokens
            self.update()

        def paintEvent(self, event):
            tokens = self._tokens or _palette(isDarkTheme(), self.color.name())
            painter = QtGui.QPainter(self)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
            rect = QtCore.QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
            pen = QtGui.QPen(QtGui.QColor(
                tokens["accent"] if self.hasFocus() else tokens["border"]))
            pen.setWidthF(2.0 if self.hasFocus() else 1.5)
            painter.setPen(pen)
            painter.setBrush(QtGui.QColor(self.color))
            painter.drawRoundedRect(rect, 9, 9)
            painter.end()

    # ---- Variant-B tile vocabulary (ticket 02) ----------------------------
    # Every colour comes from _palette(); the QSS lives in _apply_shell_style
    # so a theme/accent change re-polishes every tile in one pass. Tickets
    # 03-05 build their tabs out of the same _Tile/_SettingTile/_TileGrid
    # vocabulary and put the result in tab_pages[key].column.

    class _TileLabel(QtWidgets.QLabel):
        """Plain label whose colour/size come from the tile stylesheet tokens."""

        def __init__(self, text="", role="TileHelper", parent=None):
            super().__init__(text, parent)
            self.setObjectName(role)
            # Labels inside a clickable tile must not swallow its mouse.
            self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)

    class _ElidedLabel(_TileLabel):
        """One-line label that ellipsizes instead of widening its row.

        The full text stays available through ``full_text()``; only the
        painted text is shortened when the row is narrower than the sentence.
        """

        def __init__(self, text="", role="ModelDescription", parent=None):
            super().__init__("", role, parent)
            self._full_text = text
            self.setWordWrap(False)
            self.setSizePolicy(QtWidgets.QSizePolicy.Ignored,
                               QtWidgets.QSizePolicy.Preferred)
            self.setMinimumWidth(0)
            self._apply_elide()

        def full_text(self):
            return self._full_text

        def _apply_elide(self):
            width = self.width() if self.width() > 0 else 400
            shown = self.fontMetrics().elidedText(
                self._full_text, QtCore.Qt.TextElideMode.ElideRight, width)
            if super().text() != shown:
                super().setText(shown)

        def resizeEvent(self, event):
            super().resizeEvent(event)
            self._apply_elide()

        def changeEvent(self, event):
            super().changeEvent(event)
            if event.type() in (QtCore.QEvent.Type.FontChange,
                                QtCore.QEvent.Type.StyleChange):
                self._apply_elide()

    def _repolish(widget):
        """Re-evaluate the stylesheet after a dynamic property changed."""
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()

    def _paint_focus_ring(widget, color, radius=6.0):
        """Draw a 2px focus ring inside ``widget`` in a palette colour.

        qfluentwidgets' button QSS has no ``:focus`` rule, so a tabbed-to
        footer/mic button would otherwise show no focus at all.
        """
        painter = QtGui.QPainter(widget)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        pen = QtGui.QPen(QtGui.QColor(color))
        pen.setWidthF(2.0)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(
            QtCore.QRectF(widget.rect()).adjusted(1.5, 1.5, -1.5, -1.5),
            radius, radius)
        painter.end()

    class _FocusRingButton:
        """Mixin giving a qfluentwidgets PushButton a visible keyboard focus ring.

        ``on_accent`` reads on an accent-filled button (save, 試咪);
        ``accent_text`` is the readable accent on a neutral surface (還原變更).
        """

        _focus_on_accent = False

        def focusInEvent(self, event):
            super().focusInEvent(event)
            self.update()

        def focusOutEvent(self, event):
            super().focusOutEvent(event)
            self.update()

        def paintEvent(self, event):
            super().paintEvent(event)
            if self.hasFocus() and self.isEnabled():
                tokens = (getattr(self.window(), "_tokens", None)
                          or _palette(isDarkTheme()))
                color = (tokens["on_accent"] if self._focus_on_accent
                         else tokens["accent_text"])
                _paint_focus_ring(self, color, 5.0)

    class _FocusPushButton(_FocusRingButton, PushButton):
        """Neutral footer button with a focus ring (secondary action)."""

    class _FocusPrimaryPushButton(_FocusRingButton, PrimaryPushButton):
        """Accent footer button with a focus ring (primary action)."""

        _focus_on_accent = True

    class _FocusSwitch(SwitchButton):
        """SwitchButton that joins the keyboard tab order.

        The stock widget's inner Indicator is the only focusable part and
        carries no name; here the wrapper takes focus, answers Space/Enter,
        and paints a palette-coloured focus ring.
        """

        def __init__(self, parent=None):
            super().__init__(parent=parent)
            self.setFocusPolicy(QtCore.Qt.StrongFocus)
            self.indicator.setFocusPolicy(QtCore.Qt.NoFocus)
            # Leave room outside the indicator for the focus ring; the stock
            # 22px wrapper leaves only 2px before the next tile-row widget.
            self.setFixedHeight(28)
            self.hBox.setContentsMargins(5, 3, 5, 3)
            self.hBox.setSpacing(8)

        def keyPressEvent(self, event):
            if self.isEnabled() and event.key() in (
                    QtCore.Qt.Key.Key_Space, QtCore.Qt.Key.Key_Return,
                    QtCore.Qt.Key.Key_Enter):
                self.toggleChecked()
                event.accept()
                return
            super().keyPressEvent(event)

        def focusInEvent(self, event):
            super().focusInEvent(event)
            self.update()

        def focusOutEvent(self, event):
            super().focusOutEvent(event)
            self.update()

        def paintEvent(self, event):
            super().paintEvent(event)
            if self.hasFocus() and self.isEnabled():
                tokens = (getattr(self.window(), "_tokens", None)
                          or _palette(isDarkTheme()))
                # Ring the indicator only: a ring around the whole wrapper
                # would strike through the 開/關 label beside it.
                geo = self.indicator.geometry()
                rect = QtCore.QRectF(
                    QtCore.QPointF(self.mapFromGlobal(
                        self.indicator.mapToGlobal(QtCore.QPoint(0, 0)))),
                    QtCore.QSizeF(geo.size())).adjusted(-2.5, -2.5, 2.5, 2.5)
                painter = QtGui.QPainter(self)
                painter.setRenderHint(
                    QtGui.QPainter.RenderHint.Antialiasing, True)
                pen = QtGui.QPen(QtGui.QColor(tokens["accent_text"]))
                pen.setWidthF(1.5)
                painter.setPen(pen)
                painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                radius = rect.height() / 2.0
                painter.drawRoundedRect(rect, radius, radius)
                painter.end()

    class _TileAction(QtWidgets.QPushButton):
        """Accent inline action inside a tile (``更改 →`` / ``試咪 →``)."""

        def __init__(self, text, parent=None):
            super().__init__(text, parent)
            self.setObjectName("TileAction")
            self.setCursor(QtCore.Qt.PointingHandCursor)
            self.setFlat(True)
            self.setAccessibleName(text)
            self.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                               QtWidgets.QSizePolicy.Fixed)

    class _LevelBars(QtWidgets.QWidget):
        """Small accent-coloured level bars for the 麥克風 tile.

        Static decorative shape while idle; ``set_level`` eases them with the
        real _MicTest meter (``recording_page.meter.valueChanged``) during a
        mic test. Painted with the palette accent, never a raw hex.
        """

        BAR_WIDTH = 5
        BAR_GAP = 3
        SHAPE = (4, 7, 12, 6, 15, 9, 5, 13, 8, 3)
        MAX_SHAPE = 15

        def __init__(self, parent=None):
            super().__init__(parent)
            self._level = 0
            self._tokens = None
            self.setFixedWidth(len(self.SHAPE) * self.BAR_WIDTH
                               + (len(self.SHAPE) - 1) * self.BAR_GAP)
            self.setFixedHeight(24)
            self.setAccessibleName("麥克風音量")

        def level(self):
            return self._level

        def set_level(self, value):
            try:
                value = int(round(float(value)))
            except (TypeError, ValueError):
                value = 0
            self._level = max(0, min(100, value))
            self.update()

        def set_tokens(self, tokens):
            self._tokens = tokens
            self.update()

        def paintEvent(self, event):
            tokens = self._tokens or _palette(isDarkTheme())
            painter = QtGui.QPainter(self)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QColor(tokens["accent"]))
            width = self.width()
            height = self.height()
            for i, base in enumerate(self.SHAPE):
                frac = float(base) / self.MAX_SHAPE
                if self._level > 0:
                    frac = max(0.12, min(1.0, (self._level / 100.0)
                                         * (0.55 + 0.9 * frac)))
                bar_h = max(2.0, height * frac)
                x = i * (self.BAR_WIDTH + self.BAR_GAP)
                painter.drawRoundedRect(
                    QtCore.QRectF(x, height - bar_h, self.BAR_WIDTH, bar_h),
                    1.5, 1.5)
            painter.end()
            # keep the base class contract
            return super().paintEvent(event)

    class _Tile(QtWidgets.QFrame):
        """Variant-B tile surface: surface fill, 1px border, 16px radius.

        Padding is 22px × 18px. Put content in ``self.body`` (QVBoxLayout)
        or subclass :class:`_SettingTile` for the caption/value/helper shape.
        """

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName("Tile")
            self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            self.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                               QtWidgets.QSizePolicy.Preferred)
            self.body = QtWidgets.QVBoxLayout(self)
            self.body.setContentsMargins(22, 18, 22, 18)
            self.body.setSpacing(6)

        def apply_tokens(self, tokens):
            for bars in self.findChildren(_LevelBars):
                bars.set_tokens(tokens)
            for picker in self.findChildren(_AccentPicker):
                picker.apply_tokens(tokens)

    class _SettingTile(_Tile):
        """caption → hero value → helper → accent inline action.

        ``value_widget`` replaces the text hero (e.g. the keycap capture
        field); ``trailing`` puts a control (a SwitchButton) at the right of
        the hero row; ``on_click`` makes the whole tile clickable.
        """

        def __init__(self, caption, value="", helper="", parent=None,
                     value_size="hero", value_widget=None, trailing=None,
                     on_click=None):
            super().__init__(parent)
            self.setAccessibleName(caption)
            self.caption_label = _TileLabel(caption, "TileCaption")
            self.body.addWidget(self.caption_label)
            self.value_row = QtWidgets.QHBoxLayout()
            self.value_row.setContentsMargins(0, 0, 0, 0)
            self.value_row.setSpacing(10)
            self.value_label = None
            self.value_widget = value_widget
            if value_widget is not None:
                self.value_row.addWidget(
                    value_widget, 0,
                    QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
            else:
                role = "TileValue" if value_size == "hero" else "TileValueCompact"
                self.value_label = _TileLabel(value, role)
                self.value_label.setWordWrap(True)
                self.value_row.addWidget(self.value_label, 1)
            self.value_row.addStretch(1)
            self.trailing = trailing
            if trailing is not None:
                self.value_row.addWidget(trailing, 0, QtCore.Qt.AlignVCenter)
            self.body.addLayout(self.value_row)
            self.helper_label = _TileLabel(helper, "TileHelper")
            self.helper_label.setWordWrap(True)
            self.body.addWidget(self.helper_label)
            self.body.addStretch(1)
            self.action_button = None
            self._on_click = on_click
            if on_click is not None:
                self.setCursor(QtCore.Qt.PointingHandCursor)
                self.setProperty("clickable", True)

        # -- text accessors (used by tests and by other tickets) --

        def caption_text(self):
            return self.caption_label.text()

        def value_text(self):
            if self.value_label is not None:
                return self.value_label.text()
            if self.value_widget is not None:
                if hasattr(self.value_widget, "display_text"):
                    return self.value_widget.display_text()
                if isinstance(self.value_widget, QtWidgets.QAbstractButton):
                    return self.value_widget.text()
            return ""

        def helper_text(self):
            return self.helper_label.text()

        def set_value(self, text):
            if self.value_label is not None:
                self.value_label.setText(text)

        def set_helper(self, text, tone="caption"):
            self.helper_label.setText(text)
            role = "TileHelperSuccess" if tone == "success" else "TileHelper"
            if self.helper_label.objectName() != role:
                self.helper_label.setObjectName(role)
                self.helper_label.style().unpolish(self.helper_label)
                self.helper_label.style().polish(self.helper_label)

        # -- accent inline action --

        def make_action(self, text, callback):
            button = _TileAction(text, self)
            button.clicked.connect(lambda _checked=False: callback())
            return button

        def add_action(self, text, callback):
            self.action_button = self.make_action(text, callback)
            self.value_row.addWidget(self.action_button, 0, QtCore.Qt.AlignVCenter)
            return self.action_button

        def mouseReleaseEvent(self, event):
            if (self._on_click is not None
                    and event.button() == QtCore.Qt.LeftButton
                    and self.rect().contains(event.position().toPoint())):
                self._on_click()
                event.accept()
                return
            return super().mouseReleaseEvent(event)

        def apply_tokens(self, tokens):
            super().apply_tokens(tokens)
            if isinstance(self.trailing, SwitchButton):
                self.trailing.setTextColor(tokens["caption"], tokens["caption"])
                self.trailing.setCheckedIndicatorColor(
                    tokens["accent"], tokens["accent"])

    class _TileGrid(QtWidgets.QWidget):
        """2-column equal-width tile grid, 14px gaps (Variant-B rule)."""

        GAP = 14

        def __init__(self, parent=None, columns=2):
            super().__init__(parent)
            self.columns = columns
            self.grid = QtWidgets.QGridLayout(self)
            self.grid.setContentsMargins(0, 0, 0, 0)
            self.grid.setHorizontalSpacing(self.GAP)
            self.grid.setVerticalSpacing(self.GAP)
            for col in range(columns):
                self.grid.setColumnStretch(col, 1)
            self.tiles = []
            self._next = 0

        def add_tile(self, tile, row=None, col=None, col_span=1):
            if row is None or col is None:
                row, col = divmod(self._next, self.columns)
                self._next += 1
            self.grid.addWidget(tile, row, col, 1, col_span)
            self.tiles.append(tile)
            return tile

    class _CaptionTile(_Tile):
        """A _Tile with the standard caption line and a free-form body below."""

        def __init__(self, caption, parent=None):
            super().__init__(parent)
            self.setAccessibleName(caption)
            self.caption_label = _TileLabel(caption, "TileCaption")
            self.body.addWidget(self.caption_label)

        def caption_text(self):
            return self.caption_label.text()

    class _PageHeader(QtWidgets.QWidget):
        """Page title (34px bold) + one-line description (13px caption)."""

        def __init__(self, title, description="", parent=None):
            super().__init__(parent)
            self.setObjectName("PageHeader")
            row = QtWidgets.QHBoxLayout(self)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(14)
            self.title_label = QtWidgets.QLabel(title, self)
            self.title_label.setObjectName("PageTitle")
            self.description_label = QtWidgets.QLabel(description, self)
            self.description_label.setObjectName("PageDescription")
            self.description_label.setWordWrap(True)
            row.addWidget(self.title_label, 0, QtCore.Qt.AlignBottom)
            row.addWidget(self.description_label, 1, QtCore.Qt.AlignBottom)

    class _TileChoice(QtCore.QObject):
        """State handle behind a tile's inline choice.

        Exposes the ComboBox subset that save()/tests use (currentIndex,
        currentText, currentData, setCurrentText, findText, findData,
        currentIndexChanged) while the visible control is a hero value + an
        accent ``更改 →`` menu button (see :class:`_ChoiceTile`).

        ``text_is_data=True`` keeps the legacy 語言 contract where
        ``currentText()`` is the internal code (auto/yue/zh-CN/...);
        ``text_is_data=False`` keeps the 輸出方式 contract where
        ``currentText()`` is the friendly display text and ``currentData()``
        is the saved value (paste/type). ``value()`` is the explicit saved
        value (always itemData); ``currentText()`` stays the legacy seam.
        """

        currentIndexChanged = QtCore.Signal(int)

        def __init__(self, options, index=0, text_is_data=False, parent=None):
            super().__init__(parent)
            self._options = [(str(display), data) for display, data in options]
            self._text_is_data = text_is_data
            self._index = index if 0 <= index < len(self._options) else 0

        def count(self):
            return len(self._options)

        def itemText(self, index):
            if 0 <= index < len(self._options):
                return self._options[index][0]
            return ""

        def itemData(self, index):
            if 0 <= index < len(self._options):
                return self._options[index][1]
            return None

        def currentIndex(self):
            return self._index

        def currentData(self):
            return self.itemData(self._index)

        def value(self):
            """The saved value behind the visible text (always itemData)."""
            return self.currentData()

        def currentText(self):
            if self._text_is_data:
                return self.currentData()
            return self.itemText(self._index)

        def displayText(self):
            return self.itemText(self._index)

        def findText(self, text):
            for i, (display, data) in enumerate(self._options):
                if text == display or text == data:
                    return i
            return -1

        def findData(self, data):
            for i, (_display, value) in enumerate(self._options):
                if value == data:
                    return i
            return -1

        def setCurrentIndex(self, index):
            if not 0 <= index < len(self._options) or index == self._index:
                return
            self._index = index
            self.currentIndexChanged.emit(index)

        def setCurrentText(self, text):
            idx = self.findText(text)
            if idx >= 0:
                self.setCurrentIndex(idx)

        def setCurrentData(self, data):
            idx = self.findData(data)
            if idx >= 0:
                self.setCurrentIndex(idx)

        def addItem(self, text, userData=None):
            """Append an option (ComboBox-compatible seam for probes/tests)."""
            self._options.append(
                (str(text), text if userData is None else userData))
            return len(self._options) - 1

    class _ChoiceTile(_SettingTile):
        """A _SettingTile whose hero value is chosen from a small menu."""

        def __init__(self, caption, helper, options, current,
                     text_is_data=False, parent=None):
            super().__init__(caption, "", helper, parent=parent)
            self.choice = _TileChoice(options, text_is_data=text_is_data,
                                      parent=self)
            idx = self.choice.findData(current)
            if idx < 0:
                idx = self.choice.findText(current)
            self.choice.setCurrentIndex(idx if idx >= 0 else 0)
            self._menu = QtWidgets.QMenu(self)
            self._menu.setObjectName("TileMenu")
            self._menu.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
            self._menu.setWindowFlags(
                QtCore.Qt.Popup | QtCore.Qt.FramelessWindowHint
                | QtCore.Qt.NoDropShadowWindowHint)
            for i, (display, _data) in enumerate(options):
                action = self._menu.addAction(display)
                action.triggered.connect(
                    lambda _checked=False, index=i: self.choice.setCurrentIndex(index))
            self.action_button = self.add_action("更改 →", self._open_menu)
            self.choice.currentIndexChanged.connect(self._refresh)
            self._refresh()

        def _refresh(self, *_args):
            self.set_value(self.choice.displayText())
            for i, action in enumerate(self._menu.actions()):
                mark = "✓ " if i == self.choice.currentIndex() else "    "
                action.setText(mark + self.choice.itemText(i))

        def _open_menu(self):
            self._refresh()
            self._menu.popup(self.action_button.mapToGlobal(
                QtCore.QPoint(0, self.action_button.height() + 4)))

    class HotkeyCapture(QtWidgets.QFrame):
        """A capture-style field: click, then press the new key combo.

        Renders the current chord as Variant-B keycaps (``Ctrl`` + ``Win``).
        Click (or focus + Space/Enter) starts capture; the next chord calls
        ``_finish`` and emits ``comboChanged``. ``combo()`` / ``set_combo()``
        stay the same seam the old PrimaryPushButton-based field had.
        """

        comboChanged = QtCore.Signal(dict)
        clicked = QtCore.Signal()

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName("HotkeyCapture")
            self.setFocusPolicy(QtCore.Qt.StrongFocus)
            self.setCursor(QtCore.Qt.PointingHandCursor)
            self.setAccessibleName("聽寫熱鍵")
            self.setToolTip("撳一下，再撳新嘅組合鍵")
            self._capturing = False
            self._combo = dict(DEFAULTS["hotkey"])
            self._mod_keys = []
            self._down = set()
            self._keycaps = []
            self._lay = QtWidgets.QHBoxLayout(self)
            self._lay.setContentsMargins(0, 0, 0, 0)
            self._lay.setSpacing(8)
            self._lay.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
            self._render()

        def set_combo(self, combo):
            self._combo = dict(combo)
            self._render()
            self.comboChanged.emit(self.combo())

        def combo(self):
            return dict(self._combo)

        def parts(self):
            """The chord as display strings, e.g. ['Ctrl', 'Win']."""
            vk = self._combo.get("vk")
            if not vk:
                return []
            parts = [label for flag, label in hotkey_chord.FLAG_LABELS.items()
                     if self._combo.get(flag)]
            base_flag = hotkey_chord.VK_MODIFIER_FLAG.get(vk)
            if base_flag and self._combo.get(base_flag):
                pass  # the base key is that same modifier, already listed above
            else:
                name = QtGui.QKeySequence(
                    hotkey_chord.vk_to_qt_key(vk)).toString()
                parts.append(name if name else "?")
            return parts or ["?"]

        def display_text(self):
            if self._capturing:
                return "㩒新組合…"
            return " + ".join(self.parts()) or "未設定"

        def keycap_texts(self):
            return [cap.text() for cap in self._keycaps]

        def _clear_keycaps(self):
            while self._lay.count():
                item = self._lay.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.hide()
                    widget.setParent(None)
                    widget.deleteLater()
            self._keycaps = []

        def _render(self):
            self._clear_keycaps()
            self.setProperty("capturing",
                             "true" if self._capturing else "false")
            self.style().unpolish(self)
            self.style().polish(self)
            if self._capturing:
                self._lay.addWidget(_TileLabel("㩒新組合…", "KeyCapPrompt", self))
                return
            for i, part in enumerate(self.parts()):
                if i:
                    self._lay.addWidget(_TileLabel("+", "KeyCapPlus", self))
                cap = _TileLabel(part, "KeyCap", self)
                cap.setAlignment(QtCore.Qt.AlignCenter)
                self._lay.addWidget(cap)
                self._keycaps.append(cap)

        def start_capture(self):
            if not self._capturing:
                self._start()
            self.setFocus(QtCore.Qt.OtherFocusReason)

        def _start(self):
            self._capturing = True
            self._mod_keys = []     # distinct modifier keys pressed (in order)
            self._down = set()      # which modifier keys are currently held
            self._render()

        def _modifier_vk(self, key):
            return hotkey_chord.qt_modifier_vk(key)

        def _finish(self, combo):
            self._combo = combo
            self._capturing = False
            self._mod_keys = []
            self._down = set()
            self.setFocus()
            self._render()
            self.comboChanged.emit(self.combo())

        def mousePressEvent(self, event):
            if event.button() == QtCore.Qt.LeftButton:
                self.clicked.emit()
                self.start_capture()
                event.accept()
                return
            return super().mousePressEvent(event)

        def keyPressEvent(self, event):
            if not self._capturing:
                if event.key() in (QtCore.Qt.Key.Key_Space,
                                   QtCore.Qt.Key.Key_Return,
                                   QtCore.Qt.Key.Key_Enter):
                    self.start_capture()
                    event.accept()
                    return
                return super().keyPressEvent(event)
            key = int(event.key())
            if self._modifier_vk(key):
                if key not in self._mod_keys:
                    self._mod_keys.append(key)
                self._down.add(key)
                return  # mod only; wait for a real key or for the chord to end
            combo = {
                "ctrl": bool(event.modifiers() & QtCore.Qt.ControlModifier),
                "alt": bool(event.modifiers() & QtCore.Qt.AltModifier),
                "shift": bool(event.modifiers() & QtCore.Qt.ShiftModifier),
                "win": bool(event.modifiers() & QtCore.Qt.MetaModifier),
                "vk": hotkey_chord.qt_key_to_vk(key),
            }
            self._finish(combo)

        def keyReleaseEvent(self, event):
            if not self._capturing:
                return super().keyReleaseEvent(event)
            key = int(event.key())
            if key not in self._down:
                return
            self._down.discard(key)
            if self._down:
                return
            # everything released and no real base key was pressed: the chord
            # IS the modifiers, so the last-pressed one is the base key and
            # every distinct modifier is a held flag.
            if len(self._mod_keys) < 2:
                return  # a lone bare modifier isn't a useful hotkey
            base_key = self._mod_keys[-1]
            flags = {"ctrl": False, "alt": False, "shift": False, "win": False}
            for k in self._mod_keys:
                flags[self._modifier_vk(k)[1]] = True
            vk = self._modifier_vk(base_key)[0]
            flags[self._modifier_vk(base_key)[1]] = True
            self._finish({"vk": vk, **flags})

    class _GeneralPage(QtCore.QObject):
        """The historical 一般 page handle (ticket 05).

        The visible control is now the 開機自啟動 tile on the 外觀 tab; this
        controller keeps ``win.general_page.autostart`` (isChecked /
        setChecked / checkedChanged) as the save()/test seam.
        """

        def __init__(self, win, appearance_page):
            super().__init__(win)
            self.win = win
            self.autostart = appearance_page.autostart

    class _RecordingPage(QtWidgets.QWidget):
        """錄音 tab: the Variant-B tile language for 錄音裝置 and 試咪.

        Keeps the historic handles save()/tests use as the seam:
        ``device`` (a _TileChoice: ``currentText()`` is the raw
        ``recording.device`` value, ``displayText()`` the friendly label),
        ``meter`` (the QProgressBar _MicTest drives through
        ``signals.meter.connect(meter.setValue)``), ``test_mic_button``,
        ``test_status`` and ``_test_state(state)``.
        """

        def __init__(self, win, parent=None):
            super().__init__(parent)
            self.win = win
            self.setObjectName("RecordingPage")
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(18)
            self.header = _PageHeader(
                "錄音", "揀用邊個麥克風收音，再試下錄音同播返出嚟。", self)
            lay.addWidget(self.header)
            self.tile_grid = _TileGrid(self)
            lay.addWidget(self.tile_grid)

            # 1 — 錄音裝置: friendly display text (預設麥克風) but the raw
            # recording.device string stays the value in currentText()/data.
            options = [("預設麥克風" if name == "default" else name, name)
                       for name in win._device_names()]
            self.device_tile = _ChoiceTile(
                "錄音裝置", "揀用邊個麥克風收音。",
                options, win.cfg["recording"]["device"],
                text_is_data=True, parent=self.tile_grid)
            self.device = self.device_tile.choice
            self.device_tile.setAccessibleName("錄音裝置")
            self.device_tile.action_button.setAccessibleName("更改錄音裝置")

            # 2 — 試咪: button + live accent meter + token-coloured status line.
            self.test_mic_button = _FocusPrimaryPushButton("試咪")
            self.test_mic_button.setObjectName("MicTestButton")
            self.test_mic_button.setAccessibleName("試咪")
            self.test_mic_button.clicked.connect(win.test_mic)
            self.meter = QtWidgets.QProgressBar()
            self.meter.setObjectName("MicMeter")
            self.meter.setRange(0, 100)
            self.meter.setValue(0)
            self.meter.setTextVisible(False)
            self.meter.setFixedHeight(10)
            self.meter.setAccessibleName("試咪音量")
            self.test_status = _TileLabel("", "MicTestStatus")
            self.test_status.setWordWrap(True)
            self.test_status.setAccessibleName("試咪狀態")
            self.mic_tile = _SettingTile(
                "試咪", helper="錄 3 秒，即時睇音量，再播返出嚟。",
                value_widget=self.test_mic_button, parent=self.tile_grid)
            body = self.mic_tile.body
            before_helper = body.indexOf(self.mic_tile.helper_label)
            body.insertWidget(before_helper, self.meter)
            body.insertWidget(before_helper + 1, self.test_status)

            self.tiles = [self.device_tile, self.mic_tile]
            self.tile_grid.add_tile(self.device_tile, 0, 0)
            self.tile_grid.add_tile(self.mic_tile, 0, 1)
            self._test_state("idle")

        def _test_state(self, state):
            """Drive the mic-test indicator: idle | recording | playing | done."""
            if state == "idle":
                self.test_mic_button.setText("試咪")
                self.test_mic_button.setEnabled(True)
                self.test_status.setText(
                    "閒置 ── 㩒一下「試咪」，錄 3 秒再播返出嚟")
            elif state == "recording":
                self.test_mic_button.setText("錄緊…")
                self.test_mic_button.setEnabled(False)
                self.test_status.setText(
                    "● 錄緊「%s」── 講啲嘢，睇下個音量表"
                    % (self.device.displayText() or "預設麥克風"))
                self.meter.setValue(0)
            elif state == "playing":
                self.test_mic_button.setText("播緊…")
                self.test_mic_button.setEnabled(False)
                self.test_status.setText("▶ 播緊 ── 聽下有冇聲")
            elif state == "done":
                self.test_mic_button.setText("試咪")
                self.test_mic_button.setEnabled(True)
                self.test_status.setText("✔ 完成 ── 想再試就㩒多次")
            else:
                return
            # The colour comes from the palette-driven QSS rule for this tone
            # (QLabel#MicTestStatus[tone=...]) — no per-widget hex style sheet.
            self.test_status.setProperty("tone", state)
            self.test_status.style().unpolish(self.test_status)
            self.test_status.style().polish(self.test_status)
            self.test_status.update()

    class _HotkeyPage(QtCore.QObject):
        """The historical 聽寫熱鍵 page handle.

        The visible control is the dictation dashboard's HotkeyCapture tile;
        this controller keeps ``win.hotkey_page.hotkey`` (combo() /
        set_combo() / comboChanged) as the save()/test seam.
        """

        def __init__(self, win, dashboard):
            super().__init__(win)
            self.win = win
            self.hotkey = dashboard.hotkey

    class _LanguagePage(QtCore.QObject):
        """The historical 語言 page handle for the dictation tiles.

        ``language`` / ``output`` are _TileChoice handles with the same
        ComboBox-style seam save()/tests use (currentIndex / currentData /
        setCurrentIndex / setCurrentText / currentIndexChanged); ``trad`` is
        the SwitchButton.
        """

        def __init__(self, win, dashboard):
            super().__init__(win)
            self.win = win
            self.language = dashboard.language_tile.choice
            self.trad = dashboard.trad_switch
            self.output = dashboard.output_tile.choice

    # Friendly display text for the 運算裝置 combo; the saved values stay
    # cuda / cpu (the combo's userData, which is also its currentText()).
    _COMPUTE_LABELS = {
        "cuda": "顯示卡（CUDA）",
        "cpu": "處理器（CPU）",
    }

    class _ComputeComboBox(ComboBox):
        """運算裝置 combo: friendly item text, raw ``cuda``/``cpu`` as value.

        ``currentText()`` keeps returning the raw userData (``cuda`` or
        ``cpu``) as the legacy ComboBox contract; ``value()`` names the same
        saved value explicitly. The visible item text is the friendly label
        from ``_COMPUTE_LABELS``. ``setCurrentText`` accepts either the
        friendly text or the raw value (existing tests call
        ``setCurrentText("cpu")``).
        """

        def currentText(self):
            data = self.currentData()
            return data if data is not None else super().currentText()

        def value(self):
            """The saved compute device (``cuda``/``cpu``), not the label."""
            data = self.currentData()
            return data if data is not None else super().currentText()

        def setCurrentText(self, text):
            idx = self.findText(text)
            if idx < 0:
                idx = self.findData(text)
            if idx >= 0 and idx != self.currentIndex():
                self.setCurrentIndex(idx)

    class _GpuTile(_Tile):
        """「GPU 與建議」tile: GPU 分析 + VRAM 需求 + 模型建議.

        Reads a gpu_info.probe() snapshot and shows the GPU name / total /
        free VRAM / CUDA state, the recommended model (model_fit.recommend)
        with its 最低/建議 VRAM and fit level, and the 用呢個 / 安裝並使用
        action. 重新檢查 re-probes. Nothing here blocks a choice or switches
        the model by itself.
        """

        def __init__(self, win, parent=None):
            super().__init__(parent)
            self.win = win
            self.setAccessibleName("GPU 與建議")
            self._snapshot = None
            self._recommendation = None
            self._probing = False
            self._probe = None

            head = QtWidgets.QHBoxLayout()
            head.setContentsMargins(0, 0, 0, 0)
            head.setSpacing(8)
            self.caption_label = _TileLabel("GPU 與建議", "TileCaption")
            self.refresh_btn = _TileAction("重新檢查 →", self)
            self.refresh_btn.setAccessibleName("重新檢查 GPU")
            self.refresh_btn.clicked.connect(self.start_probe)
            head.addWidget(self.caption_label)
            head.addStretch(1)
            head.addWidget(self.refresh_btn)
            self.body.addLayout(head)

            self.gpu_label = _TileLabel("檢查緊 GPU…", "TileValueCompact")
            self.gpu_label.setWordWrap(True)
            self.body.addWidget(self.gpu_label)

            self.vram_label = _TileLabel("", "TileHelper")
            self.vram_label.setWordWrap(True)
            self.body.addWidget(self.vram_label)

            self.cuda_label = _TileLabel("", "TileHelper")
            self.cuda_label.setWordWrap(True)
            self.body.addWidget(self.cuda_label)

            self.rec_label = _TileLabel("", "TileValueCompact")
            self.rec_label.setWordWrap(True)
            self.body.addWidget(self.rec_label)

            self.detail_label = _TileLabel("", "TileHelper")
            self.detail_label.setWordWrap(True)
            self.body.addWidget(self.detail_label)

            self.reminder_label = _TileLabel("", "TileHelper")
            self.reminder_label.setWordWrap(True)
            self.body.addWidget(self.reminder_label)

            actions = QtWidgets.QHBoxLayout()
            actions.setContentsMargins(0, 0, 0, 0)
            actions.setSpacing(10)
            self.apply_btn = _TileAction("用呢個 →", self)
            self.apply_btn.setAccessibleName("用呢個模型")
            self.apply_btn.clicked.connect(self._on_apply)
            actions.addWidget(self.apply_btn)
            actions.addStretch(1)
            self.body.addLayout(actions)
            self.apply_btn.setVisible(False)

        # ---- probe lifecycle ----

        def start_probe(self):
            """Probe the GPU off the UI thread (one probe in flight at a time)."""
            if self._probing:
                return
            self._probing = True
            self.refresh_btn.setEnabled(False)
            self.gpu_label.setText("檢查緊 GPU…")
            self.vram_label.setText("")
            probe = _GpuProbe()
            probe.signals.done.connect(self.apply_snapshot)
            self._probe = probe  # keep the QObject alive while the thread runs
            probe.start()

        def apply_snapshot(self, snap):
            self._probing = False
            self.refresh_btn.setEnabled(True)
            self._snapshot = snap or {}
            self.refresh()
            page = getattr(self.win, "models_page", None)
            if page is not None and hasattr(page, "set_gpu_snapshot"):
                page.set_gpu_snapshot(self._snapshot)

        # ---- rendering ----

        def _language(self):
            page = getattr(self.win, "language_page", None)
            if page is not None:
                return page.language.value()
            return self.win.cfg.get("language", "auto")

        def _device(self):
            page = getattr(self.win, "model_page", None)
            if page is not None:
                return page.compute.value()
            return self.win.cfg.get("model", {}).get("device", "cuda")

        def _recommended_preset(self):
            rec = self._recommendation
            if not rec:
                return None
            return mr.preset_for_catalog(rec["model_id"], self.win.cfg)

        def refresh(self, *_args):
            snap = self._snapshot
            if not snap:
                self.gpu_label.setText("檢查緊 GPU…")
                self.vram_label.setText("")
                self.cuda_label.setText("")
                self.rec_label.setText("")
                self.detail_label.setText("")
                self.reminder_label.setText("")
                self._recommendation = None
                self.apply_btn.setVisible(False)
                return

            ok = bool(snap.get("ok"))
            total = snap.get("total_mib")
            free = snap.get("free_mib")
            if ok:
                self.gpu_label.setText(snap.get("name") or "GPU")
                self.vram_label.setText(
                    "%s 總 · %s 可用" % (_fmt_gb(total), _fmt_gb(free)))
            else:
                self.gpu_label.setText("分析唔到 GPU")
                self.vram_label.setText(snap.get("error") or "")

            cuda_usable = bool(snap.get("cuda_usable"))
            if cuda_usable:
                self.cuda_label.setText("CUDA 可用")
            else:
                self.cuda_label.setText(
                    "CUDA 用唔到：%s" % (snap.get("cuda_reason") or "原因不明"))

            requested, supported = _gpu_compute_args(self.win.cfg, snap)
            lang = self._language()
            rec = None
            if cuda_usable and ok and total is not None:
                rec = model_fit.recommend(lang, total, requested, supported)
            self._recommendation = rec

            if not cuda_usable:
                self.rec_label.setText("計唔到建議")
                self.detail_label.setText("CUDA 用唔到，冇得比對 VRAM 需求。")
            elif not ok or total is None:
                self.rec_label.setText("計唔到建議")
                self.detail_label.setText("讀唔到 GPU 嘅總 VRAM。")
            elif rec is None:
                self.rec_label.setText("冇建議模型夠位")
                self.detail_label.setText("")
            else:
                self.rec_label.setText(
                    "建議：%s" % mr.label_of(rec["model_id"]))
                lang_note = (" · 以廣東話推薦表計"
                             if (lang or "auto") == "auto" else "")
                self.detail_label.setText(
                    "最低 %s · 建議 %s（估算）· %s · 以 %s 計%s" % (
                        _fmt_gb(rec["min_mib"]), _fmt_gb(rec["rec_mib"]),
                        _FIT_LABELS.get(rec["level"], rec["level"]),
                        rec["compute_type"], lang_note))

            reminder = ""
            if self._device() == "cpu":
                reminder = "而家用 CPU 聽寫；以上係呢張 GPU 嘅數字。"
            if rec is not None and free is not None \
                    and free < rec["min_mib"]:
                reminder = (reminder + " 而家得 %s 可用，低過最低 %s；"
                            "可能要關咗其他 GPU 程式先。"
                            % (_fmt_gb(free), _fmt_gb(rec["min_mib"]))).strip()
            self.reminder_label.setText(reminder)
            self.refresh_apply_button()

        def refresh_apply_button(self, *_args):
            rec = self._recommendation
            if not rec:
                self.apply_btn.setVisible(False)
                return
            if self._recommended_preset() is not None:
                self.apply_btn.setText("用呢個 →")
                self.apply_btn.setAccessibleName("用呢個模型")
            else:
                self.apply_btn.setText("安裝並使用 →")
                self.apply_btn.setAccessibleName("安裝並使用呢個模型")
            self.apply_btn.setEnabled(True)
            self.apply_btn.setVisible(True)

        # ---- the one action ----

        def _on_apply(self):
            rec = self._recommendation
            if not rec:
                return
            page = getattr(self.win, "model_page", None)
            if page is None:
                return
            preset = self._recommended_preset()
            if preset is not None:
                page.select_preset(preset)
                return
            entry = mm.catalog().get(rec["model_id"])
            library = getattr(self.win, "models_page", None)
            if entry is not None and library is not None:
                library.install_and_select(entry)

    class _ModelPage(QtWidgets.QWidget):
        """模型 tab: 目前模型 summary + 模型選擇 (two real combos).

        ``model`` / ``compute`` keep the exact ComboBox data contract save()
        and the tests use; ``status_label`` is the summary tile's compute
        subtitle (``CUDA · float16 · 本機`` / ``CPU · int8 · 本機``).
        """

        def __init__(self, win, parent=None):
            super().__init__(parent)
            self.win = win
            self.setObjectName("ModelPage")
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(18)
            self.header = _PageHeader(
                "模型",
                "揀而家聽寫用邊個模型、用邊度運算，同埋管理已下載嘅模型。",
                self)
            lay.addWidget(self.header)
            self.tile_grid = _TileGrid(self)
            lay.addWidget(self.tile_grid)

            # ---- 目前模型: hero name + honest compute subtitle -------------
            self.summary_tile = _SettingTile(
                "目前模型", "", "模型改動下次聽寫起生效",
                parent=self.tile_grid)
            self.status_label = _TileLabel("", "ModelSummarySubtitle")
            self.status_label.setAccessibleName("目前模型運算方式")
            self.summary_tile.body.insertWidget(
                self.summary_tile.body.indexOf(self.summary_tile.helper_label),
                self.status_label)

            # ---- 模型選擇: preset combo + compute combo --------------------
            self.selection_tile = _CaptionTile("模型選擇", self.tile_grid)
            sel = self.selection_tile.body
            fields = QtWidgets.QHBoxLayout()
            fields.setContentsMargins(0, 0, 0, 0)
            fields.setSpacing(18)

            model_col = QtWidgets.QVBoxLayout()
            model_col.setContentsMargins(0, 0, 0, 0)
            model_col.setSpacing(4)
            model_col.addWidget(_TileLabel("聽寫模型", "TileCaption"))
            self.model = ComboBox(self.selection_tile)
            self.model.setObjectName("ModelPresetCombo")
            self.model.setAccessibleName("聽寫模型")
            self.model.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                     QtWidgets.QSizePolicy.Fixed)
            self.model.setMinimumHeight(36)
            current_preset = win.cfg["model"].get("preset", mr.DEFAULT_PRESET)
            self.fill_model_options(current_preset)
            model_col.addWidget(self.model)
            fields.addLayout(model_col, 1)

            compute_col = QtWidgets.QVBoxLayout()
            compute_col.setContentsMargins(0, 0, 0, 0)
            compute_col.setSpacing(4)
            compute_col.addWidget(_TileLabel("運算裝置", "TileCaption"))
            self.compute = _ComputeComboBox(self.selection_tile)
            self.compute.setObjectName("ModelComputeCombo")
            self.compute.setAccessibleName("運算裝置")
            self.compute.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                       QtWidgets.QSizePolicy.Fixed)
            self.compute.setMinimumHeight(36)
            for device in VALID_MODEL_DEVICES:
                self.compute.addItem(_COMPUTE_LABELS.get(device, device),
                                     userData=device)
            self.compute.setCurrentText(win.cfg["model"]["device"])
            compute_col.addWidget(self.compute)
            fields.addLayout(compute_col, 1)

            sel.addLayout(fields)
            self.selection_helper = _TileLabel(
                "顯示卡（CUDA）快啲；冇 GPU 就用處理器（CPU）。", "TileHelper")
            self.selection_helper.setWordWrap(True)
            sel.addWidget(self.selection_helper)
            sel.addStretch(1)

            self.tiles = [self.summary_tile, self.selection_tile]
            self.tile_grid.add_tile(self.summary_tile, 0, 0)
            self.tile_grid.add_tile(self.selection_tile, 0, 1)

            # ---- GPU 與建議: GPU 分析 + VRAM 需求 + 模型建議 (full width) ----
            self.gpu_tile = _GpuTile(win, self)
            self.tile_grid.add_tile(self.gpu_tile, 1, 0, col_span=2)
            self.tiles.append(self.gpu_tile)

            self.model.currentIndexChanged.connect(self._refresh_summary)
            self.compute.currentIndexChanged.connect(self._refresh_summary)
            self.compute.currentIndexChanged.connect(self.gpu_tile.refresh)
            self.model.currentIndexChanged.connect(
                self.gpu_tile.refresh_apply_button)
            self._refresh_summary()

        def fill_model_options(self, select_preset=None):
            """(Re)build the 聽寫模型 combo from the current cfg.

            Called after an install so newly installed models become
            selectable. Keeps the current choice unless select_preset says
            otherwise. Signals stay connected: the live tiles and the dirty
            state follow the final index.
            """
            combo = self.model
            if select_preset is None:
                select_preset = (combo.currentData() if combo.count() else
                                 self.win.cfg["model"].get(
                                     "preset", mr.DEFAULT_PRESET))
            combo.clear()
            opts = mr.preset_options_for(self.win.cfg)
            for preset_id in opts:
                combo.addItem(mr.preset_label(preset_id, self.win.cfg),
                              userData=preset_id)
            if select_preset not in opts and select_preset == "auto":
                combo.addItem("Auto (legacy)", userData="auto")
            idx = combo.findData(select_preset)
            if idx < 0 and combo.count():
                idx = 0
            if idx >= 0:
                combo.setCurrentIndex(idx)

        def select_preset(self, preset_id):
            """Select a preset in the 聽寫模型 combo (no save; footer commits)."""
            idx = self.model.findData(preset_id)
            if idx >= 0 and idx != self.model.currentIndex():
                self.model.setCurrentIndex(idx)
            return idx >= 0

        def start_gpu_probe(self):
            """Refresh the GPU 分析 snapshot (entering the 模型 tab / 重新檢查)."""
            self.gpu_tile.start_probe()

        def _refresh_summary(self, *_args):
            """Keep the 目前模型 tile in step with the (possibly unsaved) choices."""
            model = self.model
            name = model.currentText() if model.currentIndex() >= 0 else ""
            name, shown, compute_type = _model_summary(
                name, self.compute.value(), self.win.cfg)
            self.summary_tile.set_value(name)
            self.status_label.setText("%s · %s · 本機" % (shown, compute_type))

        def apply_tokens(self, tokens):
            light = _model_control_qss(_palette(False, tokens["accent"]))
            dark = _model_control_qss(_palette(True, tokens["accent"]))
            for combo in (self.model, self.compute):
                setCustomStyleSheet(combo, light, dark)

    class _AppearancePage(QtWidgets.QWidget):
        """外觀 tab (ticket 05): three Variant-B tiles.

        主題 (friendly Cantonese choice; ``theme.currentText()`` stays the raw
        system/light/dark value), 強調色 (palette-aware swatch + 重設) and
        開機自啟動 (switch seeded from the applied registry/task state).
        """

        THEMES = (("跟隨系統", "system"), ("淺色", "light"), ("深色", "dark"))

        def __init__(self, win, parent=None):
            super().__init__(parent)
            self.win = win
            self.setObjectName("AppearancePage")
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(18)
            self.header = _PageHeader(
                "外觀", "揀一個睇得舒服嘅主題同強調色，改完即刻成個控制中心跟住變。",
                self)
            lay.addWidget(self.header)
            self.tile_grid = _TileGrid(self)
            lay.addWidget(self.tile_grid)

            # 1 — 主題: the visible hero is friendly Cantonese; the choice
            # handle's currentText() keeps the raw stored value.
            self.theme_tile = _ChoiceTile(
                "主題", "「跟隨系統」會跟住 Windows 嘅淺色／深色設定。",
                list(self.THEMES), ui_theme(win.cfg), text_is_data=True,
                parent=self.tile_grid)
            self.theme = self.theme_tile.choice
            self.theme_tile.action_button.setAccessibleName("更改主題")

            # 2 — 強調色: hero hex value + palette-painted swatch; 重設 goes
            # back to the brand accent through the same colorChanged seam.
            self.accent_tile = _SettingTile(
                "強調色", "",
                "撳色塊揀色；「重設」會返到預設嘅 %s。" % BRAND_ACCENT,
                parent=self.tile_grid)
            self.accent_button = _AccentPicker(
                QtGui.QColor(ui_accent(win.cfg)), "強調色", self.accent_tile)
            # Swatch first, then the hex as the tile's hero value; both are
            # live (see _refresh_accent).
            self.accent_tile.value_row.insertWidget(
                0, self.accent_button, 0, QtCore.Qt.AlignVCenter)
            self.reset_accent_button = self.accent_tile.add_action(
                "重設 →", self.reset_accent)
            self.reset_accent_button.setAccessibleName("重設強調色")
            self.accent_button.colorChanged.connect(self._refresh_accent)
            self._refresh_accent()

            # 3 — 開機自啟動: seeded from what is actually armed, not just
            # the persisted intent; save() still runs autostart.apply_intent.
            self.autostart = _FocusSwitch()
            self.autostart.setOnText("開")
            self.autostart.setOffText("關")
            self.autostart.setAccessibleName("開機自啟動")
            self.autostart.setChecked(_autostart_applied(win.cfg))
            self.autostart_tile = _SettingTile(
                "開機自啟動", "開" if self.autostart.isChecked() else "關",
                "登入 Windows 時自動開 WhisperTrad。",
                trailing=self.autostart, parent=self.tile_grid)
            self.autostart.checkedChanged.connect(self._refresh_autostart)

            self.tiles = [self.theme_tile, self.accent_tile,
                          self.autostart_tile]
            for i, tile in enumerate(self.tiles):
                self.tile_grid.add_tile(tile, i // 2, i % 2)

        def _refresh_accent(self, *_args):
            self.accent_tile.set_value(
                self.accent_button.color.name().upper())

        def _refresh_autostart(self, *_args):
            self.autostart_tile.set_value(
                "開" if self.autostart.isChecked() else "關")

        def reset_accent(self):
            """Put the accent swatch back on the brand default."""
            self.accent_button.setColor(QtGui.QColor(BRAND_ACCENT))

    _DICTATION_LANGUAGE_LABELS = {
        "auto": "自動偵測",
        "yue": "廣東話",
        "zh-CN": "中文（簡體）",
        "zh-TW": "中文（繁體）",
        "en": "English",
    }

    class _DictationDashboard(QtWidgets.QWidget):
        """聽寫 tab: the Variant-B control-centre dashboard.

        Six live tiles in a 2-column × 3-row grid:
          聽寫熱鍵 | 麥克風
          語言     | 簡體 → 香港繁體
          輸出方式 | 目前模型
        """

        def __init__(self, win, parent=None):
            super().__init__(parent)
            self.win = win
            self.setObjectName("DictationDashboard")
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(18)
            self.header = _PageHeader(
                "聽寫", "你點樣叫佢出嚟、聽咩話、點樣輸出。", self)
            lay.addWidget(self.header)
            self.tile_grid = _TileGrid(self)
            lay.addWidget(self.tile_grid)

            # 1 — 聽寫熱鍵: the HotkeyCapture field renders its own keycaps.
            self.hotkey = HotkeyCapture()
            self.hotkey.set_combo(win.cfg["hotkey"])
            self.hotkey_tile = _SettingTile(
                "聽寫熱鍵", helper="撳一下開始，再撳一下停。",
                value_widget=self.hotkey, parent=self.tile_grid)
            self.hotkey_tile.add_action("更改 →", self.hotkey.start_capture)

            # 2 — 麥克風: device name + accent level bars + the real test_mic.
            self.mic_tile = _SettingTile(
                "麥克風", "", "撳「試咪」錄 3 秒再播返出嚟",
                value_size="compact", parent=self.tile_grid)
            self.bars = _LevelBars(self.mic_tile)
            self.mic_action = self.mic_tile.make_action(
                "試咪 →", lambda: self.win.test_mic())
            self.mic_tile.action_button = self.mic_action
            bars_row = QtWidgets.QHBoxLayout()
            bars_row.setContentsMargins(0, 0, 0, 0)
            bars_row.setSpacing(10)
            bars_row.addWidget(self.bars, 0, QtCore.Qt.AlignVCenter)
            bars_row.addStretch(1)
            bars_row.addWidget(self.mic_action, 0, QtCore.Qt.AlignVCenter)
            self.mic_tile.body.insertLayout(
                self.mic_tile.body.indexOf(self.mic_tile.helper_label), bars_row)

            # 3 — 語言
            self.language_tile = _ChoiceTile(
                "語言", "廣東話 · 中文 · English · 自動",
                [(_DICTATION_LANGUAGE_LABELS.get(code, code), code)
                 for code in LANGUAGES],
                win.cfg["language"], text_is_data=True, parent=self.tile_grid)

            # 4 — 簡體 → 香港繁體
            self.trad_switch = _FocusSwitch()
            self.trad_switch.setOnText("開")
            self.trad_switch.setOffText("關")
            self.trad_switch.setChecked(bool(win.cfg["convert_to_traditional"]))
            self.trad_switch.setAccessibleName("簡體 → 香港繁體")
            self.trad_tile = _SettingTile(
                "簡體 → 香港繁體",
                "開" if self.trad_switch.isChecked() else "關",
                "講普通話都出香港繁體口語", trailing=self.trad_switch,
                parent=self.tile_grid)

            # 5 — 輸出方式
            self.output_tile = _ChoiceTile(
                "輸出方式", "貼上最快；逐字打字畀某啲 game",
                [("貼上 (Ctrl+V)", "paste"), ("逐字打字", "type")],
                win.cfg.get("delivery_mode", "paste"), text_is_data=False,
                parent=self.tile_grid)

            # 6 — 目前模型: whole tile opens the 模型 tab.
            self.model_tile = _SettingTile(
                "目前模型", "", "", parent=self.tile_grid,
                on_click=lambda: win.select_tab("model"))
            self.model_tile.add_action("設定 →", lambda: win.select_tab("model"))
            self.model_tile.setToolTip("撳入去「模型」分頁")

            self.tiles = [self.hotkey_tile, self.mic_tile, self.language_tile,
                          self.trad_tile, self.output_tile, self.model_tile]
            for i, tile in enumerate(self.tiles):
                self.tile_grid.add_tile(tile, i // 2, i % 2)
            self.hotkey_tile.action_button.setAccessibleName("更改聽寫熱鍵")
            self.mic_action.setAccessibleName("試咪")
            self.language_tile.action_button.setAccessibleName("更改語言")
            self.output_tile.action_button.setAccessibleName("更改輸出方式")
            self.model_tile.action_button.setAccessibleName("去模型分頁")

            # live state
            win.recording_page.device.currentIndexChanged.connect(
                self._refresh_mic_device)
            win.recording_page.meter.valueChanged.connect(self.bars.set_level)
            self.trad_switch.checkedChanged.connect(self._refresh_trad)
            win.model_page.model.currentIndexChanged.connect(self._refresh_model)
            win.model_page.compute.currentIndexChanged.connect(self._refresh_model)
            self._refresh_mic_device()
            self._refresh_trad()
            self._refresh_model()

        def _refresh_mic_device(self, *_args):
            name = self.win.recording_page.device.value()
            display = "預設麥克風" if name in ("", "default") else name
            self.mic_tile.set_value(display)

        def _refresh_trad(self, *_args):
            self.trad_tile.set_value(
                "開" if self.trad_switch.isChecked() else "關")

        def _refresh_model(self, *_args):
            model = self.win.model_page.model
            name = model.currentText() if model.currentIndex() >= 0 else ""
            name, shown, compute_type = _model_summary(
                name, self.win.model_page.compute.value(), self.win.cfg)
            self.model_tile.set_value(name)
            self.model_tile.set_helper(
                "%s · %s · 本機" % (shown, compute_type), tone="success")

    _TAB_LABELS = (("dictation", "聽寫"), ("recording", "錄音"),
                   ("model", "模型"), ("appearance", "外觀"))

    class _TabScroll(QtWidgets.QScrollArea):
        """A scroll area whose size hint never lets tall content stretch the window."""

        def __init__(self, parent=None):
            super().__init__(parent)
            # The scroll area is not a setting: keep it out of the Tab chain
            # so focus walks top bar → tiles → footer without a dead stop.
            self.setFocusPolicy(QtCore.Qt.NoFocus)

        def sizeHint(self):
            return QtCore.QSize(940, 520)

        def minimumSizeHint(self):
            return QtCore.QSize(200, 120)

    class _TabPage(QtWidgets.QWidget):
        """One control-centre tab: a scroll area around a content column.

        Downstream tickets (02–05) put their tiles in ``content``/``column``;
        the window only ever shows this tab through ``tab_stack``.
        """

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName("TabPage")
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(0)
            self.scroll = _TabScroll(self)
            self.scroll.setObjectName("TabScroll")
            self.scroll.setWidgetResizable(True)
            self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
            self.scroll.setHorizontalScrollBarPolicy(
                QtCore.Qt.ScrollBarAlwaysOff)
            # Transparent scroll chrome is part of the window-level token QSS
            # (QScrollArea#TabScroll), not a per-widget style sheet.
            self.content = QtWidgets.QWidget()
            self.content.setObjectName("TabContent")
            self.column = QtWidgets.QVBoxLayout(self.content)
            self.column.setContentsMargins(36, 24, 36, 24)
            self.column.setSpacing(18)
            self.scroll.setWidget(self.content)
            lay.addWidget(self.scroll)

        def add_page(self, page):
            self.column.addWidget(page)

    class _PillTab(QtWidgets.QPushButton):
        """Checkable text-only pill used in the top bar (no icon rail)."""

        def __init__(self, text, parent=None):
            super().__init__(text, parent)
            self.setObjectName("PillTab")
            self.setCheckable(True)
            self.setAutoExclusive(False)
            self.setCursor(QtCore.Qt.PointingHandCursor)
            self.setAccessibleName(text)
            self.setMinimumHeight(32)
            self.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                               QtWidgets.QSizePolicy.Fixed)

    def _tile_stylesheet(tokens):
        """Variant-B tile QSS, built only from _palette() tokens."""
        return (
            "QFrame#Tile {{ background: {surface}; border: 1px solid {border};"
            " border-radius: 16px; }}"
            "QFrame#Tile[clickable=\"true\"]:hover {{ border: 1px solid {accent}; }}"
            "QScrollArea#TabScroll {{ background: transparent; border: none; }}"
            "QScrollArea#TabScroll > QWidget > QWidget {{"
            " background: transparent; }}"
            "QLabel#PageTitle {{ color: {text}; font-size: 34px; font-weight: 700; }}"
            "QLabel#PageDescription {{ color: {caption}; font-size: 13px; }}"
            "QLabel#TileCaption {{ color: {caption}; font-size: 12px;"
            " font-weight: 600; }}"
            "QLabel#TileValue {{ color: {text}; font-size: 22px;"
            " font-weight: 700; }}"
            "QLabel#TileValueCompact {{ color: {text}; font-size: 17px;"
            " font-weight: 600; }}"
            "QLabel#TileHelper {{ color: {caption}; font-size: 12px; }}"
            "QLabel#TileHelperSuccess {{ color: {success}; font-size: 12px; }}"
            "QProgressBar#MicMeter {{ background: {track}; border: none;"
            " border-radius: 4px; min-height: 8px; max-height: 10px; }}"
            "QProgressBar#MicMeter::chunk {{ background: {accent_text};"
            " border-radius: 4px; }}"
            "QLabel#MicTestStatus {{ color: {caption}; font-size: 13px;"
            " font-weight: 600; }}"
            "QLabel#MicTestStatus[tone=\"recording\"] {{ color: {danger}; }}"
            "QLabel#MicTestStatus[tone=\"playing\"] {{ color: {accent_text}; }}"
            "QLabel#MicTestStatus[tone=\"done\"] {{ color: {success}; }}"
            "QLabel#KeyCap {{ background: {keycap_bg}; color: {keycap_text};"
            " border: 1px solid {keycap_border}; border-radius: 8px;"
            " padding: 5px 14px; font-size: 19px; font-weight: 600; }}"
            "QLabel#KeyCapPlus {{ color: {caption}; font-size: 17px; }}"
            "QLabel#KeyCapPrompt {{ color: {accent_text}; font-size: 17px;"
            " font-weight: 600; }}"
            "QFrame#HotkeyCapture {{ background: transparent;"
            " border: 1px solid transparent; border-radius: 8px; }}"
            "QFrame#HotkeyCapture:focus {{ border: 1px solid {accent}; }}"
            "QFrame#HotkeyCapture[capturing=\"true\"] {{"
            " border: 1px solid {accent}; }}"
            "QPushButton#TileAction {{ color: {accent_text}; background: transparent;"
            " border: none; padding: 2px 2px; font-size: 13px;"
            " font-weight: 600; }}"
            "QPushButton#TileAction:hover {{ color: {text}; }}"
            "QPushButton#TileAction:focus {{ border: 1px solid {accent};"
            " border-radius: 6px; }}"
            "QMenu#TileMenu {{ background-color: {surface}; color: {text};"
            " border: 1px solid {border}; border-radius: 10px; padding: 6px; }}"
            "QMenu#TileMenu::item {{ color: {text}; background: transparent;"
            " padding: 7px 24px 7px 10px; border-radius: 6px; }}"
            "QMenu#TileMenu::item:selected {{ background-color: {hover};"
            " color: {text}; }}"
            # ---- 模型 tab (ticket 04) ----
            "QLabel#ModelSummarySubtitle {{ color: {success}; font-size: 13px;"
            " font-weight: 600; }}"
            "QLabel#ModelTitle {{ color: {text}; font-size: 14px;"
            " font-weight: 600; }}"
            "QLabel#ModelDescription {{ color: {caption}; font-size: 12px; }}"
            "QLabel#ModelSize {{ color: {caption}; font-size: 12px; }}"
            "QLabel#ModelStatus {{ font-size: 11px; font-weight: 600;"
            " padding: 2px 10px; border-radius: 9px; }}"
            "QLabel#ModelStatus[state=\"installed\"] {{ color: {success};"
            " background: {success_bg}; border: 1px solid {success_border}; }}"
            "QLabel#ModelStatus[state=\"missing\"] {{ color: {caption};"
            " background: {chip_bg}; border: 1px solid {border}; }}"
            "QLabel#ModelStatus[state=\"busy\"] {{ color: {accent_text};"
            " background: {accent_soft}; border: 1px solid {accent}; }}"
            "QLabel#ModelFit {{ font-size: 11px; font-weight: 600;"
            " padding: 2px 10px; border-radius: 9px; }}"
            "QLabel#ModelFit[state=\"good\"] {{ color: {success};"
            " background: {success_bg}; border: 1px solid {success_border}; }}"
            "QLabel#ModelFit[state=\"tight\"] {{ color: {accent_text};"
            " background: {accent_soft}; border: 1px solid {accent}; }}"
            "QLabel#ModelFit[state=\"low\"] {{ color: {danger};"
            " background: {chip_bg}; border: 1px solid {border}; }}"
            "QLabel#ModelFit[state=\"unassessed\"] {{ color: {caption};"
            " background: {chip_bg}; border: 1px solid {border}; }}"
            "QFrame#ModelRow {{ background: transparent; border: none;"
            " border-bottom: 1px solid {border}; }}"
            "QWidget#ModelList {{ background: transparent; border: none; }}"
            "QFrame#ModelListFrame {{ background-color: {field_bg};"
            " border: 1px solid {border}; border-radius: 10px; }}"
            "QScrollArea#ModelListScroll {{ background: transparent;"
            " border: none; }}"
            "QScrollArea#ModelListScroll QWidget#qt_scrollarea_viewport {{"
            " background: transparent; }}"
            "QProgressBar#ModelProgress {{ background: {track}; border: none;"
            " border-radius: 3px; }}"
            "QProgressBar#ModelProgress::chunk {{ background: {accent};"
            " border-radius: 3px; }}"
            "QScrollArea#ModelListScroll QScrollBar:vertical {{"
            " background: transparent; width: 8px; margin: 0; }}"
            "QScrollArea#ModelListScroll QScrollBar::handle:vertical {{"
            " background: {border}; border-radius: 4px; min-height: 24px; }}"
            "QScrollArea#ModelListScroll QScrollBar::handle:vertical:hover {{"
            " background: {caption}; }}"
            "QScrollArea#ModelListScroll QScrollBar::add-line:vertical,"
            " QScrollArea#ModelListScroll QScrollBar::sub-line:vertical {{"
            " height: 0; }}"
            "QScrollArea#ModelListScroll QScrollBar::add-page:vertical,"
            " QScrollArea#ModelListScroll QScrollBar::sub-page:vertical {{"
            " background: transparent; }}"
        ).format(**tokens)

    def _model_control_qss(tokens):
        """Token QSS for the 模型 tab's combo boxes and line edits.

        Applied with qfluentwidgets' setCustomStyleSheet (light/dark variants)
        so the stock controls follow the B palette instead of Fluent's
        default light fills.
        """
        return (
            "ComboBox#ModelPresetCombo, ComboBox#ModelComputeCombo {{"
            " color: {text}; background-color: {field_bg};"
            " border: 1px solid {field_border}; border-radius: 8px;"
            " padding: 5px 31px 6px 11px; text-align: left; font-size: 14px; }}"
            "ComboBox#ModelPresetCombo:hover, ComboBox#ModelComputeCombo:hover {{"
            " background-color: {hover}; border: 1px solid {accent}; }}"
            "ComboBox#ModelPresetCombo:pressed, ComboBox#ModelComputeCombo:pressed {{"
            " background-color: {hover}; border: 1px solid {accent}; }}"
            "ComboBox#ModelPresetCombo:focus, ComboBox#ModelComputeCombo:focus {{"
            " border: 1px solid {accent}; }}"
            "ComboBox#ModelPresetCombo[isPlaceholderText=true],"
            " ComboBox#ModelComputeCombo[isPlaceholderText=true] {{"
            " color: {caption}; }}"
            "LineEdit#ModelSearch, LineEdit#ModelRepoInput {{"
            " color: {text}; background-color: {field_bg};"
            " border: 1px solid {field_border}; border-radius: 8px;"
            " padding: 0px 10px; selection-background-color: {accent};"
            " selection-color: {on_accent}; }}"
            "LineEdit#ModelSearch {{ padding-right: 58px; }}"
            "LineEdit#ModelSearch:hover, LineEdit#ModelRepoInput:hover {{"
            " background-color: {hover}; border: 1px solid {accent}; }}"
            "LineEdit#ModelSearch:focus, LineEdit#ModelRepoInput:focus {{"
            " background-color: {field_bg}; border: 1px solid {accent}; }}"
        ).format(**tokens)

    def _model_button_qss(tokens):
        """Token QSS for the model library's PushButtons (custom stylesheet)."""
        return (
            "QPushButton#ModelInstallButton {{ color: {on_accent};"
            " background-color: {accent}; border: 1px solid {accent};"
            " border-radius: 6px; padding: 4px 12px; font-size: 12px;"
            " font-weight: 600; }}"
            "QPushButton#ModelInstallButton:hover {{ border: 1px solid {text}; }}"
            "QPushButton#ModelInstallButton:focus {{ border: 1px solid {text}; }}"
            "QPushButton#ModelInstallButton:disabled {{ color: {caption};"
            " background-color: {chip_bg}; border: 1px solid {border}; }}"
            "QPushButton#ModelCancelButton {{ color: {accent_text};"
            " background-color: {accent_soft}; border: 1px solid {accent};"
            " border-radius: 6px; padding: 4px 12px; font-size: 12px;"
            " font-weight: 600; }}"
            "QPushButton#ModelCancelButton:hover {{ background-color: {hover}; }}"
            "QPushButton#ModelCancelButton:focus {{ border: 1px solid {text}; }}"
            "QPushButton#ModelDeleteButton {{ color: {danger};"
            " background-color: transparent; border: 1px solid {border};"
            " border-radius: 6px; padding: 4px 12px; font-size: 12px; }}"
            "QPushButton#ModelDeleteButton:hover {{ background-color: {hover};"
            " border: 1px solid {danger}; }}"
            "QPushButton#ModelDeleteButton:focus {{ border: 1px solid {danger}; }}"
            "QPushButton#ModelRepoButton {{ color: {text};"
            " background-color: {chip_bg}; border: 1px solid {border};"
            " border-radius: 6px; padding: 5px 14px; font-size: 12px;"
            " font-weight: 600; }}"
            "QPushButton#ModelRepoButton:hover {{ background-color: {hover};"
            " border: 1px solid {accent}; }}"
            "QPushButton#ModelRepoButton:focus {{ border: 1px solid {accent}; }}"
        ).format(**tokens)

    def _onboarding_stylesheet(tokens):
        """Onboarding wizard chrome QSS, built only from _palette() tokens."""
        return (
            "QWidget#OnboardingWizard {{ background: {canvas}; }}"
            "QFrame#OnboardingTopBar {{ background: {canvas}; }}"
            "QLabel#BrandLabel {{ color: {text}; font-size: 17px;"
            " font-weight: 700; }}"
            "QLabel#StepLabel {{ color: {caption}; font-size: 13px;"
            " font-weight: 600; }}"
            "QFrame#FooterBar {{ background: {surface};"
            " border-top: 1px solid {border}; }}"
            "QLabel#OnboardingIntro {{ color: {text}; font-size: 14px; }}"
            "QLabel#OnboardingNote {{ color: {caption}; font-size: 12px; }}"
            "QLabel#OnboardingRecommendation {{ color: {accent_text};"
            " font-size: 14px; font-weight: 600; }}"
            "QLabel#OnboardingGate {{ color: {danger}; font-size: 12px;"
            " font-weight: 600; }}"
            "QLabel#OnboardingTutorial {{ color: {text}; font-size: 14px; }}"
            "QLabel#OnboardingTrialHint {{ color: {caption}; font-size: 12px; }}"
        ).format(**tokens)

    def _onboarding_trial_qss(tokens):
        """Token QSS for the onboarding wizard's optional 試講 input."""
        return (
            "LineEdit#TrialInput {{ color: {text}; background-color: {field_bg};"
            " border: 1px solid {field_border}; border-radius: 8px;"
            " padding: 0px 10px; selection-background-color: {accent};"
            " selection-color: {on_accent}; }}"
            "LineEdit#TrialInput:hover {{ background-color: {hover};"
            " border: 1px solid {accent}; }}"
            "LineEdit#TrialInput:focus {{ background-color: {field_bg};"
            " border: 1px solid {accent}; }}"
        ).format(**tokens)

    class SettingsWindow(QtWidgets.QWidget):
        """Control-centre settings window: top pill tabs, four tabs, one footer."""

        def __init__(self, cfg_path):
            super().__init__()
            self.setObjectName("SettingsWindow")
            self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            self.cfg_path = cfg_path
            # The app's store when it already owns this file (an in-process
            # GUI save then updates the snapshot the hook reads); otherwise
            # a store of our own (standalone run, tests).
            self._store = config_store.for_path(cfg_path)
            cfg = self._store.get()
            adopted = mm.adopt_builtins(cfg)
            if adopted["model"]["installed"] != cfg["model"]["installed"]:
                self._store.replace(adopted)
            self.cfg = adopted
            self._apply_theme_policy()
            self.setWindowTitle("WhisperTrad 設定")
            self.setWindowIcon(_app_window_icon())
            self.setMinimumSize(940, 640)
            self.resize(1000, 700)
            self._loading = False
            self._saved_state = None
            self._live_appearance = None
            self._build()

        def _apply_theme_policy(self, theme=None, accent=None):
            """Apply a theme + accent to qfluentwidgets and the shell chrome.

            With no arguments this is the persisted policy (window open,
            save, reopen). Ticket 05's live preview passes the in-memory
            control values instead: ``theme`` is the raw system/light/dark
            value, ``accent`` is '#RRGGBB'. qfluentwidgets is switched too so
            its own widgets (InfoBar, ComboBox popups, the colour dialog,
            SwitchButton) follow at once. ``system`` maps to Theme.AUTO, which
            qfluentwidgets resolves from the OS each time setTheme() runs.
            """
            if theme is None:
                theme = ui_theme(self.cfg)
            if accent is None:
                accent = ui_accent(self.cfg)
            setTheme(_fluent_theme(theme))
            setThemeColor(accent)
            self._live_appearance = (theme, accent.upper())
            if hasattr(self, "top_bar"):
                self._apply_shell_style(theme, accent)

        def _device_names(self):
            return _unique_device_names()

        def _build(self):
            # ---- window chrome: top bar / stacked tabs / one footer ----
            root = QtWidgets.QVBoxLayout(self)
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(0)

            self.top_bar = QtWidgets.QFrame(self)
            self.top_bar.setObjectName("TopBar")
            top = QtWidgets.QHBoxLayout(self.top_bar)
            top.setContentsMargins(36, 16, 36, 16)
            top.setSpacing(8)
            self.brand_label = QtWidgets.QLabel("WhisperTrad", self.top_bar)
            self.brand_label.setObjectName("BrandLabel")
            top.addWidget(self.brand_label)
            top.addSpacing(20)
            self.tabs = {}
            for key, label in _TAB_LABELS:
                tab = _PillTab(label, self.top_bar)
                tab.clicked.connect(
                    lambda _checked=False, k=key: self.select_tab(k))
                self.tabs[key] = tab
                top.addWidget(tab)
            top.addStretch(1)
            self.top_status_label = QtWidgets.QLabel("● 準備好", self.top_bar)
            self.top_status_label.setObjectName("TopStatus")
            self.top_status_label.setAccessibleName("視窗狀態")
            top.addWidget(self.top_status_label, 0,
                          QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            root.addWidget(self.top_bar)

            self.tab_stack = QtWidgets.QStackedWidget(self)
            self.tab_stack.setObjectName("TabStack")
            self.tab_stack.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                         QtWidgets.QSizePolicy.Expanding)

            # ---- the remaining page objects, re-homed into their tabs ----
            self.appearance_page = _AppearancePage(self)
            self.general_page = _GeneralPage(self, self.appearance_page)
            self.recording_page = _RecordingPage(self)
            self.model_page = _ModelPage(self)
            self.models_page = _ModelManagerPage(self)

            # ---- ticket 02: the 聽寫 tab is the Variant-B tile dashboard ----
            self.dictation_page = _DictationDashboard(self)
            # The historical page names stay as thin controllers over the
            # dashboard controls (save()/tests use them as the seam).
            self.hotkey_page = _HotkeyPage(self, self.dictation_page)
            self.language_page = _LanguagePage(self, self.dictation_page)
            # the GPU tile's recommendation follows the (unsaved) language
            self.language_page.language.currentIndexChanged.connect(
                self.model_page.gpu_tile.refresh)

            layout = {
                "dictation": [self.dictation_page],
                "recording": [self.recording_page],
                "model": [self.model_page, self.models_page],
                "appearance": [self.appearance_page],
            }
            self.tab_pages = {}
            for key, _label in _TAB_LABELS:
                page = _TabPage()
                for child in layout[key]:
                    page.add_page(child)
                page.column.addStretch(1)
                self.tab_pages[key] = page
                self.tab_stack.addWidget(page)
            root.addWidget(self.tab_stack, 1)

            self.footer = QtWidgets.QFrame(self)
            self.footer.setObjectName("FooterBar")
            foot = QtWidgets.QHBoxLayout(self.footer)
            foot.setContentsMargins(36, 12, 36, 12)
            foot.setSpacing(12)
            self.dirty_label = QtWidgets.QLabel("所有改動已儲存", self.footer)
            self.dirty_label.setObjectName("DirtyLabel")
            self.dirty_label.setAccessibleName("儲存狀態")
            foot.addWidget(self.dirty_label)
            foot.addStretch(1)
            self.revert_button = _FocusPushButton("還原變更", self.footer)
            self.revert_button.setObjectName("RevertButton")
            self.revert_button.setAccessibleName("還原變更")
            self.revert_button.clicked.connect(self.revert)
            foot.addWidget(self.revert_button)
            self.save_button = _FocusPrimaryPushButton("儲存變更 →", self.footer)
            self.save_button.setObjectName("SaveButton")
            self.save_button.setAccessibleName("儲存變更")
            self.save_button.clicked.connect(self.save)
            foot.addWidget(self.save_button)
            root.addWidget(self.footer)

            self._save_shortcut = QtGui.QShortcut(
                QtGui.QKeySequence("Ctrl+S"), self)
            self._save_shortcut.setContext(
                QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self._save_shortcut.activated.connect(self.save)

            self._wire_dirty_tracking()
            self._saved_state = self._snapshot()
            self._wire_tab_order()
            self.select_tab("dictation")
            self._apply_shell_style()
            # The controls were seeded from cfg, so this is what is on screen.
            self._live_appearance = (ui_theme(self.cfg),
                                     ui_accent(self.cfg).upper())
            self._refresh_dirty()

        # ---- keyboard tab order (top bar → tiles → footer) ----

        def _wire_tab_order(self):
            """One explicit Tab chain across the whole window.

            Each tab page is a QStackedWidget child, so Qt's automatic chain
            would walk the hidden pages' controls too. Wire the visible order
            by hand: brand-less top bar pills → the active tab's controls →
            footer (還原變更, 儲存變更) and back to the first pill. Controls
            that are hidden or disabled (e.g. 刪除 on an uninstalled model)
            are skipped by Qt while still keeping the chain valid.
            """
            dp = self.dictation_page
            rp = self.recording_page
            mp = self.model_page
            ms = self.models_page
            ap = self.appearance_page
            top = [self.tabs[key] for key, _label in _TAB_LABELS]
            dictation = [dp.hotkey, dp.hotkey_tile.action_button,
                         dp.mic_action, dp.language_tile.action_button,
                         dp.trad_switch, dp.output_tile.action_button,
                         dp.model_tile.action_button]
            recording = [rp.device_tile.action_button, rp.test_mic_button]
            model = [mp.model, mp.compute, mp.gpu_tile.refresh_btn,
                     mp.gpu_tile.apply_btn]
            library = [ms.search]
            for row in ms.rows.values():
                # visual order: the row's action (安裝 or 刪除). Hidden ones
                # (刪除 when not installed, 安裝 once installed) are skipped
                # by Qt while still keeping the chain valid.
                for key in ("install_btn", "delete_btn"):
                    library.append(row[key])
            library += [ms.repo_input, ms.repo_button]
            appearance = [ap.theme_tile.action_button, ap.accent_button,
                          ap.reset_accent_button, ap.autostart]
            footer = [self.revert_button, self.save_button]
            chain = top + dictation + recording + model + library + appearance + footer
            for first, second in zip(chain, chain[1:]):
                QtWidgets.QWidget.setTabOrder(first, second)

        # ---- tab navigation ----

        def select_tab(self, key):
            """Show one of the four tabs; unsaved edits stay in the widgets."""
            if key not in self.tab_pages:
                raise KeyError(key)
            self.current_tab = key
            self.tab_stack.setCurrentWidget(self.tab_pages[key])
            for other, tab in self.tabs.items():
                tab.setChecked(other == key)
            if key == "model":
                # 入「模型」tab 時做一次 GPU 分析（off the UI thread）
                self.model_page.start_gpu_probe()

        # ---- dirty tracking / revert ----

        def _snapshot(self):
            """The editable control values, as the save() schema reads them."""
            return {
                "device": self.recording_page.device.currentText(),
                "hotkey": self.hotkey_page.hotkey.combo(),
                "language": self.language_page.language.value(),
                "trad": self.language_page.trad.isChecked(),
                "output": self.language_page.output.value(),
                "preset": self.model_page.model.itemData(
                    self.model_page.model.currentIndex()),
                "compute": self.model_page.compute.value(),
                "theme": self.appearance_page.theme.value(),
                "accent": self.appearance_page.accent_button.color.name().upper(),
                "autostart": self.general_page.autostart.isChecked(),
            }

        def _apply_snapshot(self, state):
            """Put the controls back to a snapshot without marking dirty."""
            self._loading = True
            try:
                device = self.recording_page.device
                idx = device.findText(state["device"])
                device.setCurrentIndex(idx if idx >= 0 else 0)
                self.hotkey_page.hotkey.set_combo(state["hotkey"])
                self.language_page.language.setCurrentText(state["language"])
                self.language_page.trad.setChecked(bool(state["trad"]))
                output = self.language_page.output
                idx = output.findData(state["output"])
                output.setCurrentIndex(idx if idx >= 0 else 0)
                model = self.model_page.model
                idx = model.findData(state["preset"])
                if idx >= 0:
                    model.setCurrentIndex(idx)
                self.model_page.compute.setCurrentText(state["compute"])
                self.appearance_page.theme.setCurrentText(state["theme"])
                self.appearance_page.accent_button.setColor(
                    QtGui.QColor(state["accent"]))
                self.general_page.autostart.setChecked(bool(state["autostart"]))
            finally:
                self._loading = False

        def _wire_dirty_tracking(self):
            self.recording_page.device.currentIndexChanged.connect(
                self._on_control_changed)
            self.hotkey_page.hotkey.comboChanged.connect(
                self._on_control_changed)
            self.language_page.language.currentIndexChanged.connect(
                self._on_control_changed)
            self.language_page.trad.checkedChanged.connect(
                self._on_control_changed)
            self.language_page.output.currentIndexChanged.connect(
                self._on_control_changed)
            self.model_page.model.currentIndexChanged.connect(
                self._on_control_changed)
            self.model_page.compute.currentIndexChanged.connect(
                self._on_control_changed)
            self.appearance_page.theme.currentIndexChanged.connect(
                self._on_control_changed)
            self.appearance_page.accent_button.colorChanged.connect(
                self._on_control_changed)
            self.general_page.autostart.checkedChanged.connect(
                self._on_control_changed)

        def _on_control_changed(self, *_args):
            if self._loading:
                return
            self._apply_live_appearance()
            self._refresh_dirty()

        def _apply_live_appearance(self):
            """Preview the appearance controls immediately (no save).

            Only theme/accent are previewed. This deliberately does not touch
            ``_saved_state`` or ``self.cfg``: the footer stays dirty and
            closing without saving still leaves the old theme on disk.
            """
            theme = self.appearance_page.theme.value()
            accent = self.appearance_page.accent_button.color.name().upper()
            if self._live_appearance == (theme, accent):
                return
            self._apply_theme_policy(theme, accent)

        def is_dirty(self):
            return self._snapshot() != self._saved_state

        def _refresh_dirty(self):
            dirty = self.is_dirty()
            self.save_button.setEnabled(dirty)
            self.revert_button.setEnabled(dirty)
            self.dirty_label.setText(
                "有未儲存嘅改動" if dirty else "所有改動已儲存")
            self.top_status_label.setText(
                "● 有未儲存嘅改動" if dirty else "● 準備好")
            self.top_status_label.setProperty(
                "dirty", "true" if dirty else "false")
            _repolish(self.top_status_label)
            return dirty

        def revert(self):
            """Discard unsaved edits: controls go back to the last saved state."""
            self._apply_snapshot(self._saved_state)
            # Live preview may have re-themed the window; put the saved
            # theme/accent back on qfluentwidgets and the shell as well.
            self._apply_theme_policy(self._saved_state["theme"],
                                     self._saved_state["accent"])
            self._refresh_dirty()

        # ---- shell chrome palette (token-driven; no raw hex here) ----

        def _apply_shell_style(self, theme=None, accent=None):
            if theme is None:
                theme = ui_theme(self.cfg)
            if accent is None:
                accent = ui_accent(self.cfg)
            dark = _theme_dark_flag(theme)
            if dark is None:
                # Theme.AUTO was just resolved by setTheme(); qfluentwidgets
                # stores the OS choice in qconfig.theme.
                dark = isDarkTheme()
            p = _palette(dark, accent)
            self.setStyleSheet(
                "QWidget#SettingsWindow {{ background: {canvas}; }}"
                "QFrame#TopBar {{ background: {canvas}; }}"
                "QLabel#BrandLabel {{ color: {text}; font-size: 17px;"
                " font-weight: 700; }}"
                "QLabel#TopStatus {{ color: {success}; font-size: 12px;"
                " font-weight: 600; }}"
                "QLabel#TopStatus[dirty=\"true\"] {{ color: {accent_text}; }}"
                "QPushButton#PillTab {{ color: {caption}; background: transparent;"
                " border: none; border-radius: 16px; padding: 6px 16px;"
                " font-size: 13px; }}"
                "QPushButton#PillTab:hover {{ color: {text}; }}"
                "QPushButton#PillTab:checked {{ background: {accent};"
                " color: {on_accent}; font-weight: 700; }}"
                "QPushButton#PillTab:focus {{ border: 1px solid {accent_text};"
                " padding: 5px 15px; }}"
                "QPushButton#PillTab:checked:focus {{"
                " border: 1px solid {on_accent}; }}"
                "QFrame#FooterBar {{ background: {surface};"
                " border-top: 1px solid {border}; }}"
                "QLabel#DirtyLabel {{ color: {caption}; font-size: 12px; }}"
                .format(**p) + _tile_stylesheet(p))
            self._tokens = p
            # Custom-painted tile bits (level bars, switch colours) follow.
            for tile in self.findChildren(_Tile):
                tile.apply_tokens(p)
            # The model page is a plain QWidget (header + tile grid), not a
            # _Tile; its combos still need the token QSS.
            if hasattr(self, "model_page"):
                self.model_page.apply_tokens(p)
            # A fresh stylesheet on the window re-polishes the whole subtree;
            # make sure the custom-painted pickers redraw too.
            for picker in self.findChildren(_AccentPicker):
                picker.update()

        # ---- native Win32 taskbar icon ----

        def showEvent(self, event):
            _apply_native_window_icon(self)
            super().showEvent(event)

        # ---- close confirmation ----

        def closeEvent(self, event):
            if self.is_dirty():
                answer = QtWidgets.QMessageBox.warning(
                    self, "未儲存嘅改動",
                    "有未儲存嘅改動。要唔要儲存先？",
                    QtWidgets.QMessageBox.StandardButton.Save
                    | QtWidgets.QMessageBox.StandardButton.Discard
                    | QtWidgets.QMessageBox.StandardButton.Cancel,
                    QtWidgets.QMessageBox.StandardButton.Save)
                if answer == QtWidgets.QMessageBox.StandardButton.Save:
                    self.save()
                    event.accept()
                    return
                if answer == QtWidgets.QMessageBox.StandardButton.Discard:
                    event.accept()
                    return
                event.ignore()
                return
            event.accept()

        def apply_cfg(self, cfg):
            """Persist a cfg mutated by a background worker (model installs)."""
            self._store.replace(cfg)
            self.cfg = cfg
            # A worker only touches model.installed; any unsaved control edits
            # the user has in the window stay dirty against the baseline.
            self._refresh_dirty()

        def save(self):
            cfg = self._store.get()  # validated snapshot, not a raw file read
            cfg["recording"]["device"] = self.recording_page.device.currentText()
            cfg["hotkey"] = self.hotkey_page.hotkey.combo()
            cfg["language"] = self.language_page.language.value()
            cfg["convert_to_traditional"] = self.language_page.trad.isChecked()
            cfg["delivery_mode"] = self.language_page.output.value()
            cfg["model"]["preset"] = self.model_page.model.itemData(
                self.model_page.model.currentIndex())
            cfg["model"]["device"] = self.model_page.compute.value()
            cfg["ui"]["theme"] = self.appearance_page.theme.value()
            cfg["ui"]["accent"] = self.appearance_page.accent_button.color.name().upper()
            cfg["general"]["start_at_login"] = self.general_page.autostart.isChecked()
            self._store.replace(cfg)
            self.cfg = cfg
            self._apply_theme_policy()
            # The controls now equal what is stored: the footer goes clean.
            self._saved_state = self._snapshot()
            self._refresh_dirty()
            self.model_page.gpu_tile.refresh()
            try:
                autostart.apply_intent(
                    enabled=cfg["general"]["start_at_login"], sync_task=True)
            except Exception as e:
                InfoBar.error(
                    "開機自啟動設定唔到",
                    "設定已儲存，但登入自動開機未能套用：%s" % e,
                    parent=self, position=InfoBarPosition.TOP)
            InfoBar.success(
                "已儲存", "模型改動下次聽寫起生效。",
                parent=self, position=InfoBarPosition.TOP)

        def test_mic(self):
            """Record ~3s through the selected device; live metre; play back."""
            try:
                page = self.recording_page
                page._test_state("recording")
                process = _MicTest(
                    page.device.currentText(),
                    page.meter,
                    parent=self)
                process.signals.state.connect(page._test_state)
                process.signals.error.connect(self._mic_test_error)
                self._mic_process = process
                process.start()
            except Exception as e:
                InfoBar.error(
                    "試咪失敗", repr(e), parent=self,
                    position=InfoBarPosition.TOP)

        def _mic_test_error(self, msg):
            self.recording_page._test_state("idle")
            InfoBar.error(
                "試咪失敗", msg, parent=self,
                position=InfoBarPosition.TOP)

    class _MicSignals(QtCore.QObject):
        """Thread->GUI signal carrier for the mic test.

        The mic test runs on a plain ``threading.Thread`` with no Qt event
        loop, so ``QTimer.singleShot``/direct callback calls from that thread
        are silently lost. Emitting a Qt signal with a queued connection (the
        default for cross-thread receivers) delivers to the main loop instead.
        """

        meter = QtCore.Signal(float)   # RMS-derived level 0..100
        state = QtCore.Signal(str)     # recording | playing | done | idle
        error = QtCore.Signal(str)     # human-readable failure message

    class _MicTest:
        """A self-contained 3s mic test: capture, metre, play back.

        Drives audio_io's capture seam (``open_capture`` — the one owner of
        the open/native-rate-fallback/resample ladder), feeds a QProgressBar
        from captured RMS, then plays the take back through the system default
        output. Only the presentation (metre/playback/signals) lives here.
        Injectable hook points keep the logic testable without a sound card.
        """

        DURATION = 3.0

        def __init__(self, device, meter=None, parent=None, sleep=None,
                     open_stream=None, play=None, signals=None):
            self.device = device
            self.meter = meter
            self._sleep = sleep
            self._open_stream = open_stream
            self._play = play or self._default_play
            self.signals = signals or _MicSignals()
            if meter is not None:
                self.signals.meter.connect(meter.setValue)

        @staticmethod
        def _default_play(audio, samplerate):
            import sounddevice as sd
            sd.play(audio, samplerate)

        def start(self):
            import threading
            t = threading.Thread(target=self._run, daemon=True)
            t.start()

        def _run(self):
            import numpy as np
            from audio_io import Resampler, open_capture
            rate = 16000
            chans = []
            stream = None
            try:
                stream, opened = open_capture(self.device, rate,
                                              open_stream=self._open_stream)
                resampler = (Resampler(opened, rate)
                             if opened != rate else None)
                stream.start()
                self.signals.state.emit("recording")
                frames = int(rate * self.DURATION)
                collected = 0
                while collected < frames:
                    window = 128
                    chunk, status = stream.read(window)
                    if chunk is None or chunk.size == 0:
                        break
                    if resampler is not None:
                        chunk = resampler.process(chunk).astype(np.float32)
                    chans.append(chunk)
                    collected += len(chunk)
                    rms = float(np.sqrt(np.mean(chunk ** 2))) if chunk.size else 0.0
                    pct = min(100.0, (rms / 0.25) * 100.0)
                    self.signals.meter.emit(pct)
                    if self._sleep is not None:
                        self._sleep(window / rate)
                stream.stop()
            except Exception as e:
                self.signals.meter.emit(0.0)
                self.signals.state.emit("idle")
                self.signals.error.emit(str(e))
                return
            finally:
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            audio = np.concatenate(chans).flatten() if chans else np.zeros(0, dtype="float32")
            if audio.size == 0:
                self.signals.state.emit("done")
                return
            self.signals.state.emit("playing")
            self._play(audio, rate)
            import time as _time
            _time.sleep(1.2)  # let the short take finish playing, then done
            self.signals.state.emit("done")


    class _GpuProbeSignals(QtCore.QObject):
        """Thread->GUI signal carrier for the GPU 分析 probe."""

        done = QtCore.Signal(dict)  # gpu_info.probe() snapshot


    class _GpuProbe:
        """Runs gpu_info.probe() on a plain thread and emits the snapshot.

        The probe is injectable (tests substitute a fake snapshot) and never
        raises into the GUI: an unexpected exception becomes an unavailable
        snapshot with the reason in ``error``.
        """

        def __init__(self, probe=None, signals=None):
            self._probe = probe or gpu_info.probe
            self.signals = signals or _GpuProbeSignals()

        def start(self):
            threading.Thread(target=self._run, daemon=True).start()

        def _run(self):
            try:
                snap = self._probe()
            except Exception as e:  # probe() never raises, but stay safe
                snap = gpu_info.empty_snapshot(error=str(e))
            try:
                self.signals.done.emit(snap)
            except RuntimeError:
                pass  # the window was closed before the probe finished


    class _ModelInstallSignals(QtCore.QObject):
        """Thread->GUI signal carrier for model downloads.

        The install runs on a plain ``threading.Thread``; Qt's queued
        connection (the cross-thread default) delivers these to the main loop,
        mirroring :class:`_MicSignals`.
        """

        # PySide6's ``int`` maps to 32-bit C++ int; byte totals > 2 GiB would
        # overflow (wrap negative). ``object`` carries Python ints intact.
        progress = QtCore.Signal(object, object, str)  # done, total, status
        done = QtCore.Signal(dict)               # fully merged cfg
        error = QtCore.Signal(str)               # human-readable failure
        cancelled = QtCore.Signal()              # user aborted a download

    class _ModelInstall:
        """Runs model_manager.install on a background thread.

        Injectable backend / base_dir keep it testable without touching the
        network, matching _MicTest's pattern.
        """

        def __init__(self, cfg, spec, backend, signals=None,
                     base_dir=None, cancel=None):
            self.cfg = cfg
            self.spec = spec
            self.backend = backend
            self.signals = signals or _ModelInstallSignals()
            self.base_dir = base_dir
            self.cancel = cancel if cancel is not None else threading.Event()

        def request_cancel(self):
            self.cancel.set()

        def start(self):
            threading.Thread(target=self._run, daemon=True).start()

        def _emit_deps_progress(self, *_args):
            self.signals.progress.emit(0, 0, "installing_deps")

        def _run(self):
            try:
                runtime_deps.ensure_engine_deps(
                    self.spec,
                    on_stage=self._emit_deps_progress,
                    on_log=self._emit_deps_progress,
                    cancel_event=self.cancel,
                )
            except Exception as e:
                if self.cancel.is_set() or "已取消" in str(e):
                    self.signals.cancelled.emit()
                else:
                    traceback.print_exc(file=sys.stderr)
                    self.signals.error.emit("安裝引擎組件失敗：%s" % e)
                return
            if self.cancel.is_set():
                self.signals.cancelled.emit()
                return
            try:
                cfg = mm.install(self.cfg, self.spec, self.backend,
                                 progress=self.signals.progress.emit,
                                 cancel=self.cancel, base_dir=self.base_dir)
            except Exception as e:
                if self.cancel.is_set():
                    self.signals.cancelled.emit()
                else:
                    traceback.print_exc(file=sys.stderr)
                    self.signals.error.emit(str(e))
            else:
                self.signals.done.emit(cfg)

    class _ModelManagerPage(_CaptionTile):
        """模型庫 tile: search the catalog, install/re-download, and delete models.

        The row/install/uninstall data flow is the historical 模型管理 one
        (``mm.search`` / ``mm.install`` / ``mm.uninstall``, ``_ModelInstall``);
        only the presentation changed: a SearchLineEdit, compact token-styled
        rows with a 1px separator, and a bounded scroll area of its own.
        """

        _STATUS_LABEL = {
            "resolving": "查緊…",
            "downloading": "下載緊…",
            "installing_deps": "安裝引擎組件…",
            "converting": "轉換緊…",
            "storing": "記錄緊…",
        }
        _PROGRESS_LABEL = {
            "resolving": "查緊 repo 資料…",
            "downloading": "下載緊 {pct}%…",
            "installing_deps": "安裝引擎組件…",
            "converting": "轉換緊做 CT2…",
            "storing": "記錄緊去設定…",
        }
        LIST_HEIGHT = 180
        _BAR_MAX = 2**31 - 1

        def __init__(self, win, parent=None):
            super().__init__("模型庫", parent)
            self.win = win
            self.setObjectName("Tile")
            self._backend = model_hub.HuggingFaceHub()
            self._entries = {}
            self.rows = {}
            self.installing = {}
            self._installing_entries = {}
            self._last_progress = {}
            self._gpu_snapshot = None
            self._select_after_install = None
            self._active_install_id = None
            self.setAccessibleName("模型庫")

            # search: qfluentwidgets SearchLineEdit (a QLineEdit subclass, so
            # setText()/text()/textChanged keep working for tests and callers)
            self.search = SearchLineEdit(self)
            self.search.setObjectName("ModelSearch")
            self.search.setAccessibleName("搜尋模型")
            self.search.setPlaceholderText("搜尋：cantonese / 日文 / turbo …")
            self.search.setMinimumHeight(34)
            # qfluentwidgets' inner icon buttons are mouse shortcuts; keep
            # them out of the Tab chain (the field itself is the control).
            for button, label in ((self.search.clearButton, "清除搜尋"),
                                  (self.search.searchButton, "執行搜尋")):
                button.setAccessibleName(label)
                button.setFocusPolicy(QtCore.Qt.NoFocus)
            self.search.textChanged.connect(self.refresh)
            self.body.addWidget(self.search)

            self.hint = _TileLabel(
                "安裝要上網；裝完喺上面「模型選擇」揀返。"
                "首次安裝某款引擎嘅模型時，會自動補裝該引擎組件"
                "（Whisper / SenseVoice / CPU）。", "TileHelper")
            self.hint.setWordWrap(True)
            self.body.addWidget(self.hint)

            # bounded list: its own vertical scroll, never a wall of text
            self.list_frame = QtWidgets.QFrame(self)
            self.list_frame.setObjectName("ModelListFrame")
            self.list_frame.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            frame_lay = QtWidgets.QVBoxLayout(self.list_frame)
            frame_lay.setContentsMargins(1, 1, 1, 1)
            frame_lay.setSpacing(0)
            self.list_scroll = QtWidgets.QScrollArea(self.list_frame)
            self.list_scroll.setObjectName("ModelListScroll")
            self.list_scroll.setWidgetResizable(True)
            self.list_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
            self.list_scroll.setHorizontalScrollBarPolicy(
                QtCore.Qt.ScrollBarAlwaysOff)
            self.list_scroll.setVerticalScrollBarPolicy(
                QtCore.Qt.ScrollBarAsNeeded)
            self.list_scroll.setFixedHeight(self.LIST_HEIGHT)
            self.list_scroll.setFocusPolicy(QtCore.Qt.NoFocus)
            self.list_scroll.viewport().setAutoFillBackground(False)
            self.list_card = QtWidgets.QWidget()
            self.list_card.setObjectName("ModelList")
            self.list_card.setAutoFillBackground(False)
            self.list_layout = QtWidgets.QVBoxLayout(self.list_card)
            self.list_layout.setContentsMargins(8, 4, 4, 4)
            self.list_layout.setSpacing(0)
            self.list_scroll.setWidget(self.list_card)
            frame_lay.addWidget(self.list_scroll)
            self.body.addWidget(self.list_frame)

            # custom repo: quiet, at the bottom of the tile
            self._repo_separator = QtWidgets.QFrame(self)
            self._repo_separator.setObjectName("ModelSeparator")
            self._repo_separator.setFixedHeight(1)
            self.body.addWidget(self._repo_separator)
            repo_row = QtWidgets.QHBoxLayout()
            repo_row.setContentsMargins(0, 0, 0, 0)
            repo_row.setSpacing(8)
            self.repo_input = LineEdit(self)
            self.repo_input.setObjectName("ModelRepoInput")
            self.repo_input.setAccessibleName("自訂 repo 安裝")
            self.repo_input.setPlaceholderText(
                "自訂 repo 安裝（owner/name）…")
            self.repo_input.setClearButtonEnabled(True)
            self.repo_input.clearButton.setAccessibleName("清除自訂 repo 輸入")
            self.repo_input.clearButton.setFocusPolicy(QtCore.Qt.NoFocus)
            self.repo_input.returnPressed.connect(self._install_custom)
            self.repo_button = PushButton("安裝自訂 repo", self)
            self.repo_button.setObjectName("ModelRepoButton")
            self.repo_button.setAccessibleName("安裝自訂 repo")
            self.repo_button.clicked.connect(self._install_custom)
            repo_row.addWidget(self.repo_input, 1)
            repo_row.addWidget(self.repo_button, 0)
            self.body.addLayout(repo_row)

            self.refresh()

        def apply_tokens(self, tokens):
            super().apply_tokens(tokens)
            light = _palette(False, tokens["accent"])
            dark = _palette(True, tokens["accent"])
            for edit in (self.search, self.repo_input):
                setCustomStyleSheet(
                    edit, _model_control_qss(light), _model_control_qss(dark))
            for button in (self.repo_button,):
                setCustomStyleSheet(
                    button, _model_button_qss(light), _model_button_qss(dark))
            for row in self.rows.values():
                for key in ("install_btn", "delete_btn"):
                    setCustomStyleSheet(
                        row[key], _model_button_qss(light),
                        _model_button_qss(dark))

        # ---- catalog rows ----

        def refresh(self):
            while self.list_layout.count():
                item = self.list_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            self.rows = {}
            self._entries = {}
            cfg = self.win.cfg
            query = self.search.text()
            for entry in mm.search(query):
                self._entries[entry["id"]] = entry
                self.rows[entry["id"]] = self._make_row(entry, cfg)
            # Keep installed custom-repo entries visible (marked 未評估).
            q = (query or "").strip().lower()
            for installed in (cfg.get("model") or {}).get("installed") or []:
                if not isinstance(installed, dict):
                    continue
                mid = installed.get("id")
                if not mid or mid in self.rows or mid in mm.CATALOG:
                    continue
                hay = " ".join(str(installed.get(k) or "")
                               for k in ("id", "repo", "label")).lower()
                if q and q not in hay:
                    continue
                entry = dict(installed)
                entry.setdefault("description", installed.get("repo") or mid)
                self._entries[mid] = entry
                self.rows[mid] = self._make_row(entry, cfg)
            # Preserve active downloads across refresh (e.g. GPU probe landing
            # or search changes) so progress bars and 取消 never vanish.
            for entry_id in list(self.installing):
                if entry_id not in self.rows:
                    entry = self._installing_entries.get(entry_id)
                    if entry is None:
                        continue
                    self._insert_synthetic_row(entry, rewire=False)
                self._set_row_state(entry_id, True)
                last = self._last_progress.get(entry_id)
                if last is not None:
                    self._on_progress(entry_id, *last)
            # keep the list top-aligned: the last stretch absorbs spare height
            self.list_layout.addStretch(1)
            # Rows were rebuilt: rewire the window's Tab chain (search → rows
            # → custom repo → footer). During _build the footer does not
            # exist yet; SettingsWindow._build calls _wire_tab_order itself.
            self._rewire_tab_order()

        def _rewire_tab_order(self):
            wire = getattr(self.win, "_wire_tab_order", None)
            if wire is not None and hasattr(self.win, "footer"):
                wire()

        def _make_row(self, entry, cfg):
            container = QtWidgets.QFrame()
            container.setObjectName("ModelRow")
            container.setAccessibleName(entry.get("repo", entry["id"]))
            container.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            lay = QtWidgets.QHBoxLayout(container)
            lay.setContentsMargins(0, 8, 4, 8)
            lay.setSpacing(12)

            text_col = QtWidgets.QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(2)
            name = mr.label_of(entry["id"])
            if not name or name == entry["id"]:
                name = entry["repo"].split("/")[-1]
            title = _ElidedLabel(name, "ModelTitle")
            title.setAccessibleName(name)
            desc = _ElidedLabel(entry.get("description") or entry["repo"],
                                "ModelDescription")
            desc.setAccessibleName(entry.get("description") or entry["repo"])
            text_col.addWidget(title)
            text_col.addWidget(desc)

            bottom = QtWidgets.QHBoxLayout()
            bottom.setContentsMargins(0, 0, 0, 0)
            bottom.setSpacing(8)
            status = _TileLabel("", "ModelStatus")
            status.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                                 QtWidgets.QSizePolicy.Fixed)
            size = _TileLabel(_fmt_size(entry.get("size_bytes")), "ModelSize")
            size.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                               QtWidgets.QSizePolicy.Fixed)
            vram = _TileLabel("", "ModelSize")
            vram.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                               QtWidgets.QSizePolicy.Fixed)
            fit = _TileLabel("", "ModelFit")
            fit.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                              QtWidgets.QSizePolicy.Fixed)
            self._apply_row_vram(entry["id"], {"vram": vram, "fit": fit})
            bar = QtWidgets.QProgressBar()
            bar.setObjectName("ModelProgress")
            bar.setFixedHeight(6)
            bar.setMinimumWidth(70)
            bar.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                              QtWidgets.QSizePolicy.Fixed)
            bar.setTextVisible(False)
            bar.setVisible(False)
            bottom.addWidget(status)
            bottom.addWidget(size)
            bottom.addWidget(vram)
            bottom.addWidget(fit)
            bottom.addWidget(bar, 1)
            bottom.addStretch(0)
            text_col.addLayout(bottom)
            lay.addLayout(text_col, 1)

            install_btn = PushButton("安裝", container)
            install_btn.setObjectName("ModelInstallButton")
            install_btn.setAccessibleName("安裝 %s" % name)
            install_btn.setMinimumWidth(76)
            install_btn.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                                      QtWidgets.QSizePolicy.Fixed)
            delete_btn = PushButton("刪除", container)
            delete_btn.setObjectName("ModelDeleteButton")
            delete_btn.setAccessibleName("刪除 %s" % name)
            delete_btn.setMinimumWidth(76)
            delete_btn.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                                     QtWidgets.QSizePolicy.Fixed)
            install_btn.clicked.connect(
                lambda: self._on_install_btn(entry["id"]))
            delete_btn.clicked.connect(
                lambda: self._delete(entry["id"]))
            lay.addWidget(install_btn, 0, QtCore.Qt.AlignVCenter)
            lay.addWidget(delete_btn, 0, QtCore.Qt.AlignVCenter)

            installed = installed_entry(cfg, entry["id"])
            if installed is not None:
                self._set_status(status, "已安裝", "installed")
                install_btn.setVisible(False)
            else:
                self._set_status(status, "未安裝", "missing")
                delete_btn.setVisible(False)
            tokens = getattr(self.win, "_tokens", None)
            if tokens is not None:
                setCustomStyleSheet(
                    install_btn,
                    _model_button_qss(_palette(False, tokens["accent"])),
                    _model_button_qss(_palette(True, tokens["accent"])))
                setCustomStyleSheet(
                    delete_btn,
                    _model_button_qss(_palette(False, tokens["accent"])),
                    _model_button_qss(_palette(True, tokens["accent"])))
            self.list_layout.addWidget(container)
            return {"container": container, "bar": bar, "status": status,
                    "install_btn": install_btn, "delete_btn": delete_btn,
                    "title": title, "description": desc, "size": size,
                    "vram": vram, "fit": fit, "name": name}

        # ---- GPU 分析: VRAM 需求 + 適合度 ----

        def set_gpu_snapshot(self, snap):
            """Update every row's VRAM requirement + fit badge in place."""
            self._gpu_snapshot = snap
            for model_id, row in self.rows.items():
                self._apply_row_vram(model_id, row)

        def _apply_row_vram(self, model_id, row):
            vram_text, fit_text, fit_state = self._vram_labels(model_id)
            empty_label = "檢查緊" if self._gpu_snapshot is None else "無"
            vram = row["vram"]
            fit = row["fit"]
            vram.setText(vram_text)
            vram.setAccessibleName(
                "VRAM 需求：%s" % (vram_text or empty_label))
            fit.setText(fit_text)
            if fit.property("state") != fit_state:
                fit.setProperty("state", fit_state)
                _repolish(fit)
            fit.setAccessibleName(
                "VRAM 適合度：%s" % (fit_text or empty_label))
            fit.setVisible(bool(fit_text))

        def _vram_labels(self, model_id):
            """(requirement text, fit text, fit state) for one catalog row."""
            snap = self._gpu_snapshot
            if not snap:
                return "", "", "unassessed"
            requested, supported = _gpu_compute_args(self.win.cfg, snap)
            req = model_fit.requirement(model_id, requested, supported)
            if req is None:
                if (model_id in mm.CATALOG and not snap.get("cuda_usable")
                        and not supported):
                    return "VRAM 未評估", "", "unassessed"
                return "VRAM 未評估", "未評估", "unassessed"
            text = "最低 %s · 建議 %s（估算）" % (
                _fmt_gb(req["min_mib"]), _fmt_gb(req["rec_mib"]))
            total = snap.get("total_mib")
            if not snap.get("cuda_usable") or total is None:
                return text, "", "unassessed"
            level = model_fit.fit_level(
                total, req["min_mib"], req["rec_mib"])
            return text, _FIT_LABELS.get(level, level), level

        @staticmethod
        def _set_status(label, text, state):
            """Set the status chip text + theme state (installed/missing/busy).

            Colour comes only from QLabel#ModelStatus[state=...] in
            _tile_stylesheet — never a per-widget hex stylesheet.
            """
            label.setText(text)
            if label.property("state") != state:
                label.setProperty("state", state)
                _repolish(label)

        # ---- install ----

        def _spec(self, entry):
            return {k: entry.get(k) for k in (
                "id", "engine", "repo", "convert", "languages", "size_bytes")}

        def _notify_install_busy(self):
            InfoBar.info("仲有下載進行緊", "等佢完咗先開另一個。",
                         parent=self, position=InfoBarPosition.TOP,
                         duration=3000)

        def _insert_synthetic_row(self, entry, rewire=True):
            row = self._make_row(entry, self.win.cfg)
            self.rows[entry["id"]] = row
            self._entries[entry["id"]] = entry
            self.list_layout.insertWidget(0, row["container"])
            if rewire:
                self._rewire_tab_order()

        def _install_entry(self, entry, synthetic=False):
            if self.installing:
                self._notify_install_busy()
                return
            if (is_installed(self.win.cfg, entry["id"]) and
                    os.path.isdir(entry.get("source_dir") or "")):
                InfoBar.warning("已經裝咗", "「%s」喺度喇, 唔使再裝。"
                                % entry["repo"], parent=self,
                                position=InfoBarPosition.TOP, duration=3000)
                return
            worker = _ModelInstall(self.win.cfg, self._spec(entry),
                                   self._backend)
            self.installing[entry["id"]] = worker
            self._installing_entries[entry["id"]] = entry
            self._active_install_id = entry["id"]
            if synthetic:
                self._insert_synthetic_row(entry)
            self._set_row_state(entry["id"], True)
            worker.signals.progress.connect(
                lambda done, total, status, rid=entry["id"]:
                self._on_progress(rid, done, total, status))
            worker.signals.done.connect(self._on_install_done)
            worker.signals.error.connect(self._on_install_error)
            worker.signals.cancelled.connect(self._on_install_cancelled)
            worker.start()

        def _on_install_btn(self, entry_id):
            worker = self.installing.get(entry_id)
            if worker is not None:
                worker.request_cancel()
                return
            entry = self._entries.get(entry_id)
            if entry is not None:
                self._install_entry(entry)

        def _set_row_state(self, entry_id, installing):
            row = self.rows.get(entry_id)
            if row is None:
                return
            row["install_btn"].setText("取消" if installing else "安裝")
            row["install_btn"].setAccessibleName(
                ("取消 %s 下載" if installing else "安裝 %s") % row["name"])
            row["install_btn"].setEnabled(True)
            row["bar"].setVisible(installing)
            if installing:
                row["install_btn"].setObjectName("ModelCancelButton")
                row["install_btn"].setVisible(True)
                row["delete_btn"].setVisible(False)
                _repolish(row["install_btn"])
                self._set_status(row["status"], "下載緊…", "busy")
            else:
                row["install_btn"].setObjectName("ModelInstallButton")
                _repolish(row["install_btn"])
                row["bar"].setRange(0, 1)
                row["bar"].setValue(0)
                installed = installed_entry(self.win.cfg, entry_id)
                if installed is not None:
                    self._set_status(row["status"], "已安裝", "installed")
                    row["install_btn"].setVisible(False)
                    row["delete_btn"].setVisible(True)
                else:
                    self._set_status(row["status"], "未安裝", "missing")
                    row["install_btn"].setVisible(True)
                    row["delete_btn"].setVisible(False)

        def _on_progress(self, entry_id, done, total, status):
            self._last_progress[entry_id] = (done, total, status)
            row = self.rows.get(entry_id)
            if row is None:
                return
            bar = row["bar"]
            if status != "downloading":
                # Stage-only statuses (resolving / installing_deps /
                # converting / storing): indeterminate, never a percentage.
                bar.setRange(0, 0)
                bar.setValue(0)
                label = (self._PROGRESS_LABEL.get(status)
                         or self._STATUS_LABEL.get(status, "下載緊…"))
                self._set_status(row["status"], label, "busy")
                return
            try:
                total = int(total) if total is not None else 0
            except (TypeError, ValueError):
                total = 0
            try:
                done = int(done) if done is not None else 0
            except (TypeError, ValueError):
                done = 0
            if total <= 0:
                # Unknown (or corrupt/overflowed) total: never divide by 1.
                bar.setRange(0, 0)
                bar.setValue(0)
                self._set_status(
                    row["status"], self._STATUS_LABEL["downloading"], "busy")
                return
            done = max(0, min(total, done))
            pct = max(0, min(100, int(100 * done / total)))
            if total <= self._BAR_MAX:
                bar.setRange(0, total)
                bar.setValue(done)
            else:
                # QProgressBar's range is 32-bit; scale huge byte totals to %.
                bar.setRange(0, 100)
                bar.setValue(pct)
            self._set_status(
                row["status"],
                self._PROGRESS_LABEL["downloading"].format(pct=pct),
                "busy")

        def _clear_install_state(self):
            self.installing.clear()
            self._installing_entries.clear()
            self._last_progress.clear()
            self._select_after_install = None
            self._active_install_id = None

        def _sync_model_page(self):
            page = getattr(self.win, "model_page", None)
            if page is None:
                return
            page.fill_model_options()
            page.gpu_tile.refresh_apply_button()

        def _reprobe_gpu(self):
            if hasattr(self.win, "start_gpu_probe"):
                self.win.start_gpu_probe()
                return
            page = getattr(self.win, "model_page", None)
            if page is not None and hasattr(page, "start_gpu_probe"):
                page.start_gpu_probe()

        def _on_install_done(self, cfg):
            hook = getattr(self.win, "_on_model_installed_hook", None)
            installed_id = self._active_install_id
            if callable(hook) and installed_id is None:
                # Hosts (or tests) that hand _on_install_done a finished cfg
                # without going through _install_entry still get the id.
                before = {e.get("id") for e in
                          (self.win.cfg.get("model") or {}).get("installed") or []
                          if isinstance(e, dict)}
                new_ids = [e.get("id") for e in
                           (cfg.get("model") or {}).get("installed") or []
                           if isinstance(e, dict)
                           and e.get("id") not in before]
                if len(new_ids) == 1:
                    installed_id = new_ids[0]
            self.win.apply_cfg(cfg)
            pending = self._select_after_install
            self._clear_install_state()
            self.refresh()
            self._sync_model_page()
            if pending:
                page = getattr(self.win, "model_page", None)
                if page is not None:
                    preset = mr.preset_for_catalog(pending, self.win.cfg)
                    if preset is not None:
                        page.select_preset(preset)
            if callable(hook):
                hook(installed_id)
                InfoBar.success("安裝完成", "模型已下載並設為目前模型。",
                                parent=self, position=InfoBarPosition.TOP)
            else:
                InfoBar.success("安裝完成", "去「模型」嗰頁就可以揀。",
                                parent=self, position=InfoBarPosition.TOP)
            self._reprobe_gpu()

        def _on_install_error(self, msg):
            self._clear_install_state()
            self.refresh()
            InfoBar.error("安裝失敗", msg, parent=self,
                          position=InfoBarPosition.TOP)
            self._reprobe_gpu()

        def _on_install_cancelled(self):
            self._clear_install_state()
            self.refresh()
            InfoBar.info("已取消下載", "", parent=self,
                         position=InfoBarPosition.TOP)

        def install_and_select(self, entry):
            """模型建議的「安裝並使用」: existing install flow, then select.

            After the install lands the model page rebuilds its dropdown and
            selects the new model — still unsaved; the footer 儲存變更 commits.
            """
            model_id = entry["id"]
            if self.installing:
                self._notify_install_busy()
                return
            installed = installed_entry(self.win.cfg, model_id)
            if installed is not None and os.path.isdir(
                    installed.get("source_dir") or ""):
                # already on disk: rebuild the (possibly stale) options and
                # select it instead of installing again
                self._sync_model_page()
                page = getattr(self.win, "model_page", None)
                if page is not None:
                    preset = mr.preset_for_catalog(model_id, self.win.cfg)
                    if preset is not None:
                        page.select_preset(preset)
                return
            self._select_after_install = model_id
            self._install_entry(entry)

        def _install_custom(self):
            repo = self.repo_input.text().strip()
            if not repo:
                return
            try:
                spec = mm.spec_from_repo(repo)
            except RuntimeError as e:
                InfoBar.error("安裝失敗", str(e), parent=self,
                              position=InfoBarPosition.TOP)
                return
            entry = dict(spec)
            entry["source_dir"] = ""
            entry["description"] = spec["repo"]
            self._install_entry(entry, synthetic=True)

        # ---- delete ----

        def _delete(self, entry_id):
            cfg = self.win.cfg
            reason = mm.can_uninstall(cfg, entry_id)
            if reason:
                InfoBar.warning("刪唔到", reason, parent=self,
                                position=InfoBarPosition.TOP)
                return
            entry = installed_entry(cfg, entry_id)
            size = (entry or {}).get("size_bytes") or 0
            if size > 500_000_000:
                gb = size / 1e9
                ans = QtWidgets.QMessageBox.question(
                    self, "確認刪除",
                    "「%s」約 %.1f GB, 刪咗要重新下載先有用。真係刪？"
                    % (entry_id, gb))
                if ans != QtWidgets.QMessageBox.StandardButton.Yes:
                    return
            try:
                new_cfg = mm.uninstall(cfg, entry_id)
            except RuntimeError as e:
                InfoBar.error("刪除失敗", str(e), parent=self,
                              position=InfoBarPosition.TOP)
                return
            self.win.apply_cfg(new_cfg)
            self.refresh()
            self._sync_model_page()
            InfoBar.success("已刪除", "「%s」移除咗。"
                            % entry_id, parent=self,
                            position=InfoBarPosition.TOP)

    class OnboardingWizard(QtWidgets.QWidget):
        """First-run 4-step setup wizard (ADR-0009).

        Reuses the control-centre vocabulary: ``_palette`` tokens,
        ``_ModelManagerPage``, ``HotkeyCapture``, ``_MicTest`` and
        ``autostart``. Every way out (skip, close button, finish) persists
        ``general.onboarding_completed = True`` while keeping whatever the
        user already saved.
        """

        TOTAL_STEPS = 4
        GATE_TEXT = "請先下載至少一個模型，或按『稍後再設定』略過"

        def __init__(self, cfg_path, on_model_installed=None,
                     on_complete=None, parent=None):
            super().__init__(parent)
            self.setObjectName("OnboardingWizard")
            self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            self.cfg_path = cfg_path
            self._store = config_store.for_path(cfg_path)
            self.cfg = self._store.get()
            self._on_model_installed = on_model_installed
            self._on_complete = on_complete
            self._finished = False
            self._last_warmed_id = None
            self._gpu_snapshot = None
            self._gpu_probing = False
            self._gpu_probe = None
            self._mic_process = None

            theme = ui_theme(self.cfg)
            accent = ui_accent(self.cfg)
            dark = _theme_dark_flag(theme)
            if dark is None:
                dark = isDarkTheme()
            self._tokens = _palette(dark, accent)

            self._apply_theme_policy()
            self.setWindowTitle("WhisperTrad 新手導覽")
            self.setWindowIcon(_app_window_icon())
            self.setMinimumSize(780, 560)
            self.resize(860, 640)
            self._build()
            self._apply_shell_style()
            self.set_step(0)
            self._refresh_model_gate()
            self.start_gpu_probe()

        # ---- theme + chrome -------------------------------------------------

        def _apply_theme_policy(self, theme=None, accent=None):
            if theme is None:
                theme = ui_theme(self.cfg)
            if accent is None:
                accent = ui_accent(self.cfg)
            setTheme(_fluent_theme(theme))
            setThemeColor(accent)
            if hasattr(self, "step_stack"):
                self._apply_shell_style(theme, accent)

        def _apply_shell_style(self, theme=None, accent=None):
            if theme is None:
                theme = ui_theme(self.cfg)
            if accent is None:
                accent = ui_accent(self.cfg)
            dark = _theme_dark_flag(theme)
            if dark is None:
                dark = isDarkTheme()
            p = _palette(dark, accent)
            self._tokens = p
            self.setStyleSheet(
                _onboarding_stylesheet(p) + _tile_stylesheet(p))
            for tile in self.findChildren(_Tile):
                tile.apply_tokens(p)
            if hasattr(self, "models_page"):
                self.models_page.apply_tokens(p)
            if hasattr(self, "trial_input"):
                setCustomStyleSheet(
                    self.trial_input,
                    _onboarding_trial_qss(_palette(False, accent)),
                    _onboarding_trial_qss(_palette(True, accent)))

        def showEvent(self, event):
            _apply_native_window_icon(self)
            super().showEvent(event)

        # ---- build ----------------------------------------------------------

        def _build(self):
            root = QtWidgets.QVBoxLayout(self)
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(0)

            self.top_bar = QtWidgets.QFrame(self)
            self.top_bar.setObjectName("OnboardingTopBar")
            top = QtWidgets.QHBoxLayout(self.top_bar)
            top.setContentsMargins(36, 16, 36, 16)
            top.setSpacing(8)
            self.brand_label = QtWidgets.QLabel(
                "WhisperTrad 新手導覽", self.top_bar)
            self.brand_label.setObjectName("BrandLabel")
            top.addWidget(self.brand_label)
            top.addStretch(1)
            self.step_label = QtWidgets.QLabel("步驟 1 / 4", self.top_bar)
            self.step_label.setObjectName("StepLabel")
            self.step_label.setAccessibleName("導覽步驟進度")
            top.addWidget(self.step_label, 0,
                          QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            root.addWidget(self.top_bar)

            self.step_stack = QtWidgets.QStackedWidget(self)
            self.step_stack.setObjectName("StepStack")
            self.step_stack.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                          QtWidgets.QSizePolicy.Expanding)
            self.step_pages = [
                self._build_welcome_step(),
                self._build_model_step(),
                self._build_hotkey_mic_step(),
                self._build_tutorial_step(),
            ]
            for page in self.step_pages:
                self.step_stack.addWidget(page)
            root.addWidget(self.step_stack, 1)

            self.footer = QtWidgets.QFrame(self)
            self.footer.setObjectName("FooterBar")
            foot = QtWidgets.QHBoxLayout(self.footer)
            foot.setContentsMargins(36, 12, 36, 12)
            foot.setSpacing(12)
            self.skip_button = _FocusPushButton(
                "稍後再設定（略過導覽）", self.footer)
            self.skip_button.setObjectName("SkipButton")
            self.skip_button.setAccessibleName("稍後再設定（略過導覽）")
            self.skip_button.clicked.connect(self.skip)
            foot.addWidget(self.skip_button)
            foot.addStretch(1)
            self.back_button = _FocusPushButton("← 上一步", self.footer)
            self.back_button.setObjectName("BackButton")
            self.back_button.setAccessibleName("上一步")
            self.back_button.clicked.connect(self.prev_step)
            foot.addWidget(self.back_button)
            self.next_button = _FocusPrimaryPushButton(
                "開始設定 →", self.footer)
            self.next_button.setObjectName("NextButton")
            self.next_button.setAccessibleName("下一步")
            self.next_button.clicked.connect(self.next_step)
            foot.addWidget(self.next_button)
            root.addWidget(self.footer)

            self.hotkey.comboChanged.connect(self._refresh_tutorial)

        def _build_welcome_step(self):
            page = _TabPage(self)
            col = page.column
            col.addWidget(_PageHeader(
                "歡迎使用 WhisperTrad",
                "免安裝版冇預載模型，會喺下一步帶你下載模型同設快捷鍵。",
                page))
            intro = _TileLabel(
                "WhisperTrad 免安裝版冇預載模型，會喺下一步帶你下載模型"
                "同設定聽寫快捷鍵。",
                "OnboardingIntro", page)
            intro.setWordWrap(True)
            col.addWidget(intro)
            reminder = _TileLabel(
                "提醒：請將整個 WhisperTrad 資料夾放喺可寫目錄"
                "（例如「文件」或桌面），唔好放喺 Program Files。",
                "OnboardingNote", page)
            reminder.setWordWrap(True)
            col.addWidget(reminder)

            gpu_card = _CaptionTile("環境檢查", page)
            gpu_card.setAccessibleName("GPU 狀態")
            self.gpu_status_label = _TileLabel(
                "檢查緊 GPU…", "TileValueCompact")
            self.gpu_status_label.setWordWrap(True)
            self.gpu_status_label.setAccessibleName("GPU 狀態")
            gpu_card.body.addWidget(self.gpu_status_label)
            col.addWidget(gpu_card)
            col.addStretch(1)
            return page

        def _build_model_step(self):
            page = _TabPage(self)
            col = page.column
            col.addWidget(_PageHeader(
                "下載模型",
                "揀一個適合你電腦嘅模型下載；裝完會自動設為目前模型。"
                "首次安裝某款引擎嘅模型時，會自動補裝該引擎組件"
                "（Whisper / SenseVoice / CPU）。",
                page))
            self.recommendation_label = _TileLabel(
                "檢查緊 GPU 建議…", "OnboardingRecommendation")
            self.recommendation_label.setWordWrap(True)
            self.recommendation_label.setAccessibleName("GPU 建議")
            col.addWidget(self.recommendation_label)
            self.models_page = _ModelManagerPage(self)
            col.addWidget(self.models_page)
            self.model_gate_hint = _TileLabel(
                self.GATE_TEXT, "OnboardingGate")
            self.model_gate_hint.setWordWrap(True)
            self.model_gate_hint.setAccessibleName("下載模型提示")
            col.addWidget(self.model_gate_hint)
            col.addStretch(1)
            return page

        def _build_hotkey_mic_step(self):
            page = _TabPage(self)
            col = page.column
            col.addWidget(_PageHeader(
                "設定快捷鍵同麥克風",
                "揀用邊個麥克風收音，再試下錄音；撳「下一步」時會即刻儲存。",
                page))
            self.tile_grid = _TileGrid(page)

            self.hotkey = HotkeyCapture()
            self.hotkey.set_combo(self.cfg["hotkey"])
            self.hotkey_tile = _SettingTile(
                "聽寫熱鍵",
                helper="撳一下開始，再撳新嘅組合鍵；預設係 Ctrl + Win。",
                value_widget=self.hotkey, parent=self.tile_grid)
            self.hotkey_tile.add_action("更改 →", self.hotkey.start_capture)
            self.hotkey_tile.action_button.setAccessibleName("更改聽寫熱鍵")

            options = [("預設麥克風" if name == "default" else name, name)
                       for name in _unique_device_names()]
            self.device_tile = _ChoiceTile(
                "錄音裝置", "揀用邊個麥克風收音。",
                options, self.cfg["recording"]["device"],
                text_is_data=True, parent=self.tile_grid)
            self.device = self.device_tile.choice
            self.device_combo = self.device
            self.device_tile.setAccessibleName("錄音裝置")
            self.device_tile.action_button.setAccessibleName("更改錄音裝置")

            self.meter = QtWidgets.QProgressBar()
            self.meter.setObjectName("MicMeter")
            self.meter.setRange(0, 100)
            self.meter.setValue(0)
            self.meter.setTextVisible(False)
            self.meter.setFixedHeight(10)
            self.meter.setAccessibleName("試咪音量")
            self.test_mic_button = _FocusPrimaryPushButton("試咪")
            self.test_mic_button.setObjectName("MicTestButton")
            self.test_mic_button.setAccessibleName("試咪")
            self.test_mic_button.clicked.connect(self.test_mic)
            self.test_status = _TileLabel("", "MicTestStatus")
            self.test_status.setWordWrap(True)
            self.test_status.setAccessibleName("試咪狀態")
            self.mic_tile = _SettingTile(
                "試咪", helper="錄 3 秒，即時睇音量，再播返出嚟。",
                value_widget=self.test_mic_button, parent=self.tile_grid)
            body = self.mic_tile.body
            before_helper = body.indexOf(self.mic_tile.helper_label)
            body.insertWidget(before_helper, self.meter)
            body.insertWidget(before_helper + 1, self.test_status)

            self.tile_grid.add_tile(self.hotkey_tile, 0, 0)
            self.tile_grid.add_tile(self.device_tile, 0, 1)
            self.tile_grid.add_tile(self.mic_tile, 1, 0, col_span=2)
            col.addWidget(self.tile_grid)
            col.addStretch(1)
            self._test_state("idle")
            return page

        def _build_tutorial_step(self):
            page = _TabPage(self)
            col = page.column
            col.addWidget(_PageHeader(
                "操作教學", "記住呢三招，之後就可以隨時用語音輸入。", page))

            tutorial_tile = _CaptionTile("點樣用", page)
            tutorial_tile.setAccessibleName("操作教學")
            self.tutorial_label = _TileLabel("", "OnboardingTutorial")
            self.tutorial_label.setWordWrap(True)
            self.tutorial_label.setAccessibleName("操作教學")
            tutorial_tile.body.addWidget(self.tutorial_label)
            col.addWidget(tutorial_tile)

            trial_tile = _CaptionTile("喺度試講（可選）", page)
            trial_tile.setAccessibleName("喺度試講")
            self.trial_input = LineEdit(trial_tile)
            self.trial_input.setObjectName("TrialInput")
            self.trial_input.setAccessibleName("喺度試講")
            self.trial_input.setPlaceholderText(
                "撳入嚟，再按住熱鍵講嘢，放開就會貼上…")
            self.trial_input.setMinimumHeight(36)
            self.trial_input.setFocusPolicy(QtCore.Qt.StrongFocus)
            trial_tile.body.addWidget(self.trial_input)
            self.trial_hint = _TileLabel("", "OnboardingTrialHint")
            self.trial_hint.setWordWrap(True)
            self.trial_hint.setAccessibleName("試講提示")
            trial_tile.body.addWidget(self.trial_hint)
            col.addWidget(trial_tile)

            self.autostart_switch = _FocusSwitch()
            self.autostart_switch.setOnText("開")
            self.autostart_switch.setOffText("關")
            self.autostart_switch.setAccessibleName("開機自啟動")
            self.autostart_switch.setChecked(start_at_login(self.cfg))
            self.autostart_tile = _SettingTile(
                "開機自啟動",
                "開" if self.autostart_switch.isChecked() else "關",
                "登入 Windows 時自動開 WhisperTrad。",
                trailing=self.autostart_switch, parent=page)
            self.autostart_switch.checkedChanged.connect(
                self._refresh_autostart)
            col.addWidget(self.autostart_tile)
            col.addStretch(1)
            return page

        # ---- step navigation / footer --------------------------------------

        def set_step(self, index):
            if not 0 <= index < self.step_stack.count():
                raise ValueError("invalid onboarding step: %r" % (index,))
            self.step_stack.setCurrentIndex(index)
            self._update_footer()
            if index == 1:
                self._refresh_model_gate()
            elif index == 3:
                self._refresh_tutorial()

        def next_step(self):
            step = self.step_stack.currentIndex()
            if step == 0:
                self.set_step(1)
            elif step == 1:
                if not mr.has_local_model(self.cfg):
                    self._refresh_model_gate()
                    return
                self.set_step(2)
            elif step == 2:
                self._persist_step2_settings()
                self.set_step(3)
            elif step == 3:
                self.finish()

        def prev_step(self):
            step = self.step_stack.currentIndex()
            if step > 0:
                self.set_step(step - 1)

        def _update_footer(self):
            if not hasattr(self, "step_stack"):
                return
            step = self.step_stack.currentIndex()
            self.step_label.setText(
                "步驟 %d / %d" % (step + 1, self.TOTAL_STEPS))
            self.skip_button.setVisible(step != 3)
            self.back_button.setVisible(step != 0)
            self.back_button.setEnabled(step != 0)
            if step == 0:
                self.next_button.setText("開始設定 →")
                self.next_button.setEnabled(True)
            elif step == 1:
                self.next_button.setText("下一步 →")
                self.next_button.setEnabled(mr.has_local_model(self.cfg))
            elif step == 2:
                self.next_button.setText("下一步 →")
                self.next_button.setEnabled(True)
            else:
                self.next_button.setText("完成")
                self.next_button.setEnabled(True)

        def _refresh_model_gate(self):
            has_model = mr.has_local_model(self.cfg)
            if hasattr(self, "model_gate_hint"):
                if has_model:
                    self.model_gate_hint.setText("")
                    self.model_gate_hint.setVisible(False)
                else:
                    self.model_gate_hint.setText(self.GATE_TEXT)
                    self.model_gate_hint.setVisible(True)
            if hasattr(self, "next_button"):
                self._update_footer()

        # ---- step 0: GPU probe ---------------------------------------------

        def start_gpu_probe(self):
            if self._gpu_probing:
                return
            self._gpu_probing = True
            self.gpu_status_label.setText("檢查緊 GPU…")
            probe = _GpuProbe()
            probe.signals.done.connect(self._on_gpu_snapshot)
            self._gpu_probe = probe
            probe.start()

        def _on_gpu_snapshot(self, snap):
            self._gpu_probing = False
            self._gpu_snapshot = snap or {}
            self._render_gpu_status()
            if hasattr(self, "models_page"):
                self.models_page.set_gpu_snapshot(self._gpu_snapshot)
            self._refresh_recommendation()

        def _render_gpu_status(self):
            snap = self._gpu_snapshot
            if not snap:
                self.gpu_status_label.setText("檢查緊 GPU…")
                return
            ok = bool(snap.get("ok"))
            total = snap.get("total_mib")
            free = snap.get("free_mib")
            if ok:
                lines = [snap.get("name") or "GPU",
                         "%s 總 · %s 可用" % (_fmt_gb(total), _fmt_gb(free))]
            else:
                lines = ["分析唔到 GPU"]
                if snap.get("error"):
                    lines.append(str(snap.get("error")))
            if snap.get("cuda_usable"):
                lines.append("CUDA 可用")
            else:
                lines.append("CUDA 用唔到：%s"
                             % (snap.get("cuda_reason") or "原因不明"))
            self.gpu_status_label.setText("\n".join(lines))

        def _refresh_recommendation(self):
            if not hasattr(self, "recommendation_label"):
                return
            snap = self._gpu_snapshot
            if not snap:
                self.recommendation_label.setText("檢查緊 GPU 建議…")
                return
            total = snap.get("total_mib")
            if not snap.get("ok") or not snap.get("cuda_usable") \
                    or total is None:
                self.recommendation_label.setText(
                    "GPU 建議：未有足夠資料（CUDA 用唔到或讀唔到 VRAM）")
                return
            requested, supported = _gpu_compute_args(self.cfg, snap)
            lang = self.cfg.get("language", "auto")
            if lang == "auto":
                lang = "yue"
            rec = model_fit.recommend(lang, total, requested, supported)
            if rec is None:
                self.recommendation_label.setText(
                    "GPU 建議：冇建議模型夠位")
                return
            self.recommendation_label.setText(
                "GPU 建議：%s（%s · 最低 %s · 建議 %s）" % (
                    mr.label_of(rec["model_id"]),
                    _FIT_LABELS.get(rec["level"], rec["level"]),
                    _fmt_gb(rec["min_mib"]), _fmt_gb(rec["rec_mib"])))

        # ---- step 1: model install hook / gate -----------------------------

        def apply_cfg(self, cfg):
            """Host adapter: persist a worker-mutated cfg and re-gate."""
            self._store.replace(cfg)
            self.cfg = cfg
            self._refresh_model_gate()

        def _on_model_installed_hook(self, installed_id):
            if not installed_id:
                return
            cfg = self._store.get()
            preset = mr.preset_for_catalog(installed_id, cfg)
            if preset is None:
                preset = mr.INSTALLED_PREFIX + installed_id
            cfg["model"]["preset"] = preset
            cfg["model"]["backend"] = (
                mr.engine_of(preset, cfg)
                or cfg["model"].get("backend"))
            self._store.replace(cfg)
            self.cfg = self._store.get()
            self._refresh_model_gate()
            self._refresh_tutorial()
            if (self._on_model_installed is not None
                    and self._last_warmed_id != installed_id):
                self._last_warmed_id = installed_id
                self._on_model_installed()

        # ---- step 2: hotkey + mic ------------------------------------------

        def _persist_step2_settings(self):
            cfg = self._store.get()
            cfg["hotkey"] = self.hotkey.combo()
            cfg["recording"]["device"] = self.device.currentText()
            self._store.replace(cfg)
            self.cfg = cfg
            self._refresh_tutorial()

        def _test_state(self, state):
            """Drive the mic-test indicator: idle | recording | playing | done."""
            if state == "idle":
                self.test_mic_button.setText("試咪")
                self.test_mic_button.setEnabled(True)
                self.test_status.setText(
                    "閒置 ── 㩒一下「試咪」，錄 3 秒再播返出嚟")
            elif state == "recording":
                self.test_mic_button.setText("錄緊…")
                self.test_mic_button.setEnabled(False)
                self.test_status.setText(
                    "● 錄緊「%s」── 講啲嘢，睇下個音量表"
                    % (self.device.displayText() or "預設麥克風"))
                self.meter.setValue(0)
            elif state == "playing":
                self.test_mic_button.setText("播緊…")
                self.test_mic_button.setEnabled(False)
                self.test_status.setText("▶ 播緊 ── 聽下有冇聲")
            elif state == "done":
                self.test_mic_button.setText("試咪")
                self.test_mic_button.setEnabled(True)
                self.test_status.setText("✔ 完成 ── 想再試就㩒多次")
            else:
                return
            self.test_status.setProperty("tone", state)
            _repolish(self.test_status)

        def test_mic(self):
            """Record ~3s through the selected device; live metre; play back."""
            try:
                self._test_state("recording")
                process = _MicTest(
                    self.device.currentText(), self.meter, parent=self)
                process.signals.state.connect(self._test_state)
                process.signals.error.connect(self._mic_test_error)
                self._mic_process = process
                process.start()
            except Exception as e:
                InfoBar.error(
                    "試咪失敗", repr(e), parent=self,
                    position=InfoBarPosition.TOP)

        def _mic_test_error(self, msg):
            self._test_state("idle")
            InfoBar.error(
                "試咪失敗", msg, parent=self,
                position=InfoBarPosition.TOP)

        # ---- step 3: tutorial + autostart ----------------------------------

        def _hotkey_text(self):
            if getattr(self.hotkey, "_capturing", False):
                return " + ".join(self.hotkey.parts())
            return self.hotkey.display_text()

        def _refresh_tutorial(self, *_args):
            if not hasattr(self, "tutorial_label"):
                return
            hk = self._hotkey_text()
            self.tutorial_label.setText(
                "1. 按住 %s 講嘢 → 放開自動貼上\n"
                "2. 雙擊 %s 鎖定模式（免按住，再撳停止）\n"
                "3. 右下角系統匣（Tray）可開「設定」、暫停錄音、"
                "睇 Debug Log、退出" % (hk, hk))
            if not mr.has_local_model(self.cfg):
                self.trial_hint.setText(
                    "暫時未下載模型：你可以返上一步下載模型先試講，"
                    "或者直接撳「完成」稍後再設定。")
            else:
                self.trial_hint.setText(
                    "撳入上面文字框，再按住 %s 講嘢，放開就會自動貼上。"
                    % hk)

        def _refresh_autostart(self, *_args):
            if hasattr(self, "autostart_tile"):
                self.autostart_tile.set_value(
                    "開" if self.autostart_switch.isChecked() else "關")

        # ---- finish / skip / close -----------------------------------------

        def _mark_onboarding_completed(self):
            cfg = self._store.get()
            if not onboarding_completed(cfg):
                cfg["general"]["onboarding_completed"] = True
                self._store.replace(cfg)
            self.cfg = cfg

        def skip(self):
            if not self._finished:
                self._finished = True
                self._mark_onboarding_completed()
            self.close()

        def finish(self):
            if self._finished:
                return
            self._finished = True
            cfg = self._store.get()
            enabled = self.autostart_switch.isChecked()
            cfg["general"]["start_at_login"] = enabled
            cfg["general"]["onboarding_completed"] = True
            self._store.replace(cfg)
            self.cfg = cfg
            try:
                autostart.apply_intent(enabled=enabled, sync_task=True)
            except Exception as e:
                InfoBar.error(
                    "開機自啟動設定唔到",
                    "設定已儲存，但登入自動開機未能套用：%s" % e,
                    parent=self, position=InfoBarPosition.TOP)
            if self._on_complete is not None:
                self._on_complete()
            self.close()

        def closeEvent(self, event):
            if not self._finished:
                self._mark_onboarding_completed()
                self._finished = True
            event.accept()

    class LogViewerWindow(QtWidgets.QWidget):
        """Read-only live tail of the debug log (app.log).

        Loads the whole history on open, then a QTimer polls the file and
        appends new lines. Auto-scrolls to the newest line unless the user
        scrolls up (a 跟到尾 checkbox tracks that). Has a Copy button.
        """

        POLL_MS = 500

        def __init__(self, log_path, parent=None):
            super().__init__(parent)
            self.setWindowTitle("WhisperTrad Debug Log")
            self.setWindowIcon(_app_window_icon())
            self.resize(760, 480)
            self._tailer = LogTailer(log_path)
            self._follow = True

            self.text = QtWidgets.QPlainTextEdit(self)
            self.text.setReadOnly(True)
            self.text.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)

            self.copy_button = QtWidgets.QPushButton("Copy", self)
            self.copy_button.clicked.connect(self.text.copy)

            self.follow_check = QtWidgets.QCheckBox("跟到尾", self)
            self.follow_check.setChecked(True)
            self.follow_check.toggled.connect(self._set_follow)
            self.text.verticalScrollBar().valueChanged.connect(self._on_scrolled)

            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.follow_check)
            row.addStretch(1)
            row.addWidget(self.copy_button)

            lay = QtWidgets.QVBoxLayout(self)
            lay.addLayout(row)
            lay.addWidget(self.text, 1)

            self._timer = QtCore.QTimer(self)
            self._timer.timeout.connect(self._refresh)
            self._timer.start(self.POLL_MS)
            self._refresh()

        def showEvent(self, event):
            _apply_native_window_icon(self)
            super().showEvent(event)

        def _set_follow(self, checked):
            self._follow = checked

        def _on_scrolled(self, value):
            # user scrolled up -> stop forcing the tail; scrolling back to the
            # bottom re-enables it (matching the checkbox).
            sb = self.text.verticalScrollBar()
            at_bottom = value >= sb.maximum() - 1
            if at_bottom:
                self.follow_check.setChecked(True)
            else:
                self._follow = False
                self.follow_check.setChecked(False)

        def _refresh(self):
            new = self._tailer.read_new()
            if not new:
                return
            sb = self.text.verticalScrollBar()
            at_bottom = sb.value() >= sb.maximum() - 1
            self.text.appendPlainText(new.rstrip("\n"))
            if self._follow or (at_bottom and self.follow_check.isChecked()):
                sb.setValue(sb.maximum())


def _fmt_size(n):
    if not n:
        return ""
    if n >= 1e9:
        return "%.1f GB" % (n / 1e9)
    if n >= 1e6:
        return "%.0f MB" % (n / 1e6)
    return "%.0f KB" % (n / 1e3)


_FIT_LABELS = {
    "good": "夠",
    "tight": "勉強",
    "low": "唔夠",
    "unassessed": "未評估",
}


def _fmt_gb(mib):
    """VRAM in GB (1 decimal) from MiB, for the GPU 分析 labels."""
    if mib is None:
        return "—"
    return "%.1f GB" % (float(mib) / 1024.0)


class LogTailer:
    """Incrementally reads a growing log file from its last-read offset.

    Each ``read_new()`` returns only the bytes appended since the previous
    call, so the viewer can replay the whole file on open (offset 0) and then
    live-tail. Missing files return ""; a file rewritten shorter than the last
    offset is treated as a fresh file.
    """

    def __init__(self, path):
        self._path = path
        self._pos = 0

    def read_new(self):
        try:
            size = os.path.getsize(self._path)
        except OSError:
            self._pos = 0
            return ""
        if size < self._pos:
            self._pos = 0  # rewritten/truncated -> re-read from the top
        try:
            with open(self._path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self._pos)
                text = f.read()
                self._pos = f.tell()
                return text
        except OSError:
            self._pos = 0
            return ""


_open_windows = []  # Python refs: GC of the wrapper would destroy the widget


def serve(req_queue, ready):
    """Boot the process-wide settings GUI on the calling thread.

    Called from the dedicated GUI thread. The qfluentwidgets import happened on
    this same thread (see module import + whispertrad's boot thread), so its
    module-level QObjects and the QApplication share one thread — mixing them
    across threads hard-crashes on open. Runs the event loop until the process
    ends, serving window-open requests from ``req_queue`` (each a tagged tuple
    ``("settings", cfg_path, on_close)``, ``("log", log_path, on_close)`` or
    ``("onboarding", (cfg_path, on_model_installed), on_close)``) and setting
    ``ready`` once the app exists.
    """
    if not _HAS_GUI:
        print("PySide6 + PyQt-Fluent-Widgets required: "
              "pip install PySide6-Fluent-Widgets")
        return
    from PySide6 import QtCore, QtWidgets
    app = QtWidgets.QApplication(sys.argv)
    app.setWindowIcon(_app_window_icon())
    app.setQuitOnLastWindowClosed(False)
    poll = QtCore.QTimer()
    poll.timeout.connect(lambda: _drain_reqs(req_queue))
    poll.start(50)
    ready.set()
    app.exec()


def _drain_reqs(req_queue):
    """Pop window requests onto the GUI thread (called from its event loop)."""
    while True:
        try:
            tag, arg, on_close = req_queue.get_nowait()
        except queue.Empty:
            return
        if tag == "log":
            win = LogViewerWindow(arg)
        elif tag == "onboarding":
            if isinstance(arg, (tuple, list)):
                cfg_path = arg[0]
                on_model_installed = arg[1] if len(arg) > 1 else None
            else:
                cfg_path, on_model_installed = arg, None
            win = OnboardingWizard(
                cfg_path, on_model_installed=on_model_installed)
        else:
            win = SettingsWindow(arg)
        win.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        win.destroyed.connect(lambda: _window_closed(win, on_close))
        _open_windows.append(win)
        win.show()


def _window_closed(win, on_close):
    if win in _open_windows:
        _open_windows.remove(win)
    if on_close is not None:
        on_close()



def main(argv=None, cfg_path=None):
    if not _HAS_GUI:
        print("PySide6 + PyQt-Fluent-Widgets required: "
              "pip install PySide6-Fluent-Widgets")
        return 1
    from PySide6 import QtWidgets
    _set_app_user_model_id()
    app = QtWidgets.QApplication(sys.argv if argv is None else argv)
    app.setWindowIcon(_app_window_icon())
    cfg_path = cfg_path or (sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PATH)
    win = SettingsWindow(cfg_path)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
