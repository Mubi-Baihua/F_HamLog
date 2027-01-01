# -*- coding: utf-8 -*-
"""冒烟：卫星名称映射（file/sat_name_dict.txt）

覆盖：
  1. 按星历自动生成：格式为「编号=名称」，表头与转发器/TQSL 同风格；
  2. 幂等：重复生成不重复追加、不改已有条目；
  3. 用户改过的名称不被星历原名覆盖；新卫星自动追加；
  4. 名称映射生效：apply_sat_name_map 同时替换元组名与 Satrec.name，
     删除映射后能恢复星历原名；sat_display_name 优先使用映射名；
  5. 对话框（number_key=True）：键列显示编号、保存写回编号、尺寸更大；
  6. 自动生成只针对默认星历缓存路径（临时缓存不写真实映射文件）。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QPushButton, QTableWidgetItem

app = QApplication.instance() or QApplication([])
from f_hamlog import satellite_pred as sp, satellite_window as sw

OKS, FAILS = [0], []


def check(cond, label):
    if cond:
        OKS[0] += 1
        print('  [ ok ]', label)
    else:
        FAILS.append(label)
        print('  [FAIL]', label)


TLE_A = (
    'ISS (ZARYA)\n'
    '1 25544U 98067A   26268.50000000  .00000123  00000-0  10000-3 0  9999\n'
    '2 25544  51.6400 100.0000 0005000  90.0000 270.0000 15.50000000    10\n'
    'ASRTU-1 (RS64S/BJ2CR)\n'
    '1 61781U 24199AY  26268.59897373  .00000123  00000-0  10000-3 0  9999\n'
    '2 61781  97.2827 136.3685 0012345  90.0000 270.0000 15.20000000    10\n'
)
TLE_B = TLE_A + (
    'SAUDISAT-1C (SO-50)\n'
    '1 27607U 02058C   26268.59897373  .00000123  00000-0  10000-3 0  9999\n'
    '2 27607  64.5550 200.0000 0050000 270.0000  90.0000 14.70000000    10\n'
)

TMP = tempfile.mkdtemp(prefix='fhl_satname_')
MAP_PATH = os.path.join(TMP, 'sat_name_dict.txt')
FAKE_TLE = os.path.join(TMP, 'amateur.tle')
with open(FAKE_TLE, 'w', encoding='utf-8') as f:
    f.write(TLE_A)

print('1) 自动生成与表头')
added = sp.update_sat_name_dict_from_tle(TLE_A, MAP_PATH)
check(added == 2, '首次生成写入 2 条（实际 %d）' % added)
txt = sp._read_text(MAP_PATH)
check(txt.splitlines()[0] == '# 卫星名称映射表', '表头标题与其它映射表同风格')
check('# 格式：卫星编号(NORAD ID)=卫星名称' in txt, '格式说明使用「编号(NORAD ID)=卫星名称」')
check('# 例如：25544=ISS (ZARYA)' in txt, '示例行的键是编号（不再用卫星名做键）')
check('25544=ISS (ZARYA)' in txt and '61781=ASRTU-1 (RS64S/BJ2CR)' in txt,
      '条目为「编号=星历原名」')

print('2) 幂等 & 保留用户改名 & 追加新卫星')
check(sp.update_sat_name_dict_from_tle(TLE_A, MAP_PATH) == 0, '重复生成不新增条目')
check(sp._read_text(MAP_PATH) == txt, '重复生成文件内容不变')
with open(MAP_PATH, 'w', encoding='utf-8') as f:
    f.write(txt.replace('25544=ISS (ZARYA)', '25544=国际空间站'))
check(sp.update_sat_name_dict_from_tle(TLE_B, MAP_PATH) == 1, '新卫星只追加 1 条')
txt2 = sp._read_text(MAP_PATH)
check('25544=国际空间站' in txt2, '用户改过的名称不被星历原名覆盖')
check('27607=SAUDISAT-1C (SO-50)' in txt2, '新加入的卫星自动补进映射')

print('3) 名称映射生效与可恢复')
sp.SAT_NAME_DICT_PATH = MAP_PATH
sats = sp.parse_tle_text(TLE_A)
mapped = sp.apply_sat_name_map(sats, MAP_PATH)
check([n for n, _ in mapped] == ['国际空间站', 'ASRTU-1 (RS64S/BJ2CR)'],
      '映射后的名称替换星历原名：%r' % [n for n, _ in mapped])
check(all(sat.name == n for n, sat in mapped), 'Satrec.name 同步为映射名（预测/记录都跟随）')
with open(FAKE_TLE, 'w', encoding='utf-8') as f:
    f.write(TLE_A.replace('27607', '61781'))
# sat_display_name 需要索引指向假星历
_bak_index = sp._sat_index_cache.get('key')
_bak_tle = sp.TLE_CACHE
sp.TLE_CACHE = FAKE_TLE
sp._sat_index_cache['key'] = None
check(sp.sat_display_name('25544') == '国际空间站', 'sat_display_name 优先返回映射名')
check(sp.sat_display_name('61781') == 'ASRTU-1 (RS64S/BJ2CR)', '未改名的卫星显示星历原名')
# 删除映射条目 → 能恢复星历原名（不能停留旧映射名）
with open(MAP_PATH, 'w', encoding='utf-8') as f:
    f.write('# 卫星名称映射表\n')
reverted = sp.apply_sat_name_map(mapped, MAP_PATH)
check([n for n, _ in reverted] == ['ISS (ZARYA)', 'ASRTU-1 (RS64S/BJ2CR)'],
      '删掉映射后恢复星历原名：%r' % [n for n, _ in reverted])
check(all(sat.name == n for n, sat in reverted), 'Satrec.name 同步恢复')

print('4) 对话框：键为编号、尺寸更大、保存写回')
with open(MAP_PATH, 'w', encoding='utf-8') as f:
    f.write(sp.SAT_NAME_DICT_HEADER + '\n25544=ISS (ZARYA)\n61781=ASRTU-1 (RS64S/BJ2CR)\n')
dlg = sw.DictEditorDialog(None, '编辑卫星名称映射', MAP_PATH,
                          ['卫星编号', '卫星名称'], value_delimiter=None,
                          number_key=True, header=sp.SAT_NAME_DICT_HEADER,
                          size=(900, 640))
dlg.show()
app.processEvents()
check((dlg.width(), dlg.height()) == (900, 640),
      '名称映射对话框更大（实际 %dx%d）' % (dlg.width(), dlg.height()))
check([dlg.table.horizontalHeaderItem(c).text() for c in range(2)]
      == ['卫星编号', '卫星名称'], '列为「卫星编号 / 卫星名称」')
check([dlg.table.item(r, 0).text() for r in range(dlg.table.rowCount())]
      == ['25544', '61781'], '键列直接显示编号（不换成卫星名）')
check('使用记事本编辑' in {b.text() for b in dlg.findChildren(QPushButton)},
      '保留「使用记事本编辑」按钮')
dlg.table.setItem(0, 1, QTableWidgetItem('国际空间站'))
dlg.table.setItem(1, 0, QTableWidgetItem('061781'))
dlg.table.setItem(1, 1, QTableWidgetItem('希望一号'))
_orig_info = sw.QMessageBox.information
sw.QMessageBox.information = staticmethod(lambda *a, **k: None)
try:
    dlg._save()
finally:
    sw.QMessageBox.information = _orig_info
app.processEvents()
saved = sp._read_text(MAP_PATH)
check('25544=国际空间站' in saved, '保存后值列写入新名称')
check('61781=希望一号' in saved and '061781' not in saved,
      '保存时键统一为规范编号（前导 0 去掉）')
check(saved.startswith('# 卫星名称映射表'), '原有表头保持')
dlg.close()

print('5) 自动生成只在默认星历缓存路径触发')
_orig_app_path = sp.app_path
_orig_map = sp.SAT_NAME_DICT_PATH
AUTO_DIR = tempfile.mkdtemp(prefix='fhl_satname_auto_')
AUTO_TLE = os.path.join(AUTO_DIR, 'amateur.tle')
AUTO_MAP = os.path.join(AUTO_DIR, 'sat_name_dict.txt')
sp.SAT_NAME_DICT_PATH = AUTO_MAP
sp.app_path = lambda rel: AUTO_TLE if rel.replace('\\', '/') == 'file/amateur.tle' else _orig_app_path(rel)
try:
    n1 = sp._auto_update_sat_name_dict(os.path.join(TMP, 'other_cache.tle'), TLE_A)
    check(n1 == 0 and not os.path.exists(AUTO_MAP), '临时缓存路径不写默认映射文件')
    n2 = sp._auto_update_sat_name_dict(AUTO_TLE, TLE_A)
    check(n2 == 2 and os.path.exists(AUTO_MAP), '默认星历路径自动生成映射文件')
    check('25544=ISS (ZARYA)' in sp._read_text(AUTO_MAP), '自动生成的内容来自星历')
finally:
    sp.app_path = _orig_app_path
    sp.SAT_NAME_DICT_PATH = _orig_map
    sp.TLE_CACHE = _bak_tle
    sp._sat_index_cache['key'] = _bak_index

print('---')
print('通过 %d 项，失败 %d 项' % (OKS[0], len(FAILS)))
print('RESULT:', 'ALL_OK' if not FAILS else 'FAIL')
sys.exit(1 if FAILS else 0)
