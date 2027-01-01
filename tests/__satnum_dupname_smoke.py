# -*- coding: utf-8 -*-
"""冒烟：卫星重名时按行对应编号（选择卫星窗口 / 编号搜索 / 勾选互不串行）。

星历里大量未命名目标同名（如 ``0 OBJECT F``），却是不同编号的不同卫星。
旧实现按名称建「名称 → 编号」字典，重名会互相覆盖：
  - 所有同名行都显示同一颗星的编号；
  - 按编号搜索时把同名行全部命中（搜一个编号冒出一串）；
  - 勾选状态共用同一个 item，勾一颗等于全勾。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication(sys.argv)

from f_hamlog import satellite_pred as sp
from f_hamlog import satellite_window as sw

FAILS = []
OKS = [0]


def check(cond, msg):
    if cond:
        OKS[0] += 1
        print('  [ ok ] ' + msg)
    else:
        FAILS.append(msg)
        print('  [FAIL] ' + msg)


print('1) satellite_number_list：顺序对齐、重名不覆盖')
TLE = """\
0 OBJECT F
1 47937U 21022F   26365.773843  .00000000  00000-0  00000-0 0  9990
2 47937  97.0000 100.0000 0010000  90.0000 270.0000 15.00000000    10
0 OBJECT F
1 A0470U 26195F   26365.447951  .00000000  00000-0  00000-0 0  9990
2 A0470  97.0000 100.0000 0010000  90.0000 270.0000 15.00000000    10
"""
sats = sp.parse_tle_text(TLE)
nums = sp.satellite_number_list(sats)
check(len(nums) == len(sats) == 2, '编号列表与卫星列表等长')
check(nums == ['47937', '100470'], '同名两星各自编号不被覆盖：%r' % (nums,))
check(len(sp.satellite_number_map(sats)) == 1,
      '旧字典接口仍可用（但重名时只剩一条，故新代码改用列表）')

print('2) 选择窗口：重名行按编号区分')
names = ['0 OBJECT F', '0 OBJECT F', '0 OBJECT F']
nums = ['100470', '47937', '64053']
dlg = sw.SatelliteSelectDialog(None, names, {'47937'}, nums)
check(dlg.get_selected() == {'47937'}, '按编号回填勾选只勾中对应那一行')

dlg.by_number_chk.setChecked(True)
dlg.search_edit.setText('100470')
app.processEvents()


def visible_rows():
    lw = dlg.list_widget
    return [(dlg._row_names[r], lw.item(r).data(sw._SAT_NUM_ROLE))
            for r in range(lw.count()) if not lw.isRowHidden(r)]


check(visible_rows() == [('0 OBJECT F', '100470')],
      '按编号 100470 只命中一颗，不再冒出同名一串：%r' % (visible_rows(),))
check('匹配 1 / 共 3 颗' in dlg.count_label.text(),
      '计数为匹配 1 / 共 3 颗：%r' % dlg.count_label.text())

dlg.search_edit.setText('OBJECT F')
app.processEvents()
rows = visible_rows()
check(len(rows) == 3 and sorted(n for _name, n in rows) == ['100470', '47937', '64053'],
      '按名称搜出 3 行且各自显示自己的编号：%r' % (rows,))

print('3) 全选 / 全不选逐行独立')
dlg._select_all()
check(dlg.get_selected() == {'100470', '47937', '64053'}, '全选得到 3 个不同编号')
dlg._select_none()
check(dlg.get_selected() == set(), '全不选清空全部')
check(all(dlg._item_of[rid].checkState() == Qt.CheckState.Unchecked for rid in range(3)),
      '三个同名行都处于未勾选')

print('RESULT:', 'OK' if not FAILS else 'FAIL(%d)' % len(FAILS))
sys.exit(1 if FAILS else 0)
