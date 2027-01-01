# -*- coding: utf-8 -*-
"""
mutual_window.py —— 双站「通联预测」界面（PySide6）

回答的问题：我（台站 A）和对方（台站 B）在未来一段时间里，
能通过哪些业余卫星互相通联？每次能联多久？

判据：同一时刻卫星对 A 站的仰角 ≥ A 站最低仰角，且对 B 站的仰角
≥ B 站最低仰角（即两站的可见窗口存在交集）。核心解算由
satellite_pred.predict_mutual_passes 完成（底层 skyfield / SGP4）。

入口：
  - 「卫星过境预测」窗口工具栏的「通联预测」按钮（主要入口）；
  - 由 satellite_window.main(..., quick_log_callback=...) 调用，
    记录回调与卫星过境窗口共用，保持预填数据一致。
每行「记录」按钮通过 quick_log_callback(preset) 快速建立日志，
预填卫星名 / 传播模式 / 收发频率 / 时间。
"""

import os
import datetime

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QSpinBox,
    QLineEdit, QMessageBox, QFrame, QGroupBox, QAbstractItemView,
    QHeaderView, QDialog,
)
from PySide6.QtCore import QThread, Signal, QTimer

from f_hamlog import bg_thread
from f_hamlog import satellite_pred as sp
from f_hamlog import theme
from f_hamlog import i18n
from f_hamlog.satellite_window import (
    SatelliteSelectDialog, TleFetchWorker, LOCAL_TZ, TLE_CACHE,
    _load_settings, _save_settings, _duration_str, _utc_to_local_str,
    _log_date_str, _log_time_str, prompt_over_limit_selection,
)

# 防止窗口在 main() 返回后被 Python 回收
_open_windows = []


class StationBox(QGroupBox):
    """单个台站的位置 + 最低仰角输入区（支持梅登黑格网格互转）。"""

    dataChanged = Signal()  # 坐标/网格/最低仰角变更时发出，供外部自动重算

    def __init__(self, title, lat, lon, alt, min_el, hint=''):
        super().__init__(title)
        grid = QGridLayout(self)
        grid.setContentsMargins(10, 6, 10, 8)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)

        self.lat_edit = QLineEdit(f'{lat:.5f}')
        self.lon_edit = QLineEdit(f'{lon:.5f}')
        self.alt_edit = QLineEdit(f'{alt:.1f}')
        for ed in (self.lat_edit, self.lon_edit, self.alt_edit):
            ed.setMaximumWidth(96)

        grid.addWidget(QLabel('纬度(°):'), 0, 0)
        grid.addWidget(self.lat_edit, 0, 1)
        grid.addWidget(QLabel('经度(°):'), 0, 2)
        grid.addWidget(self.lon_edit, 0, 3)
        grid.addWidget(QLabel('海拔(m):'), 0, 4)
        grid.addWidget(self.alt_edit, 0, 5)

        self.grid_edit = QLineEdit()
        self.grid_edit.setPlaceholderText('梅登黑格网格，如 PM84')
        self.grid_edit.setMaximumWidth(120)
        try:
            self.grid_edit.setText(sp.latlon_to_maidenhead(lat, lon))
        except Exception:
            pass
        self.el_spin = QSpinBox()
        self.el_spin.setRange(0, 90)
        self.el_spin.setValue(int(min_el))
        self.el_spin.setSuffix(' °')
#         self.el_spin.setToolTip('本站的最低可用仰角：低于该仰角认为天线被遮挡 / 信号不可用，不计入可通联时间。')

        grid.addWidget(QLabel('网格:'), 1, 0)
        grid.addWidget(self.grid_edit, 1, 1)
        grid.addWidget(QLabel('最低仰角:'), 1, 4)
        grid.addWidget(self.el_spin, 1, 5)

        self.hint_label = None
        if hint:
            lbl = QLabel(hint)
            # 次要提示文字：深色模式下写死的 gray 会看不清，改为随主题取色
            lbl.setStyleSheet(theme.hint_css())
            grid.addWidget(lbl, 2, 0, 1, 6)
            # 留存引用，供主题切换时重刷颜色
            self.hint_label = lbl

        # 任意输入变更（坐标/网格编辑完成）都向外发信号，用于自动重算
        self.lat_edit.editingFinished.connect(self._coord_to_grid)
        self.lon_edit.editingFinished.connect(self._coord_to_grid)
        self.alt_edit.editingFinished.connect(self.dataChanged.emit)
        self.grid_edit.editingFinished.connect(self._grid_to_coord)

    # ---- 网格 / 坐标互转 ----
    def _grid_to_coord(self):
        text = self.grid_edit.text().strip()
        if not text:
            return
        try:
            glat, glon = sp.maidenhead_to_latlon(text)
        except ValueError as e:
            QMessageBox.warning(self, '网格无效', str(e))
            return
        self.grid_edit.setText(sp.latlon_to_maidenhead(glat, glon))
        self.lat_edit.setText(f'{glat:.5f}')
        self.lon_edit.setText(f'{glon:.5f}')
        self.dataChanged.emit()

    def _coord_to_grid(self):
        vals = self.get_values()
        if vals is None:
            QMessageBox.warning(self, '输入错误', '请先填写有效的经纬度数字。')
            return
        try:
            self.grid_edit.setText(sp.latlon_to_maidenhead(vals[0], vals[1]))
        except Exception as e:
            QMessageBox.warning(self, '转换失败', str(e))
            return
        self.dataChanged.emit()

    # ---- 取值 ----
    def get_values(self):
        """返回 (lat, lon, alt)；输入非法返回 None。"""
        try:
            return (float(self.lat_edit.text()),
                    float(self.lon_edit.text()),
                    float(self.alt_edit.text()))
        except ValueError:
            return None

    def min_elev(self):
        return self.el_spin.value()

    def grid_text(self):
        """当前网格文本；为空时按经纬度实时推算。"""
        t = self.grid_edit.text().strip()
        if t:
            return t
        vals = self.get_values()
        if vals is None:
            return ''
        try:
            return sp.latlon_to_maidenhead(vals[0], vals[1])
        except Exception:
            return ''


class MutualWorker(bg_thread.BgThread):
    """后台计算两站的可通联窗口。"""
    progress = Signal(int)
    done = Signal(list)

    def __init__(self, sats, obs_a, obs_b, start_utc, hours, el_a, el_b):
        super().__init__()
        self.sats = sats
        self.obs_a = obs_a
        self.obs_b = obs_b
        self.start_utc = start_utc
        self.hours = hours
        self.el_a = el_a
        self.el_b = el_b

    def run(self):
        rows = []
        bands = sp.load_sat_radio_dict()
        total = max(len(self.sats), 1)
        for idx, (name, sat) in enumerate(self.sats):
            if self.isInterruptionRequested():
                return
            try:
                wins = sp.predict_mutual_passes(
                    sat, self.obs_a, self.obs_b, self.start_utc,
                    duration_hours=self.hours,
                    min_elev_a=self.el_a, min_elev_b=self.el_b)
            except Exception:
                wins = []
            for w in wins:
                rows.append(self._build_row(
                    w, sp.lookup_transponder(bands, w['name'], w.get('satnum'))))
            self.progress.emit(int((idx + 1) / total * 100))
        rows.sort(key=lambda r: r['start_jd'])
        self.done.emit(rows)

    def _build_row(self, w, band):
        name = w['name']
        # 预填时间只到分钟（与日志表 time 字段精度一致），
        # 界面显示（start_str / end_str / best_str）则精确到秒
        preset = {
            'sat_name': sp.tqsl_sat_name(name, number=w.get('satnum')),
            'prop_mode': 'SAT',
            'date': _log_date_str(w['start'], LOCAL_TZ),
            'time': _log_time_str(w['start'], LOCAL_TZ),
        }
        if band:
            # 记录时：freq=上行频率(本端发射)，freq_rx=下行频率(本端接收)
            preset['mode'] = band.get('mode', 'FM')
            preset['freq'] = band.get('uplink', '')
            preset['freq_rx'] = band.get('downlink', '')
        return {
            'name': name,
            'satnum': w.get('satnum'),
            'start_str': _utc_to_local_str(w['start'], LOCAL_TZ),
            'end_str': _utc_to_local_str(w['end'], LOCAL_TZ),
            'best_str': _utc_to_local_str(w['best_time'], LOCAL_TZ),
            'duration': w['duration_sec'],
            'a_max_elev': w['a_max_elev'],
            'b_max_elev': w['b_max_elev'],
            'a_az': (w['a_az_start'], w['a_az_end']),
            'b_az': (w['b_az_start'], w['b_az_end']),
            'best_min_elev': w['best_min_elev'],
            'clipped': w['clipped_start'] or w['clipped_end'],
            'start_jd': w['start_jd'],
            'preset': preset,
        }


def main(parent_window, quick_log_callback=None, on_selection_change=None):
    settings = _load_settings()

    # 台站 A 默认取「本站」位置（观测站设置 / 设置页写入的 m_lat/m_lon/m_alt）
    a_lat = float(settings.get('m_lat', 0.0) or 0.0)
    a_lon = float(settings.get('m_lon', 0.0) or 0.0)
    a_alt = float(settings.get('m_alt', 0.0) or 0.0)
    # 台站 A 的最低仰角与「卫星过境预测」窗口共用 sat_el，始终保持一致
    a_el = int(settings.get('sat_el', 10) or 10)

    # 台站 B 默认取上次填写的对方台站位置（设置里记住）；首次或清空后为空
    b_lat = float(settings.get('sat_b_lat', 0.0) or 0.0)
    b_lon = float(settings.get('sat_b_lon', 0.0) or 0.0)
    b_alt = float(settings.get('sat_b_alt', 0.0) or 0.0)
    b_el = int(settings.get('sat_mu_el_b', settings.get('sat_el', 10)) or 10)

    # 默认预测时长与「卫星过境预测」窗口保持一致（共用 sat_dur 设置）
    mu_dur = int(sp.clamp_predict_hours(settings.get('sat_dur', 24) or 24))
    # 自选卫星列表共用 sat_sats（存卫星编号）；兼容旧版 sat_mu_sats 键名
    mu_sats_raw = settings.get('sat_sats', None)
    if mu_sats_raw is None:
        mu_sats_raw = settings.get('sat_mu_sats', None)

    win = QMainWindow()
    win.resize(1200, 690)
    win.setWindowTitle('通联预测')
    win._map_window = None  # 卫星地图窗口引用（由“地图”按钮打开）
    central = QWidget()
    win.setCentralWidget(central)
    layout = QVBoxLayout(central)

    # ---------- 台站位置 ----------
    sta_row = QHBoxLayout()
    box_a = StationBox('台站 A（本站）', a_lat, a_lon, a_alt, a_el,
                       hint='默认取“观测站设置”里的本站位置，可临时修改。')
    box_b = StationBox('台站 B（对方）', b_lat, b_lon, b_alt, b_el,
                       hint='填写对方 QTH：可直接填经纬度或梅登黑格网格，编辑完成后自动同步。')
    sta_row.addWidget(box_a)
    sta_row.addWidget(box_b)
    layout.addLayout(sta_row)

    # ---------- 预测参数 ----------
    par_grp = QGroupBox('预测参数')
    par = QHBoxLayout(par_grp)
    start_edit = QLineEdit()
    start_edit.setText(datetime.datetime.now(LOCAL_TZ).strftime('%Y-%m-%d %H:%M'))
    start_edit.setPlaceholderText('YYYY-MM-DD HH:MM')
    start_edit.setMinimumWidth(150)
#     start_edit.setToolTip('预测起始时刻（系统本地时间），默认当前时间，支持 YYYY-MM-DD HH:MM 或带秒。')

    dur_spin = QSpinBox()
    dur_spin.setRange(sp.MIN_PREDICT_HOURS, sp.MAX_PREDICT_HOURS)
    dur_spin.setValue(mu_dur)
    dur_spin.setToolTip('预测时长：最长 %d 小时（10 天）' % sp.MAX_PREDICT_HOURS)

    sel_btn = QPushButton('选择卫星…')
    sel_btn.setToolTip('选择卫星：最多 %d 颗' % sp.MAX_SELECTED_SATELLITES)

    refresh_btn = QPushButton('刷新星历')

    def update_tle_tooltip():
        """按最新配置生成「刷新星历」的提示（数据源见独立窗口「设置 → 星历数据源…」）。"""
        sources = sp.load_tle_sources()
#         refresh_btn.setToolTip(
#             '按下面列出的数据源依次下载卫星星历(TLE)，先列出的优先 '
#             '（可在「设置 → 星历数据源…」独立窗口中增删与排序）：\n'
#             + '\n'.join('%d. %s' % (i + 1, u) for i, u in enumerate(sources)))

    update_tle_tooltip()

    clear_tle_btn = QPushButton('清空星历')
#     clear_tle_btn.setToolTip(
#         '删除本地星历缓存并清空当前卫星列表；\n'
#         '自选卫星的选择保留，之后用「刷新星历」重新下载。')

    par.addWidget(QLabel('开始时间:'))
    par.addWidget(start_edit)
    par.addSpacing(10)
    par.addWidget(QLabel('预测时长(小时):'))
    par.addWidget(dur_spin)
    par.addSpacing(10)
    par.addWidget(sel_btn)
    par.addStretch(1)
    par.addWidget(refresh_btn)
    par.addWidget(clear_tle_btn)
    map_btn = QPushButton('卫星地图')
#     map_btn.setToolTip(
#         '打开全球卫星地图：显示所有已选卫星（与上方“范围/自选卫星”实时同步）'
#         '自当前时刻起的地面轨迹与实时位置，以及本台站与对方台站。\n'
#         '在结果表中点选一行，该卫星会在地图上聚焦高亮。')
    par.addWidget(map_btn)
    # 过境视图：双站（A/B）极坐标天空图，按当前选中行打开
    sky_btn = QPushButton('过境视图')
    par.addWidget(sky_btn)
    layout.addWidget(par_grp)

    sep = QFrame()
    sep.setFrameShape(QFrame.HLine)
    sep.setFrameShadow(QFrame.Sunken)
    layout.addWidget(sep)

    status = QLabel('准备中…')
    # 次要提示文字：深色模式下写死的 gray 会看不清，改为随主题取色
    status.setStyleSheet(theme.hint_css())
    layout.addWidget(status)

    def _status_set(text):
        """设置状态文字：动态文案按当前语言翻译后再显示。"""
        status.setText(i18n.tr(text))

    # ---------- 结果表 ----------
    # 第 7 列「记录」、第 8 列「视图」都是行内按钮；「视图」打开双站极坐标天空图。
    headers = ['卫星', '可通联开始(本地)', '可通联结束(本地)', '可通联时长',
               'A最大仰角', 'B最大仰角', '最佳时刻(本地)', '记录', '视图']
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    # 选中一格而不是一整行（整行蓝条容易被当成「这一行已被选中/勾选」）
    table.setSelectionBehavior(QAbstractItemView.SelectItems)
    table.setSelectionMode(QAbstractItemView.ExtendedSelection)   # 支持 Shift 连选
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    # 第 1/2/6 列是本地时间（MM-DD HH:MM:SS），宽度需容纳秒；
    # 第 7 列「记录」与「卫星过境」窗口保持同宽（80）
    for col, wdt in enumerate((200, 165, 165, 105, 92, 92, 165, 80, 64)):
        table.setColumnWidth(col, wdt)
    layout.addWidget(table)

    sats = []
    last_rows = []
    # 自选卫星一律以**卫星编号（NORAD ID）**保存，与「卫星过境预测」共用同一份
    # sat_sats；旧版设置里存的是卫星名，这里即时升级。
    # None = 从未保存（本窗口首次打开不自动弹选择框）；空列表 = 曾显式清空。
    selected_numbers = (set(sp.normalize_sat_keys(mu_sats_raw))
                        if isinstance(mu_sats_raw, list) and mu_sats_raw
                        else None)
    # 超量选择兜底：设置文件可能留有历史的大规模选择（旧版本无上限），裁到上限，
    # 避免一打开窗口就因数千颗卫星的预测而长时间卡住。超限状态记下来，
    # 等窗口显示后再提示（与「选择卫星」对话框一致的三条出路），不静默裁剪。
    _oversized_from_settings = 0
    if selected_numbers is not None:
        selected_numbers, _trimmed = sp.clamp_selected_count(selected_numbers)
        _oversized_from_settings = len(selected_numbers) + _trimmed

    # ---------- 逻辑 ----------
    def _persist():
        s = _load_settings()
        vb = box_b.get_values()
        if vb is not None:
            s['sat_b_lat'], s['sat_b_lon'], s['sat_b_alt'] = vb
        # 台站 A 的最低仰角同步写回 sat_el（与「卫星过境预测」共享，始终保持一致）
        s['sat_el'] = box_a.min_elev()
        s['sat_mu_el_b'] = box_b.min_elev()
        # 预测时长与「卫星过境预测」共用 sat_dur，保证两者默认一致
        s['sat_dur'] = int(sp.clamp_predict_hours(dur_spin.value()))
        s['sat_filter'] = '自选卫星'
        s['sat_sats'] = sorted(selected_numbers) if selected_numbers is not None else None
        _save_settings(s)

    def _parse_start():
        txt = start_edit.text().strip()
        for fmt in ('%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M:%S.%f'):
            try:
                return datetime.datetime.strptime(txt, fmt), None
            except ValueError:
                continue
        return None, ('格式应为 YYYY-MM-DD HH:MM（例如 2026-08-02 17:45），当前输入：'
                      + (txt or '（空）'))

    def _sat_number(sat):
        """取一颗卫星的 NORAD 编号（取不到时返回空串）。"""
        try:
            return sp.norad_key(str(getattr(sat, 'satnum', '') or ''))
        except Exception:
            return ''

    def active_sats_list():
        """返回当前自选卫星列表，预测与地图共用同一份。"""
        if selected_numbers is None:
            return []
        # 卫星按编号匹配；极少数取不到编号的手工数据退回按名称匹配
        return [(n, s) for (n, s) in sats
                if (_sat_number(s) or n) in selected_numbers]

    def _push_sats_to_map():
        """把当前「已选卫星」与台站 A / B 最低仰角同步给已打开的地图窗口。"""
        mw = getattr(win, '_map_window', None)
        if mw is None:
            return
        mw.set_sats(active_sats_list())
        mw.set_min_elev(box_a.min_elev())
        mw.set_min_elev_b(box_b.min_elev())

    # 结果可能多达数千行；分批填充、每批之间让出事件循环，避免单次长阻塞
    # 让本窗口与同时打开的其他窗口一起白屏 / 无响应（与「卫星过境」一致）。
    _FILL_BATCH = 300
    _fill_gen = [0]

    def populate(rows):
        last_rows[:] = rows
        _fill_gen[0] += 1
        gen = _fill_gen[0]
        table.setUpdatesEnabled(False)
        table.blockSignals(True)
        table.setRowCount(len(rows))
        _fill_rows(rows, 0, gen)

    def _fill_rows(rows, start, gen):
        if gen != _fill_gen[0]:
            return
        try:
            end = min(start + _FILL_BATCH, len(rows))
            for i in range(start, end):
                r = rows[i]
                name_item = QTableWidgetItem(r['name'])
#                 name_item.setToolTip(
#                     'A 站方位 %.0f°→%.0f°\nB 站方位 %.0f°→%.0f°\n'
#                     '最佳时刻两站仰角较低者：%.1f°'
#                     % (r['a_az'][0], r['a_az'][1], r['b_az'][0], r['b_az'][1],
#                        r['best_min_elev']))
                table.setItem(i, 0, name_item)
                start_txt = r['start_str'] + ('（截断）' if r['clipped'] else '')
                table.setItem(i, 1, QTableWidgetItem(start_txt))
                table.setItem(i, 2, QTableWidgetItem(r['end_str']))
                table.setItem(i, 3, QTableWidgetItem(_duration_str(r['duration'])))
                table.setItem(i, 4, QTableWidgetItem(f"{r['a_max_elev']:.1f}°"))
                table.setItem(i, 5, QTableWidgetItem(f"{r['b_max_elev']:.1f}°"))
                table.setItem(i, 6, QTableWidgetItem(r['best_str']))
                btn = QPushButton('记录')
#                 btn.setToolTip('打开批量记录窗口并预填该卫星的卫星名/传播模式/收发频率等信息')
                btn.clicked.connect(lambda _checked=False, i=i: log_row(i))
                table.setCellWidget(i, 7, btn)
                # 每行一个「视图」按钮：打开双站（A/B）极坐标天空图
                view_btn = QPushButton('视图')
                view_btn.clicked.connect(
                    lambda _checked=False, i=i: open_sky_row(i))
                table.setCellWidget(i, 8, view_btn)

            if end < len(rows):
                QTimer.singleShot(
                    0, lambda end=end, gen=gen: _fill_rows(rows, end, gen))
            else:
                table.blockSignals(False)
                table.setUpdatesEnabled(True)
                table.scrollToTop()
        except RuntimeError:
            return

    def run_prediction():
        """按当前两站位置/最低仰角/时长重新计算可通联窗口。

        任何数据变化（坐标、网格、最低仰角、时长、范围、开始时间）都会自动调用
        本函数；无有效 TLE、坐标缺失或非法时仅在状态栏提示，不弹窗（避免自动
        重算时频繁打断用户）。"""
        nonlocal selected_numbers
        _persist()  # 先把当前设置落盘（含可能刚改动的台站/仰角/时长）
        if not sats:
            _status_set('没有可用的卫星数据，请先“刷新星历”。')
            return
        va = box_a.get_values()
        vb = box_b.get_values()
        if va is None or vb is None:
            _status_set('两个台站的经纬度/海拔必须都是有效数字。')
            return
        # 台站 A（本站）位置在「卫星过境预测 → 观测站设置」中填写，
        # 通联预测不再单独提示“尚未设置位置”；未设置时静默跳过预测（不弹窗、不提示）。
        if va[0] == 0.0 and va[1] == 0.0:
            return
        if vb[0] == 0.0 and vb[1] == 0.0:
            _status_set('台站 B（对方）尚未设置位置，请填写对方 QTH 或网格后自动开始预测。')
            return

        start_local, err = _parse_start()
        if err:
            _status_set('开始时间无效：' + err)
            table.setRowCount(0)
            return
        start = start_local.replace(tzinfo=LOCAL_TZ).astimezone(datetime.timezone.utc)

        hours = sp.clamp_predict_hours(dur_spin.value())
        if dur_spin.value() != int(hours):
            dur_spin.blockSignals(True)
            dur_spin.setValue(int(hours))
            dur_spin.blockSignals(False)

        active_sats = active_sats_list()
        if not selected_numbers:
            _status_set('尚未选择卫星，请点击“选择卫星…”勾选。')
            table.setRowCount(0)
            _push_sats_to_map()
            return

        old = getattr(win, '_worker', None)
        if old is not None and old.isRunning():
            old.requestInterruption()
            old.wait(3000)

        dist = sp.great_circle_km(va[0], va[1], vb[0], vb[1])
        _status_set('正在计算两地可通联窗口（%d 颗卫星，跨度 %d 小时%s）…'
                       % (len(active_sats), int(hours),
                          '，可能较慢' if hours > 72 else ''))
        worker = MutualWorker(active_sats, va, vb, start, hours,
                              box_a.min_elev(), box_b.min_elev())
        win._worker = worker

        def on_progress(v):
            _status_set('正在计算两地可通联窗口… %d%%' % v)

        def on_done(rows):
            if getattr(win, '_worker', None) is worker:
                win._worker = None
            populate(rows)
            total = sum(r['duration'] for r in rows)
            _status_set(
                'A 纬%.3f° 经%.3f°（≥%d°） ｜ B 纬%.3f° 经%.3f°（≥%d°） ｜ 地面距离 %.0f km'
                ' ｜ 卫星 %d 颗 ｜ 可通联窗口 %d 个 ｜ 累计 %s'
                % (va[0], va[1], box_a.min_elev(), vb[0], vb[1], box_b.min_elev(),
                   dist, len(active_sats), len(rows), _duration_str(total)))
            if not rows:
                _status_set(status.text() + i18n.tr('（可尝试降低最低仰角或延长预测时长）'))

        worker.progress.connect(on_progress)
        worker.done.connect(on_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        # 台站 A / B 位置、已选卫星、最低仰角变化，实时同步到已打开的地图窗口
        mw = getattr(win, '_map_window', None)
        if mw is not None:
            mw.set_stations(home=va, station_b=vb)
            mw.set_min_elev_b(box_b.min_elev())
            _push_sats_to_map()

    def refresh_tle(force=False, then_predict=True):
        nonlocal sats
        update_tle_tooltip()   # 反映「星历数据源」窗口里的最新改动
        _status_set('正在获取业余卫星星历…')
        refresh_btn.setEnabled(False)
        old = getattr(win, '_tle_worker', None)
        if old is not None and old.isRunning():
            old.requestInterruption()
            old.wait(3000)
        worker = TleFetchWorker(force)
        win._tle_worker = worker

        def on_fetched(s):
            nonlocal sats, selected_numbers
            if getattr(win, '_tle_worker', None) is worker:
                win._tle_worker = None
            # 按 NORAD 编号增量并入：本次数据源里没有的旧卫星继续保留（不删除）
            sats, _n_upd, _n_add = sp.merge_update_satellites(s, sats)
            _kept = len(sats) - len(s)
            _extra = f'（另保留 {_kept} 颗本次未取得的旧卫星）' if _kept > 0 else ''
            # 手动「刷新星历」成功同样写入星历更新时间戳（与后台自动更新共用同一键）
            _st = _load_settings()
            _st['sat_last_update'] = datetime.datetime.now().timestamp()
            _save_settings(_st)
            # 通联预测：若尚未选择卫星，不自动弹窗（仅在「卫星过境预测」中引导选择），
            # 置为空集合，由 run_prediction 在状态栏提示用户点击「选择卫星…」。
            if selected_numbers is None:
                selected_numbers = set()
            refresh_btn.setEnabled(True)
            _status_set('已载入星历：本次取得 %d 颗，共 %d 颗卫星%s。'
                           % (len(s), len(sats), _extra))
            # 若地图窗口已打开，同步最新的「已选卫星」列表（名称/轨道根数）
            _push_sats_to_map()
            if then_predict:
                va, vb = box_a.get_values(), box_b.get_values()
                if (va and vb and not (va[0] == 0.0 and va[1] == 0.0)
                        and not (vb[0] == 0.0 and vb[1] == 0.0)):
                    run_prediction()
                else:
                    _status_set('已载入星历，共 %d 颗卫星。请填写两个台站的位置（坐标或网格）后自动开始预测。'
                                   % len(sats))

        def on_warning(w):
            _status_set(w)

        def on_error(e):
            if getattr(win, '_tle_worker', None) is worker:
                win._tle_worker = None
            refresh_btn.setEnabled(True)
            table.setRowCount(0)
            QMessageBox.warning(win, '星历获取失败', e)

        worker.fetched.connect(on_fetched)
        worker.warning.connect(on_warning)
        worker.error.connect(on_error)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def clear_tle():
        """「清空星历」：删除本地星历缓存并清空当前卫星列表。

        行为与「卫星过境预测」窗口一致：确认后停掉仍在跑的下载线程，
        删除缓存文件 file/amateur.tle、清空内存卫星列表与结果表；自选
        卫星的选择不动，之后用「刷新星历」重新下载。
        """
        if QMessageBox.question(
                win, '清空星历',
                '确定清空本地星历吗？\n\n'
                '将删除本地星历缓存并清空当前卫星列表；\n'
                '自选卫星的选择保留，之后可用「刷新星历」重新下载。'
        ) != QMessageBox.Yes:
            return
        # 若星历获取线程仍在跑，先中断，避免清空后被旧结果覆盖
        old = getattr(win, '_tle_worker', None)
        if old is not None and old.isRunning():
            old.requestInterruption()
            old.wait(3000)
        try:
            if os.path.exists(TLE_CACHE):
                os.remove(TLE_CACHE)
        except Exception as e:
            QMessageBox.warning(win, '清空失败', '无法删除星历缓存文件：%s' % e)
            return
        nonlocal sats
        sats = []
        last_rows.clear()
        table.setRowCount(0)
        # 复位「星历更新时间」时间戳：缓存已删除，旧值不再有意义
        s = _load_settings()
        if s.pop('sat_last_update', None) is not None:
            _save_settings(s)
        _status_set('星历已清空，自选卫星的选择已保留；点击「刷新星历」重新下载。')
        _push_sats_to_map()

    def open_select():
        nonlocal selected_numbers
        if not sats:
            QMessageBox.information(win, '暂无卫星', '请先刷新星历。')
            return
        names = [n for (n, s) in sats]
        # 每行 NORAD 编号按顺序对齐（重名卫星各有各的编号，不能按名称做字典）
        satnums = sp.satellite_number_list(sats)
        # 「清除所有选择」后直接重建一个全新的选择窗口（而非在原窗口逐项重置，
        # 数千颗时后者会因反复重排/刷新而明显卡顿）。循环直到用户确定或取消为止。
        while True:
            dlg = SatelliteSelectDialog(win, names, selected_numbers, satnums)
            if dlg.exec() == QDialog.Accepted:
                # 对话框已在 accept() 里拦住超量选择，这里再裁一次作兜底
                selected_numbers, _ = sp.clamp_selected_count(dlg.get_selected())
                break
            if not dlg.reset_requested:
                return   # 用户取消：什么都不做
            selected_numbers = set()   # 已确认清除 → 以空选择重开新窗口
        _persist()
        run_prediction()  # 选择卫星后自动重新预测
        _push_sats_to_map()   # 自选卫星变化 → 地图同步显示新的一批卫星
        # 把选择实时同步回卫星过境预测窗口（若该窗口仍打开）
        if on_selection_change is not None:
            on_selection_change('自选卫星', selected_numbers)

    def apply_remote_selection(filter_mode, sel):
        """由「卫星过境预测」窗口反向同步：更新范围/自选卫星并重新预测。

        刻意不调用 on_selection_change 回弹，避免两个窗口互相触发形成循环。"""
        nonlocal selected_numbers
        selected_numbers = sel
        if sats:
            run_prediction()
        _push_sats_to_map()

    def open_map():
        """打开卫星地图窗口：显示「所有已选卫星」的地面轨迹 / 实时位置，以及
        台站 A（本台）、台站 B（对方）位置。

        - 卫星范围与本窗口的「范围 / 自选卫星」实时同步；
        - 在表格里点选某颗卫星，该星在地图上聚焦高亮；
        - 地图的「轨迹时长」会记住上次的设置，并与卫星过境预测打开的地图共用。"""
        from f_hamlog import satellite_map_window

        name = None
        rows = table.selectedIndexes()
        if rows:
            name = table.item(rows[0].row(), 0).text()
        if not name and last_rows:
            name = last_rows[0]['name']
        va = box_a.get_values()
        vb = box_b.get_values()
        # 已经开过就直接激活，避免堆出多个地图窗口
        mw = getattr(win, '_map_window', None)
        if mw is not None and mw.isVisible():
            _push_sats_to_map()
            if name:
                mw.set_satellite(name)
            mw.raise_()
            mw.activateWindow()
            return
        def on_el_change(a, b):
            """地图内调整最低仰角后，回写到本窗口两个台站并重新预测 / 落盘。"""
            box_a.el_spin.blockSignals(True)
            box_a.el_spin.setValue(int(round(a)))
            box_a.el_spin.blockSignals(False)
            box_b.el_spin.blockSignals(True)
            box_b.el_spin.setValue(int(round(b)))
            box_b.el_spin.blockSignals(False)
            _persist()
            run_prediction()

        mw = satellite_map_window.open_map(
            win, active_sats_list(),
            home=va if va else None,
            station_b=vb if vb else None,
            selected_name=name, source=win, min_elev=box_a.min_elev(),
            min_elev_b=box_b.min_elev(), on_min_elev_change=on_el_change)
        win._map_window = mw

    def _sync_map_if_open():
        """地图已打开时，把选中的卫星名实时同步到地图（聚焦该卫星）。

        注意：此函数**不会**主动打开地图——打开动作只由「单击非记录列」
        （_focus_or_open_map）触发，避免点击「记录」按钮时因行选择变化而误开地图。
        """
        rows = table.selectedIndexes()
        if not rows:
            return
        mw = getattr(win, '_map_window', None)
        if mw is not None and mw.isVisible():
            mw.set_satellite(table.item(rows[0].row(), 0).text())

    def _focus_or_open_map():
        """单击「非记录列」单元格时调用：地图未打开则打开并聚焦该卫星，已打开则仅聚焦。

        覆盖「点击已选中的同一行」这种 itemSelectionChanged 不触发的情况——
        因为单击一定会触发 cellClicked。"""
        rows = table.selectedIndexes()
        if not rows:
            return
        mw = getattr(win, '_map_window', None)
        if mw is None or not mw.isVisible():
            open_map()          # open_map 会读取当前选中行作为初始聚焦卫星
            return
        mw.set_satellite(table.item(rows[0].row(), 0).text())

    def _find_sat(rec):
        """按 NORAD 编号（取不到时退回名称）在当前星历里找回卫星对象。"""
        num = sp.norad_key(str(rec.get('satnum') or ''))
        if num:
            for _n, s in sats:
                if _sat_number(s) == num:
                    return s
        name = rec.get('name') or ''
        for n, s in sats:
            if n == name:
                return s
        return None

    def _row_span(r):
        a = r['start_jd']
        return a, a + r['duration'] / 86400.0

    def _target_row():
        """工具栏「过境视图」用哪一行：有选中用选中的，否则取**最近的一次可通联窗口**
        （优先还没结束的最近一次，全都过去了就取刚刚过去的那次）。"""
        sel = table.selectedIndexes()
        if sel:
            return sel[0].row()
        if not last_rows:
            return -1
        now_jd = sp.datetime_to_jd(datetime.datetime.now(datetime.timezone.utc))
        upcoming = [i for i, r in enumerate(last_rows)
                    if _row_span(r)[1] >= now_jd]
        if upcoming:
            return min(upcoming, key=lambda i: _row_span(last_rows[i])[0])
        return max(range(len(last_rows)),
                   key=lambda i: _row_span(last_rows[i])[1])

    def open_sky_toolbar():
        """工具栏入口：没有选中行时自动落到最近的那次可通联窗口，并高亮它。"""
        idx = _target_row()
        if idx < 0:
            QMessageBox.information(
                win, '过境视图',
                '表格里还没有可通联结果，请先「刷新星历」或调整预测时长。')
            return
        if not table.selectedIndexes():
            # SelectItems 下 selectRow() 不生效 → 定到该行首列（同时滚到可见处）
            table.setCurrentCell(idx, 0)
            table.scrollToItem(table.item(idx, 0))
        open_sky_row(idx)

    def open_sky_row(row_index):
        """打开该可通联窗口的双站极坐标天空图（台站 A / 台站 B 并排）。

        两张图各自按本站在该窗口内的方位-仰角轨迹绘制，读数（方位角 / 仰角 /
        高度 / 距离）也分别计算；窗口内按真实时间每秒刷新。
        """
        if row_index < 0 or row_index >= len(last_rows):
            QMessageBox.information(
                win, '过境视图',
                '请先在表格里点击选中一次可通联记录。')
            return
        r = last_rows[row_index]
        sat = _find_sat(r)
        if sat is None:
            QMessageBox.information(
                win, '过境视图',
                '本地星历里找不到该卫星，无法绘制过境视图。\n'
                '请先「刷新星历」后重试。')
            return
        va = box_a.get_values()
        vb = box_b.get_values()
        if va is None or vb is None:
            QMessageBox.information(
                win, '过境视图',
                '台站 A / B 的位置填写不完整，无法绘制过境视图。')
            return
        # 坐标不设门槛：经纬度 0° 同样是合法位置，照常画（见 open_sky 说明）
        from f_hamlog import satellite_sky_window
        # 双站视图显示「双方各自的全部过境」：auto_spans 让每张图按本站 AOS→LOS
        # 取轨迹，时间轴取两者并集；emphasis = 可通联窗口，那一段轨迹加粗。
        satellite_sky_window.open_sky(
            win, r['name'], sat,
            [('台站 A（本站）', va), ('台站 B（对方）', vb)],
            r['start_jd'], r['start_jd'] + r['duration'] / 86400.0,
            info='A 最大仰角 %.1f° ｜ B 最大仰角 %.1f°'
                 % (r['a_max_elev'], r['b_max_elev']),
            emphasis=(r['start_jd'], r['start_jd'] + r['duration'] / 86400.0),
            auto_spans=True)

    def log_row(row_index):
        if row_index < 0 or row_index >= len(last_rows):
            QMessageBox.information(win, '记录', '请先在表格里选中一行。')
            return
        r = last_rows[row_index]
        preset = r.get('preset')
        if preset and not sp.has_tqsl_mapping(r['name'], number=r.get('satnum')):
            QMessageBox.warning(
                win, 'TQSL 映射提醒',
                f'卫星「{r["name"]}」未找到 TQSL / LoTW 名称映射，\n'
                f'记录将以原始名称「{preset.get("sat_name", r["name"])}」保存，'
                f'可能不会被 LoTW / TQSL 正确识别。\n'
                f'可在「卫星过境预测」窗口的「编辑TQSL映射」中补充。')
        if quick_log_callback is not None:
            quick_log_callback(preset)
        else:
            QMessageBox.information(win, '记录', '未设置记录回调，无法自动添加到项目。')

    def _on_start_text(_txt):
        _, err = _parse_start()
        if err and sats:
            _status_set('开始时间格式无效：' + err)

    refresh_btn.clicked.connect(lambda: refresh_tle(force=True))
    clear_tle_btn.clicked.connect(clear_tle)
    clear_tle_btn.clicked.connect(clear_tle)
    sel_btn.clicked.connect(open_select)
    map_btn.clicked.connect(open_map)
    sky_btn.clicked.connect(open_sky_toolbar)
    # 行选择变化：仅同步已打开的地图（不开图）；点记录按钮导致行选中也不会误开地图
    table.itemSelectionChanged.connect(_sync_map_if_open)
    # 点击「非记录/视图列」单元格：打开/聚焦地图；第 7 列「记录」、第 8 列「视图」
    # 是行内按钮，点它们只做各自的事，不顺手打开地图。
    table.cellClicked.connect(
        lambda r, c: _focus_or_open_map() if c not in (7, 8) else None)
    # 任何数据变化都自动重新预测（不再有“开始预测”按钮）
    dur_spin.valueChanged.connect(lambda: run_prediction() if sats else None)
    box_a.el_spin.valueChanged.connect(lambda: run_prediction() if sats else None)
    box_b.el_spin.valueChanged.connect(lambda: run_prediction() if sats else None)
    box_a.dataChanged.connect(lambda: run_prediction() if sats else None)
    box_b.dataChanged.connect(lambda: run_prediction() if sats else None)
    start_edit.editingFinished.connect(lambda: run_prediction() if sats else None)
    start_edit.textChanged.connect(_on_start_text)

    def _on_close(event):
        _persist()
        for attr in ('_worker', '_tle_worker'):
            w = getattr(win, attr, None)
            if w is not None and w.isRunning():
                w.requestInterruption()
                if not w.wait(3000):
                    w.terminate()
                    w.wait()
            setattr(win, attr, None)
        QMainWindow.closeEvent(win, event)
    win.closeEvent = _on_close

    # 主题（跟随系统/浅色/深色）变化时重刷本窗口的次要文字色
    def refresh():
        status.setStyleSheet(theme.hint_css())
        for box in (box_a, box_b):
            hint_label = getattr(box, 'hint_label', None)
            if hint_label is not None:
                hint_label.setStyleSheet(theme.hint_css())
    theme.watch_theme(win, refresh)

    win.show()

    def _post_show_init():
        """窗口首次绘制之后再做的初始化（超限提示 + 拉取 TLE）。

        推迟到事件循环真正开始执行：`win.show()` 只是投递显示事件，窗口要等
        控制权交回事件循环后才首次绘制。若在 main() 内紧接着弹 exec() 模态框 /
        跑耗时初始化，窗口在这段时间只显示白底（仅标题栏），即"打开先白屏一下"。
        用 QTimer.singleShot(0) 让 main() 先返回、窗口先画出来，再处理这些。
        """
        # 设置文件里保存的自选卫星超限：给出与「选择卫星」对话框一致的提示（非静默裁剪）。
        # 选「清除所有选择」则清空后落盘。
        if (_oversized_from_settings > sp.MAX_SELECTED_SATELLITES
                and prompt_over_limit_selection(
                    win, _oversized_from_settings, sp.MAX_SELECTED_SATELLITES,
                    source_hint='设置中保存的自选卫星已超过上限。')):
            selected_numbers.clear()
            _persist()
        # 台站 A（本站）位置在「卫星过境预测 → 观测站设置」中填写，
        # 通联预测打开时不再弹窗提示“尚未设置位置”；未设置时 run_prediction 会静默跳过。
        refresh_tle(force=False)

    # 暴露反向同步接口，供「卫星过境预测」窗口在改选卫星时调用
    win.apply_remote_selection = apply_remote_selection
    QTimer.singleShot(0, _post_show_init)
    _open_windows.append(win)


if __name__ == '__main__':
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    i18n.install(app)
    main(None)
    app.exec()
