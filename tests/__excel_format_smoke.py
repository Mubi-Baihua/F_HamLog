# -*- coding: utf-8 -*-
"""「导出为表格」自定义列格式的冒烟验证（offscreen，可无头运行）。

跑法：QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe tests/__excel_format_smoke.py

覆盖：
1. 列配置对话框：改表头 / 取消勾选 / 上移，返回结构正确；
2. 配置落盘 file/excel_export.json → 再读回一致，且与字段清单正确合并（新字段补末尾）；
3. build_workbook 只写勾选列、表头用自定义文字；
4. main() 端到端两次：第二次自动沿用上次的勾选 / 顺序 / 表头（记住配置）。
"""
import json
import os
import sys
import tempfile

os.environ['QT_QPA_PLATFORM'] = 'offscreen'

TMP = tempfile.mkdtemp(prefix='fhl_excel_')
os.makedirs(os.path.join(TMP, 'file'), exist_ok=True)
with open(os.path.join(TMP, 'file', 'm_xml.txt'), 'w', encoding='utf-8') as f:
    f.write(repr({}))
os.environ['F_HAMLOG_DATA_DIR'] = TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from PySide6.QtCore import Qt, QTimer                    # noqa: E402
from PySide6.QtWidgets import (QApplication, QDialog,     # noqa: E402
                               QFileDialog, QMessageBox,
                               QPushButton, QTableWidget)

from f_hamlog import output_excel                         # noqa: E402

app = QApplication([])

FAILS = []


def check(cond, label):
    print(('  ok   ' if cond else '  FAIL ') + label)
    if not cond:
        FAILS.append(label)


FIELDS = [('date', '日期'), ('time', '时间'), ('m_call', '己方呼号'),
          ('o_call', '对方呼号'), ('sat_name', '卫星名称'), ('notes', '备注')]
RECORDS = [
    {'date': '2026-11-28', 'time': '12:30', 'm_call': 'BI8SQL', 'o_call': 'JA1ABC',
     'sat_name': 'ISS', 'notes': '测试', 'wx': '晴'},
    {'date': '2026-11-28', 'time': '13:00', 'm_call': 'BI8SQL', 'o_call': 'BG5XYZ',
     'sat_name': 'AO-91', 'notes': ''},
]


def auto_confirm(header=None, uncheck=(), move_last_up=False):
    """在对话框弹出后自动操作并点「导出」。"""
    def go():
        dlg = None
        for w in QApplication.topLevelWidgets():
            if isinstance(w, QDialog) and w.isVisible():
                dlg = w
                break
        if dlg is None:
            QTimer.singleShot(80, go)
            return
        tbl = dlg.findChild(QTableWidget)
        if tbl is None or tbl.rowCount() == 0:
            QTimer.singleShot(80, go)
            return
        if header is not None:
            tbl.item(0, 2).setText(header)
        for key in uncheck:
            for r in range(tbl.rowCount()):
                if tbl.item(r, 1).data(Qt.UserRole) == key:
                    tbl.item(r, 0).setCheckState(Qt.Unchecked)
        if move_last_up:
            tbl.setCurrentCell(tbl.rowCount() - 1, 0)
            for b in dlg.findChildren(QPushButton):
                if b.text() == '上移':
                    b.click()
                    break
        for b in dlg.findChildren(QPushButton):
            if b.text() == '导出':
                b.click()
                return
        dlg.accept()
    QTimer.singleShot(150, go)


# ---------------------------------------------------------------- 1. 对话框
print('[1] 列配置对话框')
auto_confirm(header='通联日期', uncheck=('notes',), move_last_up=True)
cols = output_excel.ask_columns(
    output_excel.merge_columns(output_excel.collect_fields(FIELDS, RECORDS), []),
    output_excel.collect_fields(FIELDS, RECORDS))
check(cols is not None, '返回列配置')
by_key = {c['key']: c for c in (cols or [])}
check(by_key.get('notes', {}).get('on') is False, '取消勾选 notes')
check(by_key.get('date', {}).get('header') == '通联日期', 'date 表头改为「通联日期」')
check([c['key'] for c in cols].index('wx') == len(cols) - 2,
      '上移生效：wx 从末列挪到倒数第二')
check('wx' in by_key, '记录里的未知键也被列出')
check(all(c['label'] for c in cols), '每列都有默认标签')

# ---------------------------------------------------------------- 1b. Enter 不误触
print('[1b] 表格里按 Enter 不会触发导出')
from PySide6.QtTest import QTest                        # noqa: E402


def press_enter():
    def go():
        dlg = None
        for w in QApplication.topLevelWidgets():
            if isinstance(w, QDialog) and w.isVisible():
                dlg = w
                break
        if dlg is None:
            QTimer.singleShot(80, go)
            return
        tbl = dlg.findChild(QTableWidget)
        tbl.setFocus()
        QTest.keyClick(tbl, Qt.Key_Return)

        def after():
            state['visible'] = dlg.isVisible()
            dlg.reject()
        QTimer.singleShot(250, after)
    QTimer.singleShot(150, go)


state = {}
press_enter()
res = output_excel.ask_columns(
    output_excel.merge_columns(output_excel.collect_fields(FIELDS, RECORDS), []),
    output_excel.collect_fields(FIELDS, RECORDS))
check(state.get('visible') is True, '按 Enter 后对话框仍在（没有被直接导出）')
check(res is None, 'Enter 不产生导出结果')

# ---------------------------------------------------------------- 2. 配置读写
print('[2] 配置落盘与合并')
output_excel.save_format(cols)
saved = output_excel.load_format()
check([c['key'] for c in saved] == [c['key'] for c in cols], '顺序读回一致')
check(saved[0]['header'] == '通联日期' and saved[0]['on'], '表头 / 勾选读回一致')

merged = output_excel.merge_columns(
    output_excel.collect_fields(FIELDS + [('freq', '频率')], RECORDS), saved)
check(merged[-1]['key'] == 'freq' and merged[-1]['on'], '新字段补在末尾且默认勾选')
check(merged[-1]['header'] == '', '新字段表头留空（用字段名）')
check({c['key']: c['on'] for c in merged}['notes'] is False, '旧配置的取消勾选被保留')

# ---------------------------------------------------------------- 3. 工作簿
print('[3] 生成工作簿')
from openpyxl import load_workbook                       # noqa: E402

xlsx = os.path.join(TMP, 'a.xlsx')
output_excel.build_workbook(RECORDS, cols).save(xlsx)
ws = load_workbook(xlsx).active
hdr = [c.value for c in ws[1]]
check(hdr[0] == '通联日期', '表头用自定义文字')
check(ws.max_column == len([c for c in cols if c['on']]), '只写勾选的列')
check('备注' not in hdr, '未勾选的列不出现')
check(ws.max_row == 3, '两条记录各占一行')

# ---------------------------------------------------------------- 4. 端到端
print('[4] main() 两次（第二次沿用上次配置）')
out1 = os.path.join(TMP, 'b.xlsx')
out2 = os.path.join(TMP, 'c.xlsx')
calls = {'save': out1, 'info': 0}
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (calls['save'], ''))
QMessageBox.information = staticmethod(lambda *a, **k: calls.__setitem__('info', calls['info'] + 1))
QMessageBox.warning = staticmethod(lambda *a, **k: None)
QMessageBox.critical = staticmethod(lambda *a, **k: None)

auto_confirm()                                   # 先注册自动操作，再进 main 的 exec()
ok = output_excel.main(RECORDS, fields=FIELDS)
check(ok is True, 'main 返回成功')

# 第二次：不改任何东西，直接点导出 → 应沿用上次的表头 / 勾选
calls['save'] = out2
auto_confirm()
ok2 = output_excel.main(RECORDS, fields=FIELDS)
check(ok2 is True, '第二次 main 成功')
ws2 = load_workbook(out2).active
hdr2 = [c.value for c in ws2[1]]
check(hdr2 and '备注' not in hdr2, '第二次沿用「备注」不导出')

# ---------------------------------------------------------------- 5. 取消不问路径
print('[5] 未点「导出」时不问保存位置')


def auto_cancel():
    def go():
        dlg = None
        for w in QApplication.topLevelWidgets():
            if isinstance(w, QDialog) and w.isVisible():
                dlg = w
                break
        if dlg is None:
            QTimer.singleShot(80, go)
            return
        for b in dlg.findChildren(QPushButton):
            if b.text() == '取消':
                b.click()
                return
        dlg.reject()
    QTimer.singleShot(150, go)


fd = {'n': 0}


def fake_save(*a, **k):
    fd['n'] += 1
    return ('', '')


QFileDialog.getSaveFileName = staticmethod(fake_save)
auto_cancel()
ok3 = output_excel.main(RECORDS, fields=FIELDS)
check(ok3 is False, '取消返回 False')
check(fd['n'] == 0, '取消时没有弹「保存位置」对话框')

# ---------------------------------------------------------------- 6. 取消路径不写配置
print('[6] 点了「导出」但取消保存位置：不改配置、不建文件')
with open(output_excel.format_path(), encoding='utf-8') as f:
    before = f.read()
fd['n'] = 0
auto_confirm()
ok4 = output_excel.main(RECORDS, fields=FIELDS)
with open(output_excel.format_path(), encoding='utf-8') as f:
    after = f.read()
check(ok4 is False, '取消保存位置返回 False')
check(fd['n'] == 1, '只在点「导出」后问了一次保存位置')
check(after == before, '配置没有被改写')

print()
if FAILS:
    print('FAILED %d 项：%s' % (len(FAILS), '、'.join(FAILS)))
    output_excel_smoke_failed = True
else:
    print('全部通过')
sys.exit(1 if FAILS else 0)
