"""另存为与显式路径保存测试。"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from snipdraw.app import SnipdrawApp
from snipdraw.core.settings import Settings


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_image() -> QImage:
    image = QImage(12, 8, QImage.Format.Format_RGB32)
    image.fill(QColor("#ff0000"))
    return image


def test_save_to_explicit_jpg_path(app, tmp_path):
    controller = SnipdrawApp.__new__(SnipdrawApp)
    controller.settings = Settings(image_format="png")
    target = tmp_path / "custom" / "shot.jpg"

    result = controller._save(make_image(), target)

    assert result == target
    assert target.exists()
    assert target.read_bytes()[:2] == b"\xff\xd8"


def test_save_as_cancel_returns_none(app, monkeypatch, tmp_path):
    controller = SnipdrawApp.__new__(SnipdrawApp)
    controller.settings = Settings(save_dir=str(tmp_path))
    monkeypatch.setattr(
        "snipdraw.app.QFileDialog.getSaveFileName",
        lambda *args, **kwargs: ("", ""),
    )

    assert controller._save_as(make_image()) is None
