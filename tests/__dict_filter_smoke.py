# -*- coding: utf-8 -*-
"""冒烟：字典编辑对话框的横向撑满与列筛选框（WPS 筛选风格）。

覆盖：
  1. 表格横向撑满窗口：各列宽度之和 == 视口宽度（末列自动拉伸，无横向滚动条）；
  2. 每列上方一个搜索框，位置/宽度与对应列对齐，窗口缩放后仍对齐；
  3. 按列筛选：单列子串匹配、多列 AND、清空恢复；
  4. 隐藏行不丢数据：带着筛选条件保存，文件里仍包含全部记录；
  5. 「添加」前清空筛选，新行保持可见可编辑。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QTableWidgetItem

app = QApplication.instance() or QApplication(sys.argv)
from f_hamlog import satellite_window as sw, satellite_pred as sp

FAILS = []


def check(cond, msg):
    print(('  [ ok ] ' if cond else '  [FAIL] ') + msg)
    if not cond:
        FAILS.append(msg)


TMP = tempfile.mkdtemp(prefix='fhl_dictfilter_')
MAP = os.path.join(TMP, 'sat_name_dict.txt')
with open(MAP, 'w', encoding='utf-8') as f:
    f.write('# 卫星名称映射表\n'
            '25544=ISS (ZARYA)\n'
            '61781=ASRTU-1 (RS64S/BJ2CR)\n'
            '27607=SAUDISAT-1C (SO-50)\n'
            '100470=OBJECT F\n')

dlg = sw.DictEditorDialog(None, '编辑卫星名称映射', MAP,
                          ['卫星编号', '卫星名称'], value_delimiter=None,
                          number_key=True, header=sp.SAT_NAME_DICT_HEADER,
                          size=(900, 640))
dlg.show()
for _ in range(5):
    app.processEvents()
t = dlg.table


def aligned():
    vp_x = t.viewport().mapTo(dlg, QPoint(0, 0)).x() - t.horizontalScrollBar().value()
    ok = True
    for c, edit in enumerate(dlg._filters):
        ex = edit.mapTo(dlg, QPoint(0, 0)).x()
        if ex != vp_x or edit.width() != t.columnWidth(c):
            ok = False
        vp_x += t.columnWidth(c)
    return ok


print('1) 表格横向撑满 & 筛选框对齐')
check((dlg.width(), dlg.height()) == (900, 640),
      '对话框保持 900x640（实际 %dx%d）' % (dlg.width(), dlg.height()))
check(sum(t.columnWidth(c) for c in range(t.columnCount())) == t.viewport().width(),
      '各列宽度之和 == 视口宽度，表格横向撑满（%d == %d）'
      % (sum(t.columnWidth(c) for c in range(t.columnCount())), t.viewport().width()))
check(not t.horizontalScrollBar().isVisible(), '不出现横向滚动条')
last_before = t.columnWidth(1)
dlg.resize(1100, 640)
for _ in range(4):
    app.processEvents()
check(t.columnWidth(1) > last_before,
      '窗口变宽后末列随之拉伸（%d -> %d）' % (last_before, t.columnWidth(1)))
check(sum(t.columnWidth(c) for c in range(t.columnCount())) == t.viewport().width(),
      '缩放后仍无横向滚动条且撑满')
check(len(dlg._filters) == t.columnCount(), '每列各有一个筛选搜索框')
check('编号' in dlg._filters[0].placeholderText()
      and '名称' in dlg._filters[1].placeholderText(),
      '搜索框提示语对应「卫星编号 / 卫星名称」：%r / %r'
      % (dlg._filters[0].placeholderText(), dlg._filters[1].placeholderText()))
check(aligned(), '筛选框与列位置/宽度逐列对齐')
check(all(e.isClearButtonEnabled() for e in dlg._filters), '筛选框带清除按钮')


def visible_names():
    return [t.item(r, 1).text() for r in range(t.rowCount()) if not t.isRowHidden(r)]


def hidden_count():
    return sum(1 for r in range(t.rowCount()) if t.isRowHidden(r))


print('2) 按列筛选')
dlg._filters[0].setText('61')
app.processEvents()
check(visible_names() == ['ASRTU-1 (RS64S/BJ2CR)'],
      '编号列子串 61 只命中 61781：%r' % visible_names())
check(hidden_count() == 3, '另外三行被隐藏')
dlg._filters[0].setText('27')
dlg._filters[1].setText('so-50')
app.processEvents()
check(visible_names() == ['SAUDISAT-1C (SO-50)'], '编号 + 名称同时筛选（AND）')
dlg._filters[0].setText('999999')
app.processEvents()
check(visible_names() == [] and hidden_count() == 4, '无匹配时全部隐藏')
dlg._filters[0].setText('')
dlg._filters[1].setText('')
app.processEvents()
check(hidden_count() == 0, '清空筛选后全部恢复显示')
check(aligned(), '清空筛选后筛选框仍对齐')

print('3) 带筛选保存不丢隐藏行')
dlg._filters[0].setText('61')
app.processEvents()
check(hidden_count() == 3, '保存前先隐藏 3 行')
_orig_info = sw.QMessageBox.information
sw.QMessageBox.information = staticmethod(lambda *a, **k: None)
try:
    dlg._save()
finally:
    sw.QMessageBox.information = _orig_info
saved = sp._read_text(MAP)
for line in ('25544=ISS (ZARYA)', '61781=ASRTU-1 (RS64S/BJ2CR)',
             '27607=SAUDISAT-1C (SO-50)', '100470=OBJECT F'):
    check(line in saved, '隐藏行仍写入文件：%s' % line)
check(saved.startswith('# 卫星名称映射表'), '原有表头保持')

print('4) 添加行时清空筛选')
dlg2 = sw.DictEditorDialog(None, '编辑卫星名称映射', MAP,
                           ['卫星编号', '卫星名称'], value_delimiter=None,
                           number_key=True, header=sp.SAT_NAME_DICT_HEADER,
                           size=(900, 640))
dlg2.show()
for _ in range(3):
    app.processEvents()
dlg2._filters[0].setText('61')
app.processEvents()
check(dlg2.table.isRowHidden(0), '筛选生效')
dlg2._add_row()
app.processEvents()
check(all(e.text() == '' for e in dlg2._filters), '新增时清空筛选框')
last = dlg2.table.rowCount() - 1
check(not dlg2.table.isRowHidden(last), '新增行可见，可直接编辑')
dlg2.close()
dlg.close()

print('---')
print('RESULT:', 'OK' if not FAILS else 'FAIL(%d)' % len(FAILS))
sys.exit(1 if FAILS else 0)
