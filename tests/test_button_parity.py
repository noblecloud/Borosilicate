"""Button parity: sizes, shapes, tint prominence, styles, special bezels and grouping."""
import numpy as np
import pytest

pytest.importorskip('PySide6')

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QLabel, QPushButton, QStyle, QStyleOptionButton,
                               QToolButton, QWidget)

import borosilicate
from borosilicate import GlassStyle, motion
from borosilicate.controls import (BUTTON_STYLES, DEFAULT_GLASS, TINT_PROMINENCES, GlassButtonCluster,
                                   GlassCircularButton, GlassDisclosureButton, GlassFlexiblePushButton,
                                   GlassHelpButton, GlassPushDisclosureButton, GlassPushButton,
                                   GlassSmallSquarePair, GlassToolBar, GlassToolButton)
from borosilicate.palette import accent, isDark, role
from borosilicate.widgets import imageToArray


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


class Solid(QWidget):
    """A flat ground, so a missing or tinted face is unambiguous in sampled pixels."""

    def __init__(self, colour='#3a6ea5'):
        super().__init__()
        self.colour = QColor(colour)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.colour)
        painter.end()


class Backdrop(QWidget):
    def paintEvent(self, event):
        painter = QPainter(self)
        gradient = QLinearGradient(0, 0, self.width(), self.height())
        gradient.setColorAt(0.0, QColor('#1450a0'))
        gradient.setColorAt(0.5, QColor('#c0308a'))
        gradient.setColorAt(1.0, QColor('#f2c000'))
        painter.fillRect(self.rect(), QBrush(gradient))
        painter.end()


def _pump(app):
    app.processEvents()
    app.processEvents()


def _region(parent, widget, app):
    _pump(app)
    pos = widget.mapTo(parent, QPoint(0, 0))
    return imageToArray(parent.grab(widget.rect().translated(pos)).toImage())


def _ground_region(parent, widget, app):
    """The parent alone over the widget's rectangle."""
    _pump(app)
    widget.hide()
    _pump(app)
    pos = widget.mapTo(parent, QPoint(0, 0))
    image = imageToArray(parent.grab(widget.rect().translated(pos)).toImage())
    widget.show()
    _pump(app)
    return image


def _alpha_pixels(image: QImage) -> int:
    img = image.convertToFormat(QImage.Format.Format_RGBA8888)
    raw = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.sizeInBytes()).reshape(img.height(), img.bytesPerLine())
    rgba = raw[:, :img.width() * 4].reshape(img.height(), img.width(), 4)
    return int((rgba[..., 3] > 5).sum())


def test_size_tokens_include_mini_and_xl_aliases():
    assert motion.SIZES['mini'] == (24.0, 10.0, 12.0)
    assert motion.SIZES['xl'] == (52.0, 22.0, 16.0)
    assert motion.sizeTokens('mini')[0] == 24.0
    assert motion.sizeTokens('xl')[0] == 52.0
    assert motion.sizeTokens('extra-large') == motion.SIZES['xl']
    assert motion.sizeTokens('regular')[0] == 32.0
    assert motion.sizeTokens('small')[0] == 28.0
    with pytest.raises(ValueError):
        motion.sizeTokens('enormous')


def test_automatic_shape_rule_follows_size_and_symbol_choice():
    assert motion.resolveButtonShape('automatic', 'mini') == 'rounded'
    assert motion.resolveButtonShape('automatic', 'sm') == 'rounded'
    assert motion.resolveButtonShape('automatic', 'md') == 'rounded'
    assert motion.resolveButtonShape('automatic', 'lg') == 'capsule'
    assert motion.resolveButtonShape('automatic', 'xl') == 'capsule'
    assert motion.resolveButtonShape('automatic', 'md', symbol_only=True) == 'circle'
    assert motion.resolveButtonShape('capsule', 'md') == 'capsule'
    assert motion.resolveButtonShape('rounded-rectangle', 'lg') == 'rounded'
    assert motion.resolveButtonShape('rounded-4', 'lg') == 'rounded-4'
    assert motion.resolveButtonShape('circle', 'lg') == 'circle'
    with pytest.raises(ValueError):
        motion.resolveButtonShape('blob')


def test_button_sizes_shapes_and_default_look_are_preserved(app):
    parent = Solid()
    parent.resize(600, 220)
    parent.show()
    _pump(app)
    try:
        sizes = {name: GlassPushButton(name, parent, size=name) for name in ('mini', 'sm', 'md', 'lg', 'xl')}
        assert [sizes[n].height() for n in ('mini', 'sm', 'md', 'lg', 'xl')] == [24, 28, 32, 40, 52]
        assert sizes['mini'].font().pixelSize() == 12
        assert sizes['xl'].font().pixelSize() == 16
        assert sizes['mini'].controlSize() == 'mini'
        sizes['mini'].setSize('xl')
        assert sizes['mini'].height() == 52 and sizes['mini'].controlSize() == 'xl'

        legacy = GlassPushButton('Default', parent)
        legacy.setGeometry(20, 20, 120, 40)
        assert legacy.shape() is None
        assert legacy.property('buttonShape') in (None, '')
        style = legacy.style()
        assert isinstance(style, GlassStyle)
        assert style._radius(legacy, QRectF(legacy.rect()), 'pill') == pytest.approx(20.0)

        auto_md = GlassPushButton('Auto', parent, shape='automatic', size='md')
        auto_md.setGeometry(20, 70, 120, 32)
        auto_lg = GlassPushButton('Auto lg', parent, shape='automatic', size='lg')
        auto_lg.setGeometry(160, 70, 120, 40)
        rounded = GlassPushButton('Rounded', parent, shape='rounded')
        rounded.setGeometry(300, 70, 120, 40)
        radius4 = GlassPushButton('R4', parent, shape='rounded-4')
        radius4.setGeometry(440, 70, 120, 40)
        circle = GlassPushButton('+', parent, shape='circle', size='lg')
        circle.setGeometry(20, 130, 40, 40)
        assert auto_md.property('buttonShape') == 'automatic'
        assert style._radius(auto_md, QRectF(auto_md.rect()), 'pill') == pytest.approx(9.6)
        assert style._radius(auto_lg, QRectF(auto_lg.rect()), 'pill') == pytest.approx(20.0)
        assert style._radius(rounded, QRectF(rounded.rect()), 'pill') == pytest.approx(10.0)
        assert style._radius(radius4, QRectF(radius4.rect()), 'pill') == pytest.approx(4.0)
        assert style._radius(circle, QRectF(circle.rect()), 'pill') == pytest.approx(20.0)
        assert circle.sizeHint() == QSize(40, 40)
        auto_md.setShape('capsule')
        assert auto_md.property('buttonShape') == 'capsule'
        assert style._radius(auto_md, QRectF(auto_md.rect()), 'pill') == pytest.approx(16.0)
        auto_md.setShape(None)
        assert auto_md.property('buttonShape') is None
        with pytest.raises(ValueError):
            GlassPushButton('Bad', parent, shape='triangle')
    finally:
        parent.close()


def test_tint_prominence_modes_and_label_colours(app):
    parent = Backdrop()
    parent.resize(720, 220)
    parent.show()
    _pump(app)
    try:
        glass = GlassPushButton('Glass', parent)
        destr = GlassPushButton('Delete', parent, destructive=True)
        destr_secondary = GlassPushButton('Delete', parent, destructive=True, tintProminence='secondary')
        destr_primary = GlassPushButton('Delete', parent, destructive=True, tintProminence='primary')
        tint_secondary = GlassPushButton('Go', parent, tint='#33cc66', tintProminence='secondary')
        tint_primary = GlassPushButton('Go', parent, tint='#33cc66', tintProminence='primary')
        tint_none = GlassPushButton('Go', parent, tint='#33cc66', tintProminence='none')
        filled = GlassPushButton('Filled', parent, variant='filled')
        alias = GlassPushButton('Alias', parent, variant='glassProminent')
        for w, x in ((glass, 10), (destr, 130), (destr_secondary, 250), (destr_primary, 370),
                     (tint_secondary, 490), (tint_primary, 10), (tint_none, 130), (filled, 250), (alias, 370)):
            w.setGeometry(x, 30, 110, 40)
        style = glass.style()
        base = style._glassSpec(glass)
        legacy = style._buttonGlass(destr, style._glassSpec(destr))
        assert legacy.tintAmount == pytest.approx(base.tintAmount)
        secondary = style._buttonGlass(destr_secondary, style._glassSpec(destr_secondary))
        assert secondary.tintAmount >= 0.34
        assert secondary.tint[0] > 0.8 and secondary.tint[1] < 0.4
        primary = style._buttonGlass(destr_primary, style._glassSpec(destr_primary))
        assert primary.tintAmount == pytest.approx(0.96)
        none = style._buttonGlass(tint_none, style._glassSpec(tint_none))
        assert none.tintAmount == pytest.approx(base.tintAmount)
        assert tuple(none.tint) == tuple(base.tint)
        green_secondary = style._buttonGlass(tint_secondary, style._glassSpec(tint_secondary))
        assert green_secondary.tint[1] > 0.7 and green_secondary.tint[0] < 0.4
        green_primary = style._buttonGlass(tint_primary, style._glassSpec(tint_primary))
        assert green_primary.tintAmount == pytest.approx(0.96)
        # Labels: primary is white, secondary carries the tint/red, automatic glass keeps the old roles.
        dark = isDark(glass)
        assert destr.tintProminence() == 'automatic'
        assert destr.palette().color(QPalette.ColorRole.ButtonText).getRgb()[:3] == role('red', dark).getRgb()[:3]
        assert destr_secondary.palette().color(QPalette.ColorRole.ButtonText).getRgb()[:3] == role('red', dark).getRgb()[:3]
        assert destr_primary.palette().color(QPalette.ColorRole.ButtonText).getRgb()[:3] == (255, 255, 255)
        assert tint_secondary.palette().color(QPalette.ColorRole.ButtonText).getRgb()[:3] == (0x33, 0xcc, 0x66)
        assert tint_primary.palette().color(QPalette.ColorRole.ButtonText).getRgb()[:3] == (255, 255, 255)
        assert filled.variant() == 'filled' and alias.variant() == 'filled'
        assert style._buttonGlass(filled, style._glassSpec(filled)).tintAmount == pytest.approx(0.96)
        assert style._buttonGlass(alias, style._glassSpec(alias)).tintAmount == pytest.approx(0.96)
        glass.setTintProminence('primary')
        assert glass.tintProminence() == 'primary'
        assert glass.palette().color(QPalette.ColorRole.ButtonText).getRgb()[:3] == (255, 255, 255)
        with pytest.raises(ValueError):
            GlassPushButton('Bad', parent, tintProminence='loud')
    finally:
        parent.close()


def test_button_styles_suppress_faces_and_set_label_roles(app):
    parent = Backdrop()
    parent.resize(820, 200)
    try:
        buttons = {}
        for i, name in enumerate(BUTTON_STYLES):
            button = GlassPushButton(name, parent, buttonStyle=name)
            button.setGeometry(20 + (i % 4) * 190, 30 + (i // 4) * 70, 170, 36)
            buttons[name] = button
        GlassPushButton('x', parent)
        with pytest.raises(ValueError):
            GlassPushButton('Bad', parent, buttonStyle='outlined')
        parent.show()
        _pump(app)
        assert GlassPushButton('x', parent).buttonStyle() is None
        for name, button in buttons.items():
            assert button.buttonStyle() == name
            region = _region(parent, button, app)
            ground = _ground_region(parent, button, app)
            interior = region[region.shape[0] // 2, 4, :3]
            ground_pixel = ground[ground.shape[0] // 2, 4, :3]
            if name in ('borderless', 'plain', 'link'):
                assert np.abs(interior - ground_pixel).max() < 0.02, f'{name} should not draw a face'
            elif name == 'accessoryBar':
                assert np.abs(interior - ground_pixel).max() < 0.02, 'accessoryBar only draws a pill on hover/selection'
            else:
                assert np.abs(interior - ground_pixel).max() > 0.02, f'{name} should draw a glass face'
        dark = isDark(buttons['glass'])
        accent_rgb = accent(buttons['link']).getRgb()[:3]
        assert buttons['link'].palette().color(QPalette.ColorRole.ButtonText).getRgb()[:3] == accent_rgb
        assert buttons['link'].font().underline()
        assert buttons['link'].cursor().shape() == Qt.CursorShape.PointingHandCursor
        assert buttons['borderless'].palette().color(QPalette.ColorRole.ButtonText).getRgb()[:3] == role('secondaryLabel', dark).getRgb()[:3]
        assert buttons['plain'].palette().color(QPalette.ColorRole.ButtonText).getRgb()[:3] == role('label', dark).getRgb()[:3]
        # setButtonStyle moves the chrome and label role back and forth.
        buttons['plain'].setButtonStyle('link')
        assert buttons['plain'].buttonStyle() == 'link' and buttons['plain'].font().underline()
        buttons['plain'].setButtonStyle('glass')
        assert buttons['plain'].buttonStyle() == 'glass' and not buttons['plain'].font().underline()
    finally:
        parent.close()


def test_accessory_bar_shows_a_pill_only_when_hovered_or_selected(app):
    parent = Backdrop()
    parent.resize(320, 120)
    parent.show()
    _pump(app)
    try:
        button = GlassPushButton('Filters', parent, buttonStyle='accessoryBar', checkable=True)
        button.setGeometry(30, 30, 130, 36)
        _pump(app)
        style = button.style()
        def draw(state):
            option = QStyleOptionButton()
            option.initFrom(button)
            option.rect = button.rect()
            option.state = state
            image = QImage(button.size(), QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            style.drawControl(QStyle.ControlElement.CE_PushButtonBevel, option, painter, button)
            painter.end()
            return image
        enabled = QStyle.StateFlag.State_Enabled
        rest = _alpha_pixels(draw(enabled))
        hover = _alpha_pixels(draw(enabled | QStyle.StateFlag.State_MouseOver))
        selected = _alpha_pixels(draw(enabled | QStyle.StateFlag.State_On))
        assert rest == 0
        assert hover > 400
        assert selected > 400
        # Checkable accessory bar buttons toggle the selected pill too.
        assert button.isCheckable()
    finally:
        parent.close()


def test_special_bezel_controls_render_and_are_exported(app):
    names = ('GlassHelpButton', 'GlassDisclosureButton', 'GlassPushDisclosureButton', 'GlassCircularButton',
             'GlassSmallSquarePair', 'GlassFlexiblePushButton', 'GlassButtonCluster')
    for name in names:
        assert hasattr(borosilicate, name), name
        assert name in borosilicate.__all__, name
    assert BUTTON_STYLES == ('glass', 'filled', 'borderless', 'plain', 'link', 'accessoryBar', 'accessoryBarAction', 'toolbar')
    assert TINT_PROMINENCES == ('automatic', 'none', 'secondary', 'primary')

    parent = Backdrop()
    parent.resize(520, 260)
    try:
        help_button = GlassHelpButton(parent)
        help_button.move(20, 20)
        disclosure = GlassDisclosureButton(parent)
        disclosure.move(70, 20)
        push_disclosure = GlassPushDisclosureButton(parent)
        push_disclosure.move(110, 20)
        circular = GlassCircularButton('+', parent)
        circular.move(160, 20)
        pair = GlassSmallSquarePair(parent)
        pair.move(220, 20)
        parent.show()
        _pump(app)
        assert help_button.text() == '?' and help_button.shape() == 'circle'
        assert help_button.size() == QSize(32, 32) and help_button.accessibleName() == 'Help'

        assert disclosure.isCheckable() and disclosure.buttonStyle() == 'borderless'
        assert disclosure.size() == QSize(24, 24)
        before = _region(parent, disclosure, app)
        disclosure.setChecked(True)
        _pump(app)
        after = _region(parent, disclosure, app)
        assert int((np.abs(after - before).max(axis=2) > 0.02).sum()) > 4

        assert push_disclosure.property('bezelStyle') == 'pushDisclosure'
        assert push_disclosure.shape() == 'rounded' and push_disclosure.size() == QSize(28, 28)
        before = _region(parent, push_disclosure, app)
        push_disclosure.setChecked(True)
        _pump(app)
        after = _region(parent, push_disclosure, app)
        assert int((np.abs(after - before).max(axis=2) > 0.02).sum()) > 4

        assert circular.shape() == 'circle' and circular.size() == QSize(32, 32)
        circular.setSize('lg')
        assert circular.size() == QSize(40, 40)

        assert pair.firstButton.text() == '+' and pair.secondButton.text() == '−'
        assert pair.firstButton.size() == QSize(24, 24) and pair.secondButton.size() == QSize(24, 24)
        for button in (pair.firstButton, pair.secondButton):
            assert button.shape() == 'rounded-4' and button.property('bezelStyle') == 'smallSquare'
            assert button.sizeHint().height() == 24
        clicks = []
        pair.firstButton.clicked.connect(lambda: clicks.append('+'))
        QTest.mouseClick(pair.firstButton, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        assert clicks == ['+']
        pair_region = _region(parent, pair, app)
        assert pair_region.shape[:2] == (24, 50)
        # The outlined pair paints a face over the backdrop.
        ground = _ground_region(parent, pair, app)
        assert int((np.abs(pair_region - ground).max(axis=2) > 0.02).sum()) > 20
    finally:
        parent.close()


def test_flexible_multiline_push_button_sizes_and_draws_two_lines(app):
    parent = Backdrop()
    parent.resize(520, 260)
    parent.show()
    _pump(app)
    try:
        single = GlassFlexiblePushButton('Two lines', parent, size='lg')
        single.setGeometry(20, 20, 200, 80)
        multi = GlassFlexiblePushButton('Flexible push\nTwo lines', parent, size='lg')
        multi.setGeometry(240, 20, 220, 80)
        _pump(app)
        assert '\n' in multi.text() and multi.shape() == 'rounded'
        assert multi.sizeHint().height() > single.sizeHint().height()
        assert multi.sizeHint().height() >= 2 * multi.fontMetrics().lineSpacing()
        assert multi.sizeHint().width() >= multi.fontMetrics().horizontalAdvance('Flexible push')
        multi.setSize('xl')
        assert multi.height() >= 2 * multi.fontMetrics().lineSpacing()
        multi.setGeometry(20, 110, 240, 100)
        _pump(app)
        image = _region(parent, multi, app)
        assert image.shape[:2] == (100, 240)
        # Two centred text lines paint ink in both the upper and lower halves, away from the edges.
        grey = image[..., :3]
        text_top = (grey[15:45, 30:210].mean(axis=2) < 0.45).sum()
        text_bottom = (grey[50:85, 30:210].mean(axis=2) < 0.45).sum()
        assert text_top > 5 and text_bottom > 5
    finally:
        parent.close()


def test_button_cluster_shares_one_face_and_suppresses_child_faces(app):
    parent = Backdrop()
    parent.resize(520, 260)
    try:
        cluster = GlassButtonCluster(parent)
        delete = cluster.addButton('Delete')
        pause = cluster.addButton('Pause')
        stop = cluster.addButton('Stop')
        cluster.move(20, 20)
        cluster.adjustSize()
        parent.show()
        _pump(app)
        assert cluster.buttons() == [delete, pause, stop]
        for button in cluster.buttons():
            assert isinstance(button, GlassToolButton)
            assert button.property('clusterItem') is True
            assert button.buttonStyle() == 'plain'
        assert isinstance(cluster.style(), GlassStyle)
        # The cluster itself draws a face: tinting it changes pixels.
        cluster.setProperty('glass', {'style': 'liquid', 'look': 'thin', 'tint': '#ff0000', 'tint-amount': 0.8})
        cluster.update()
        _pump(app)
        red = _region(parent, cluster, app)
        cluster.setProperty('glass', {'style': 'liquid', 'look': 'thin', 'tint': '#0000ff', 'tint-amount': 0.8})
        cluster.update()
        _pump(app)
        blue = _region(parent, cluster, app)
        assert int((np.abs(red - blue).max(axis=2) > 0.02).sum()) > 100
        # Child buttons drop their own face: changing their glass spec does not change the cluster pixels.
        delete.setProperty('glass', {'style': 'liquid', 'look': 'thin', 'tint': '#00ff00', 'tint-amount': 0.9})
        delete.update()
        _pump(app)
        green = _region(parent, cluster, app)
        assert int((np.abs(green - blue).max(axis=2) > 0.02).sum()) == 0
        # Cluster items still click and check normally.
        clicks = []
        delete.clicked.connect(lambda: clicks.append(True))
        QTest.mouseClick(delete, Qt.MouseButton.LeftButton, pos=delete.rect().center())
        assert clicks == [True]
        checkable = cluster.addButton('Play', checkable=True)
        checkable.setChecked(True)
        assert checkable.isChecked() and checkable.property('clusterItem') is True
    finally:
        parent.close()


def test_toolbar_grouped_buttons_and_unglassed_labels(app):
    parent = Backdrop()
    parent.resize(760, 200)
    parent.show()
    _pump(app)
    try:
        bar = GlassToolBar(parent)
        bar.setGeometry(20, 30, 700, 50)
        label = bar.addLabel('Status label')
        group = bar.addButtonGroup(['Back', 'Forward'])
        group.addButton('Share')
        bar.addAction('Open')
        bar.show()
        _pump(app)
        assert isinstance(label, QLabel) and label.text() == 'Status label'
        assert label.property('glass') in (None, '')
        assert not label.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        assert isinstance(group, GlassButtonCluster)
        assert group.parentWidget() is bar
        assert [b.text() for b in group.buttons()] == ['Back', 'Forward', 'Share']
        assert all(b.property('clusterItem') for b in group.buttons())
        assert all(b.buttonStyle() == 'plain' for b in group.buttons())
        # Adding toolbar actions after the group does not pull cluster buttons back into toolbar chrome.
        assert all(b.property('buttonStyle') == 'plain' and b.property('clusterItem') for b in group.buttons())
        assert any(isinstance(child, QToolButton) and not child.property('clusterItem') for child in bar.findChildren(QToolButton))
        # The group draws its one capsule and the toolbar keeps its own panel face.
        assert isinstance(group.style(), GlassStyle)
        image = _region(parent, bar, app)
        assert image.shape[0] == 50 and image.shape[1] == 700
        # A cluster can carry icon-only transport actions (Delete/Pause/Stop style).
        cluster = GlassButtonCluster(parent)
        cluster.move(20, 110)
        icon = bar.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
        for text in ('Delete', 'Pause', 'Stop'):
            button = cluster.addButton(text=text, icon=icon, tooltip=text)
            assert button.toolTip() == text
        cluster.adjustSize()
        _pump(app)
        assert len(cluster.buttons()) == 3
        assert cluster.sizeHint().width() > 60
    finally:
        parent.close()
