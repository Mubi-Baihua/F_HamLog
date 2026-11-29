# -*- coding: utf-8 -*-
"""导出为 Excel（``.xlsx``）——支持**自定义列格式**。

「自定义格式」= 导出前先弹一个列配置窗口：

* 勾选要导出的字段（记录里有、但清单里没有的键也会列出来，默认勾上）；
* 用「上移 / 下移」调整列序（顺序即 xlsx 的列序）；
* 每列的**表头文字**可以自己改（留空则用字段名）；
* 「恢复默认」= 回到字段定义顺序、全勾选、表头用字段名。

配置记在 ``file/excel_export.json``（记住上次，下次导出直接沿用），
不写进 ``m_xml.txt``（那是 `eval` 读的 dict，塞长结构不合适）。

字段清单**不写死**：由调用方（``project.py``）传 ``fields=[(键, 显示名), …]``，
来源就是 ``field_entries()``（标准 20 个 + 本项目自定义字段，顺序与
「自定义日志字段」一致）。没传时才退回去扫记录、按 ``project.FIELD_LABELS``
的顺序兜底——与「搜索 / 统计图」同一份出处，避免再来一份写死的清单。
"""
import json
import os

FORMAT_FILE = 'file/excel_export.json'
_FORMAT_VERSION = 1


# ---------------------------------------------------------------------------
#  配置读写（记住上次的列格式）
# ---------------------------------------------------------------------------

def format_path():
    """列格式配置的落盘路径（数据目录里的 ``file/excel_export.json``）。"""
    from f_hamlog.paths import app_path
    return app_path(FORMAT_FILE)


def load_format():
    """读上次的列配置：``[{'key', 'on', 'header'}]``；没有 / 坏了 → 空列表。"""
    try:
        with open(format_path(), 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        return []
    cols = data.get('columns') if isinstance(data, dict) else data
    out = []
    if isinstance(cols, list):
        for it in cols:
            if not isinstance(it, dict):
                continue
            key = it.get('key')
            if not isinstance(key, str) or not key:
                continue
            out.append({'key': key,
                        'on': bool(it.get('on', True)),
                        'header': str(it.get('header') or '')})
    return out


def save_format(columns, previous=None):
    """把当前列配置写回配置；失败只打印（导出本身不应因此中断）。

    ``previous``（上次读到的配置）里**当前项目没有的列**会原样留在文件末尾：
    换个项目（字段清单不同）导出时，另一套表头/勾选不会被冲掉，回来还在。
    这些键在下一次 ``merge_columns`` 里因为不在字段清单中而被忽略，不会多出空列。
    """
    cols = [{'key': c['key'],
             'on': bool(c.get('on', True)),
             'header': c.get('header') or ''} for c in (columns or [])]
    have = {c['key'] for c in cols}
    for c in (previous or []):
        key = c.get('key')
        if not key or key in have:
            continue
        have.add(key)
        cols.append({'key': key, 'on': bool(c.get('on', True)),
                     'header': c.get('header') or ''})
    try:
        path = format_path()
        d = os.path.dirname(path)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        text = json.dumps({'version': _FORMAT_VERSION, 'columns': cols},
                          ensure_ascii=False, indent=2)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        return True
    except Exception as e:
        print('[导出] 写 Excel 列格式配置失败：%s' % e)
        return False


# ---------------------------------------------------------------------------
#  字段清单 / 列合并
# ---------------------------------------------------------------------------

def _record_keys(records):
    """记录里出现过的全部键（按首次出现顺序）。"""
    seen = []
    for rec in (records or []):
        if isinstance(rec, dict):
            for k in rec.keys():
                if k not in seen:
                    seen.append(k)
    return seen


def default_fields(records=None):
    """兜底字段清单 ``[(键, 显示名)]``：标准字段在前、其余按记录里的出现顺序。

    只在调用方没传 ``fields`` 时用到；正常路径请直接用 ``project.field_entries()``。
    """
    from f_hamlog import i18n
    from f_hamlog.project import FIELD_LABELS
    keys = _record_keys(records)
    out = []
    for k in FIELD_LABELS:                      # 标准字段：按定义顺序
        if not keys or k in keys:
            out.append((k, i18n.tr(FIELD_LABELS[k])))
    for k in keys:                              # 未知 / 自定义键：按出现顺序
        if k not in FIELD_LABELS:
            out.append((k, k))
    return out


def collect_fields(fields, records):
    """字段清单 + 记录里多出来的键（保证任何字段都能导出，不静默丢数据）。"""
    out = [(k, lb) for k, lb in (fields or [])]
    known = {k for k, _ in out}
    for k in _record_keys(records):
        if k not in known:
            out.append((k, k))
            known.add(k)
    return out or default_fields(records)


def merge_columns(fields, saved):
    """把「字段清单」和「上次的列配置」合并成表格要显示的列。

    * 上次配置里的列：**顺序 / 勾选 / 表头**都保留（字段已不存在的丢掉）；
    * 字段清单里新出现的字段：追加在末尾、默认勾选、表头空（= 用字段名）。
    """
    labels = dict(fields)
    out = []
    used = set()
    for it in (saved or []):
        key = it.get('key')
        if key in used or key not in labels:
            continue
        used.add(key)
        out.append({'key': key, 'label': labels[key],
                    'on': bool(it.get('on', True)),
                    'header': it.get('header') or ''})
    for key, label in fields:
        if key in used:
            continue
        used.add(key)
        out.append({'key': key, 'label': label, 'on': True, 'header': ''})
    return out


def default_columns(fields):
    """「恢复默认」用的列：字段定义顺序、全勾选、表头留空。"""
    return [{'key': k, 'label': lb, 'on': True, 'header': ''} for k, lb in fields]


# ---------------------------------------------------------------------------
#  列配置窗口
# ---------------------------------------------------------------------------

def ask_columns(columns, defaults, parent=None):
    """弹列配置窗口；返回 ``[{'key','label','on','header'}]``（含未勾选行），取消返回 None。"""
    from PySide6.QtCore import QItemSelectionModel, Qt
    from PySide6.QtGui import QBrush
    from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout,
                                   QHeaderView, QLabel, QMessageBox,
                                   QPushButton, QTableWidget, QTableWidgetItem,
                                   QVBoxLayout)
    from f_hamlog import i18n
    from f_hamlog import theme

    KEY_ROLE = Qt.UserRole
    LABEL_ROLE = Qt.UserRole + 1

    dlg = QDialog(parent)
    dlg.setWindowTitle(i18n.tr('导出为表格'))
    # 字段多（标准 20 + 自定义）时表要够高，默认给大一点的窗口，仍可自由缩放
    dlg.resize(780, 660)
    dlg.setMinimumSize(560, 420)
    lay = QVBoxLayout(dlg)

    hint = QLabel(i18n.tr('勾选要导出的列，用「上移 / 下移」调整顺序；'
                          '表头文字可以自行修改，留空则用字段名。'))
    hint.setWordWrap(True)
    lay.addWidget(hint)

    tbl = QTableWidget(0, 3)
    tbl.setHorizontalHeaderLabels([i18n.tr('导出'), i18n.tr('字段'), i18n.tr('表头')])
    hdr = tbl.horizontalHeader()
    hdr.setSectionResizeMode(0, QHeaderView.Interactive)
    hdr.setSectionResizeMode(1, QHeaderView.Stretch)
    hdr.setSectionResizeMode(2, QHeaderView.Stretch)
    tbl.setColumnWidth(0, 56)
    # 选中一个单元格而不是整行：整行蓝条会让人以为「这一行已被勾选」
    tbl.setSelectionBehavior(QAbstractItemView.SelectItems)
    tbl.setSelectionMode(QAbstractItemView.ExtendedSelection)     # 支持 Shift 连选
    tbl.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                        | QAbstractItemView.AnyKeyPressed)

    # 表格占满宽度与剩余高度
    lay.addWidget(tbl, 1)

    def _add_row(key, label, on, header):
        r = tbl.rowCount()
        tbl.insertRow(r)
        chk = QTableWidgetItem()
        chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        chk.setCheckState(Qt.Checked if on else Qt.Unchecked)
        tbl.setItem(r, 0, chk)
        name = QTableWidgetItem(label)
        name.setData(KEY_ROLE, key)
        name.setData(LABEL_ROLE, label)      # 默认表头（勾错的表头留空时兜底）
        name.setFlags(name.flags() & ~Qt.ItemIsEditable)   # 字段名只读，颜色走次要文字色
        name.setForeground(QBrush(theme.hint_color()))
        tbl.setItem(r, 1, name)
        tbl.setItem(r, 2, QTableWidgetItem(header or ''))

    def fill(cols):
        tbl.setRowCount(0)
        for c in cols:
            _add_row(c['key'], c['label'], c.get('on', True), c.get('header', ''))
        if tbl.rowCount():
            # 只设「当前行」让上移/下移有目标，但**不选中**（避免一打开就整行蓝条）
            tbl.setCurrentCell(0, 0, QItemSelectionModel.NoUpdate)

    fill(columns)

    def set_all(state):
        for r in range(tbl.rowCount()):
            it = tbl.item(r, 0)
            if it is not None:
                it.setCheckState(state)

    def restore():
        fill(default_columns(defaults))      # 回到字段定义顺序、全勾、表头留空

    def move(delta):
        """上移（-1）/ 下移（+1）：整行换位（勾选与表头跟着走）。"""
        r = tbl.currentRow()
        nr = r + delta
        if r < 0 or nr < 0 or nr >= tbl.rowCount():
            return
        for col in range(tbl.columnCount()):
            a, b = tbl.takeItem(r, col), tbl.takeItem(nr, col)
            tbl.setItem(r, col, b)
            tbl.setItem(nr, col, a)
        tbl.setCurrentCell(nr, 0, QItemSelectionModel.NoUpdate)   # 跟着走，但不改成选中态

    # 表格**下方**一行：全选 / 全不选 / 恢复默认 ｜ 上移 / 下移 …… 取消 / 导出
    # 所有按钮一律**不挂 autoDefault / default**：表格里按 Enter 只作用于单元格
    # （提交编辑），绝不能顺手把「导出」点掉 —— 那样会在没点导出的情况下
    # 直接跳去问保存位置。
    bar = QHBoxLayout()
    for text, slot in ((i18n.tr('全选'), lambda: set_all(Qt.Checked)),
                       (i18n.tr('全不选'), lambda: set_all(Qt.Unchecked)),
                       (i18n.tr('恢复默认'), restore)):
        b = QPushButton(text)
        b.setAutoDefault(False)
        b.clicked.connect(slot)
        bar.addWidget(b)
    bar.addSpacing(16)             # 勾选操作 与 排序操作 分个组
    for text, slot in ((i18n.tr('上移'), lambda: move(-1)),
                       (i18n.tr('下移'), lambda: move(1))):
        b = QPushButton(text)
        b.setAutoDefault(False)
        b.clicked.connect(slot)
        bar.addWidget(b)
    bar.addStretch(1)              # 取消 / 导出 永远贴右
    cancel = QPushButton(i18n.tr('取消'))
    cancel.setAutoDefault(False)
    cancel.clicked.connect(dlg.reject)
    ok = QPushButton(i18n.tr('导出'))
    ok.setAutoDefault(False)
    ok.setDefault(False)
    _f = ok.font()                  # 不挂 default，就用**加粗**当强调（不写死颜色）
    _f.setBold(True)
    ok.setFont(_f)
    bar.addWidget(cancel)
    bar.addWidget(ok)
    lay.addLayout(bar)             # **点了「导出」才去问保存位置**

    picked = {'cols': None}

    def do_ok():
        cols = []
        for r in range(tbl.rowCount()):
            chk, name = tbl.item(r, 0), tbl.item(r, 1)
            if chk is None or name is None:
                continue
            hdr_item = tbl.item(r, 2)
            cols.append({'key': name.data(KEY_ROLE),
                         'label': name.data(LABEL_ROLE) or name.text(),
                         'on': chk.checkState() == Qt.Checked,
                         'header': (hdr_item.text().strip() if hdr_item is not None else '')})
        if not any(c['on'] for c in cols):       # 一列都没勾 → 导出的表只剩空表头
            QMessageBox.warning(dlg, i18n.tr('导出为表格'),
                                i18n.tr('请至少勾选一列。'))
            return
        picked['cols'] = cols
        dlg.accept()

    ok.clicked.connect(do_ok)
    dlg.exec()
    return picked['cols']


# ---------------------------------------------------------------------------
#  写 xlsx
# ---------------------------------------------------------------------------

def build_workbook(records, columns):
    """按列配置生成工作簿（只写勾选的列，表头用自定义文字）。"""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    from f_hamlog import i18n

    cols = [c for c in (columns or []) if c.get('on', True)]
    keys = [c['key'] for c in cols]
    headers = [(c.get('header') or c.get('label') or c['key']) for c in cols]

    wb = Workbook()
    ws = wb.active
    ws.title = i18n.tr('通联日志')
    ws.append(headers)
    for entry in (records or []):
        if not isinstance(entry, dict):
            entry = {}
        ws.append(['' if entry.get(k) is None else entry.get(k) for k in keys])

    # 自动列宽（只遍历有数据的列/行）
    for col_idx in range(1, len(keys) + 1):
        letter = get_column_letter(col_idx)
        max_len = len(str(headers[col_idx - 1]))
        for row in range(2, ws.max_row + 1):
            cell_val = ws.cell(row=row, column=col_idx).value
            if cell_val is not None:
                length = len(str(cell_val))
                if length > max_len:
                    max_len = length
        ws.column_dimensions[letter].width = min(max(max_len + 2, 10), 50)
    return wb


# ---------------------------------------------------------------------------
#  入口（project.py 的三处「导出为表格」都调这里）
# ---------------------------------------------------------------------------

def _active_window():
    """当前正在操作的 F HamLog 窗口（搜索结果窗导出时不要把主窗口提到最前）。"""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return None
    active = app.activeWindow()
    if active is not None and active.isVisible():
        return active
    for window in app.topLevelWidgets():
        if window.isVisible() and window.windowTitle().startswith('F HamLog'):
            return window
    return None


def main(file, fields=None, parent=None):
    """导出记录为 xlsx；``fields`` = ``[(键, 显示名)]``（缺省则按记录 + FIELD_LABELS 兜底）。

    先弹列配置窗口（记住上次），再选保存路径；任何一步取消都返回 False。
    """
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from f_hamlog.dialog_defaults import desktop_dir
    from f_hamlog import i18n

    records = list(file or [])
    parent_window = parent or _active_window()
    if not records:
        QMessageBox.warning(parent_window or None, i18n.tr('导出失败'),
                            i18n.tr('当前没有可导出的日志。'))
        return False

    fields = collect_fields(fields, records)
    saved = load_format()
    chosen = ask_columns(merge_columns(fields, saved), fields, parent=parent_window)
    if not chosen:
        return False

    # 只有**真的点了「导出」并且选好保存位置**之后才动文件：
    # 取消配置窗 / 取消选路径都不会写配置、不会建文件、不问第二个位置。
    save_path, _ = QFileDialog.getSaveFileName(
        _active_window(),
        i18n.tr('导出为Excel文件'),
        desktop_dir(),
        i18n.tr('Excel文件 (*.xlsx);;所有文件 (*)')
    )
    if not save_path:
        return False
    if not save_path.lower().endswith('.xlsx'):
        save_path += '.xlsx'
    save_format(chosen, saved)            # 这时才把这次的选择记下来

    try:
        build_workbook(records, chosen).save(save_path)
        QMessageBox.information(
            _active_window(), i18n.tr('导出成功'),
            i18n.tr('已导出 {} 条记录到：\n{}').format(len(records), save_path))
        return True
    except Exception as e:
        QMessageBox.critical(_active_window(), i18n.tr('导出失败'),
                             i18n.tr('导出过程中发生错误：') + '\n' + str(e))
        return False
