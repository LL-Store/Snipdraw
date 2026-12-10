"""交互链路测试：拖框 → 进标注态 → 画图元 → 合成出图。

用 offscreen 平台直接给窗口发鼠标事件，不依赖真实屏幕。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QImage,
    QInputMethodEvent,
    QKeyEvent,
    QMouseEvent,
)
from PySide6.QtWidgets import QApplication, QSpinBox, QTextEdit

from snipdraw.core.capture import Frame
from snipdraw.core.geometry import ScreenGeometry
from snipdraw.ui.overlay.shapes import MosaicPenShape, Style
from snipdraw.ui.overlay.window import (
    LEVEL_ABOVE_SYSTEM,
    LEVEL_TEXT_INPUT,
    InlineTextEdit,
    Mode,
    OverlayWindow,
)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_frame() -> Frame:
    image = QImage(800, 600, QImage.Format.Format_RGB32)
    image.fill(QColor("#304050"))
    return Frame(
        image=image,
        screen=ScreenGeometry("fake", 0, 0, 800, 600, 1.0),
        method="fake",
        captured_at=0.0,
    )


def send(window: OverlayWindow, kind: QEvent.Type, x: float, y: float, buttons=Qt.MouseButton.LeftButton):
    event = QMouseEvent(
        kind,
        QPointF(x, y),
        QPointF(x, y),
        Qt.MouseButton.LeftButton,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(window, event)


def drag(window: OverlayWindow, start: QPointF, end: QPointF) -> None:
    send(window, QEvent.Type.MouseButtonPress, start.x(), start.y())
    send(window, QEvent.Type.MouseMove, (start.x() + end.x()) / 2, (start.y() + end.y()) / 2)
    send(window, QEvent.Type.MouseMove, end.x(), end.y())
    send(window, QEvent.Type.MouseButtonRelease, end.x(), end.y(), Qt.MouseButton.NoButton)


def test_drag_creates_selection_and_enters_annotating(app):
    window = OverlayWindow(make_frame())
    window.show()
    assert window.mode == Mode.SELECTING
    drag(window, QPointF(100, 80), QPointF(400, 300))
    assert window.mode == Mode.ANNOTATING
    sel = window._selection_phys
    assert sel is not None
    assert round(sel.width()) == 300 and round(sel.height()) == 220
    assert window._toolbar is not None
    window.deleteLater()


def test_drag_inside_selection_draws_shape(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    assert len(window.model.shapes) == 0
    drag(window, QPointF(150, 120), QPointF(280, 220))
    assert len(window.model.shapes) == 1
    assert window.model.shapes[0].kind == "rect"
    image = window.composed()
    assert (image.width(), image.height()) == (300, 220)
    window.deleteLater()


def test_rect_drag_up_left_keeps_anchor_and_normalizes(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))

    drag(window, QPointF(280, 220), QPointF(150, 120))

    shape = window.model.shapes[0]
    assert shape.kind == "rect"
    assert shape.rect == QRectF(150, 120, 130, 100)
    window.deleteLater()


def test_drag_along_left_edge_resizes_selection(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))

    # 左侧边中点不是 8 个手柄之一，但整条边都应能拖拽。
    drag(window, QPointF(100, 120), QPointF(80, 120))

    selection = window._selection_phys
    assert selection is not None
    assert selection.left() == 80
    assert selection.top() == 80
    assert selection.right() == 400
    assert selection.bottom() == 300
    window.deleteLater()


def test_empty_drag_resets_selection(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(101, 81))
    assert window._selection_phys is None
    assert window.mode == Mode.SELECTING
    window.deleteLater()


def test_handle_drag_resizes_selection(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    # 右下角手柄在 (400, 300)，往外拖 50
    drag(window, QPointF(400, 300), QPointF(450, 350))
    sel = window._selection_phys
    assert sel is not None
    assert round(sel.width()) == 350 and round(sel.height()) == 270
    window.deleteLater()


def test_undo_redo_via_keyboard(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    drag(window, QPointF(150, 120), QPointF(280, 220))
    assert len(window.model.shapes) == 1
    window.model.undo()
    assert len(window.model.shapes) == 0
    window.model.redo()
    assert len(window.model.shapes) == 1
    window.deleteLater()


def test_escape_emits_canceled(app):
    window = OverlayWindow(make_frame())
    window.show()
    fired: list[bool] = []
    window.canceled.connect(lambda: fired.append(True))
    send(window, QEvent.Type.MouseButtonPress, 100, 80)
    send(window, QEvent.Type.MouseButtonRelease, 300, 200, Qt.MouseButton.NoButton)
    window.keyPressEvent(
        __import__("PySide6.QtGui", fromlist=["QKeyEvent"]).QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
        )
    )
    assert fired == [True]
    window.deleteLater()


def test_pin_button_reports_position_and_scale(app):
    """贴图要知道原始全局位置与缩放，否则贴出来位置/尺寸都不对。"""
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    pin = window._toolbar
    assert pin is not None
    captured: list[tuple] = []
    window.finished.connect(lambda image, action, scale, pos: captured.append((action, scale, pos)))
    pin.pinRequested.emit()
    assert len(captured) == 1
    action, scale, pos = captured[0]
    assert action == "pin"
    assert scale == 1.0
    # 选区左上角 (100,80) 在 1.0 缩放下就是全局 (100,80)
    assert (round(pos.x()), round(pos.y())) == (100, 80)
    window.deleteLater()


def test_compose_matches_toolbar_color_and_default_width(app):
    """工具栏切色生效，移除线宽控件后仍使用默认线宽。"""
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    toolbar = window._toolbar
    assert toolbar is not None
    toolbar._select_color("#00ff00")
    window._sync_style()
    assert toolbar.findChildren(QSpinBox) == []
    drag(window, QPointF(150, 120), QPointF(280, 220))
    shape = window.model.shapes[0]
    assert shape.style.color.name() == "#00ff00"
    assert shape.style.width == 3.0
    window.deleteLater()


def test_text_editor_starts_at_click_and_supports_newline(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    window._toolbar.select_tool("text")

    send(window, QEvent.Type.MouseButtonPress, 150, 120)
    edit = window._text_edit
    assert isinstance(edit, QTextEdit)
    assert edit.x() == 150
    assert edit.y() == 120
    assert window._text_pos == QPointF(150, 120)
    assert edit.viewport().width() == 246
    assert "#ff3b30" in edit.styleSheet()

    # 普通回车只换行，不提交；Ctrl/Cmd+Enter 才完成输入。
    QApplication.sendEvent(
        edit,
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
    )
    assert window._text_edit is edit

    edit.setPlainText("第一行\n第二行")
    QApplication.processEvents()
    assert edit.toPlainText() == "第一行\n第二行"
    expected_width = edit.viewport().width()

    window._close_text_edit(commit=True)
    shape = window.model.shapes[0]
    assert shape.kind == "text"
    assert shape.text == "第一行\n第二行"
    assert shape.width == expected_width
    assert shape.position == QPointF(150, 120)
    assert not window.composed().isNull()
    window.deleteLater()


def test_text_editor_commits_ime_composition(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    window._toolbar.select_tool("text")

    send(window, QEvent.Type.MouseButtonPress, 150, 120)
    edit = window._text_edit
    assert isinstance(edit, InlineTextEdit)

    preedit = QInputMethodEvent("nihao", [])
    QApplication.sendEvent(edit, preedit)
    assert edit.preedit_text() == "nihao"
    assert edit.toPlainText() == ""

    cursor_rect = edit.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
    assert cursor_rect is not None
    assert float(cursor_rect.width()) >= 0

    commit = QInputMethodEvent("", [])
    commit.setCommitString("你好")
    QApplication.sendEvent(edit, commit)
    assert edit.toPlainText() == "你好"
    assert edit.preedit_text() == ""

    window._close_text_edit(commit=True)
    assert window.model.shapes[0].text == "你好"
    window.deleteLater()


def test_text_editor_defers_focus_out_while_composing(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    window._toolbar.select_tool("text")

    send(window, QEvent.Type.MouseButtonPress, 150, 120)
    edit = window._text_edit
    QApplication.sendEvent(edit, QInputMethodEvent("nihao", []))

    focus_out = QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.MouseFocusReason)
    QApplication.sendEvent(edit, focus_out)
    assert window._text_edit is edit

    QApplication.processEvents()
    assert window._text_edit is None
    assert window.model.shapes[0].text == "nihao"
    window.deleteLater()


def test_text_input_temporarily_lowers_macos_window_level(app, monkeypatch):
    levels: list[int] = []
    monkeypatch.setattr(
        "snipdraw.ui.overlay.window.raise_above_system",
        lambda _widget, level: levels.append(level) or True,
    )

    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    window._toolbar.select_tool("text")

    send(window, QEvent.Type.MouseButtonPress, 150, 120)
    assert LEVEL_TEXT_INPUT in levels

    window._close_text_edit(commit=False)
    assert LEVEL_ABOVE_SYSTEM in levels
    window.deleteLater()


def test_mosaic_tool_draws_freehand_stroke(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))
    window._toolbar.select_tool("mosaic")

    drag(window, QPointF(150, 120), QPointF(250, 200))

    shape = window.model.shapes[0]
    assert shape.kind == "mosaic"
    assert isinstance(shape, MosaicPenShape)
    assert len(shape.points) >= 2
    assert not window.composed().isNull()
    window.deleteLater()


def test_save_as_action_is_emitted(app):
    window = OverlayWindow(make_frame())
    window.show()
    drag(window, QPointF(100, 80), QPointF(400, 300))

    captured: list[str] = []
    window.finished.connect(lambda _image, action, _scale, _position: captured.append(action))
    window._toolbar.saveAsRequested.emit()

    assert captured == ["save_as"]
    window.deleteLater()
