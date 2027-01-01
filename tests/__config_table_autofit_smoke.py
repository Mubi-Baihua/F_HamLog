# -*- coding: utf-8 -*-
"""冒烟：三张配置表（转发器 / TQSL 映射 / 地图标记点）按内容自动设置列宽。"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QTableWidgetItem

app = QApplication.instance() or QApplication(sys.argv)

from f_hamlog import satellite_window as sw
from f_hamlog import satellite_map_window as smw

FAILS = []


def check(cond, msg):
    print(('  [ ok ] ' if cond else '  [FAIL] ') + msg)
    if not cond:
        FAILS.append(msg)


tmp = tempfile.mkdtemp(prefix='fhl_colfit_')
radio = os.path.join(tmp, 'radio.txt')
with open(radio, 'w', encoding='utf-8') as f:
    f.write('61781=435.4,145.85,FM\n25544=437.8,145.99,FM\n')

radio_dlg = sw.DictEditorDialog(
    None, '编辑卫星转发器', radio, ['卫星名', '下行频率', '上行频率', '模式'], ',')
radio_dlg.show()
app.processEvents()
fm = QFontMetrics(radio_dlg.table.font())
need0 = fm.horizontalAdvance('ASRTU-1 (RS64S/BJ2CR)')
w0 = radio_dlg.table.columnWidth(0)
check(w0 >= need0, '转发器表首列宽 >= 最长卫星名所需宽度（%d >= %d）' % (w0, need0))
check(all(radio_dlg.table.columnWidth(c) >= 80 for c in range(4)),
      '转发器表各列不小于最小宽度 80')
check(radio_dlg.table.columnWidth(0) > 100, '不再使用默认 100px 截断长卫星名')

tqsl = os.path.join(tmp, 'tqsl.txt')
with open(tqsl, 'w', encoding='utf-8') as f:
    f.write('27607=SO-50\n61781=AO-123\n')
tqsl_dlg = sw.DictEditorDialog(None, '编辑 TQSL/LoTW 映射', tqsl,
                               ['卫星显示名', 'LoTW 认可名'], None)
tqsl_dlg.show()
app.processEvents()
need_t = max(fm.horizontalAdvance('卫星显示名'), fm.horizontalAdvance('SAUDISAT-1C (SO-50)'))
check(tqsl_dlg.table.columnWidth(0) >= need_t,
      'TQSL 映射表首列宽 >= 内容宽度（%d >= %d）' % (tqsl_dlg.table.columnWidth(0), need_t))

# 编辑后自动重新适配
old_w = radio_dlg.table.columnWidth(0)
radio_dlg.table.setItem(0, 0, QTableWidgetItem('这是一个很长的卫星名称用来验证编辑后自动加宽'))
app.processEvents()
check(radio_dlg.table.columnWidth(0) > old_w,
      '编辑单元格后列宽自动变宽（%d -> %d）' % (old_w, radio_dlg.table.columnWidth(0)))

markers = [{'name': '家', 'lat': 39.9, 'lon': 116.4, 'color': '#ff0000'},
           {'name': '很长很长很长很长的标记点名称', 'lat': -33.8688, 'lon': 151.2093,
            'color': '#00aa88'}]
m_dlg = smw.MarkerManageDialog(None, markers)
m_dlg.show()
app.processEvents()
need_m = fm.horizontalAdvance('很长很长很长很长的标记点名称')
check(m_dlg.table.columnWidth(0) >= need_m,
      '标记点表名称列宽 >= 最长名称所需宽度（%d >= %d）'
      % (m_dlg.table.columnWidth(0), need_m))
check(m_dlg.table.columnWidth(0) > m_dlg.table.columnWidth(1),
      '标记点表按各列内容分别定宽，不再五列等分（Stretch）')
check(all(m_dlg.table.columnWidth(c) >= 80 for c in range(5)),
      '标记点表各列不小于最小宽度 80')

# 标记点编辑后仍同步网格/经纬度并自动适配
m_dlg.table.setItem(1, 1, QTableWidgetItem('QF56od'))
app.processEvents()
check(m_dlg.table.item(1, 2).text().startswith('-33.85'),
      '修改网格仍自动换算纬度（%s）' % m_dlg.table.item(1, 2).text())
check(m_dlg.table.columnWidth(2) >= fm.horizontalAdvance(m_dlg.table.item(1, 2).text()),
      '换算出的坐标变长后列宽随之增大')

for d in (radio_dlg, tqsl_dlg, m_dlg):
    d.close()

print('RESULT:', 'OK' if not FAILS else 'FAIL(%d)' % len(FAILS))
sys.exit(1 if FAILS else 0)
