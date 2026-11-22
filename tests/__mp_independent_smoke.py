# -*- coding: utf-8 -*-
"""多人日志管理窗口「独立顶层窗口」冒烟：

1) 管理窗口 parent 为 None（不依附项目窗口）；
2) 带 Window 标志 + 最小化按钮，可正常最小化；
3) 重复点击菜单复用同一实例；
4) 项目窗口 close 后，管理窗口被主动收掉（deleteLater），不留孤儿窗口/定时器。

离屏运行；不触碰用户真实数据。
"""
import os
import sys
import tempfile

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_DIR)
sys.path.insert(0, os.path.join(PROJECT_DIR, 'src'))
os.chdir(PROJECT_DIR)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

# 用临时空项目，避免打开默认加密项目弹密钥框挂死
_TMP = tempfile.mkdtemp(prefix='fhl_mp_')
_TMP_FHL = os.path.join(_TMP, 'mp.fhl')

from PySide6 import QtWidgets
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QMainWindow

from f_hamlog import project

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

results = []


def ok(name, cond, detail=''):
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f'  -> {detail}' if detail else ''), flush=True)


win = QMainWindow()
project.main(win, filee=[], save_path=_TMP_FHL)

# 找到「多人日志管理」菜单动作
act = None
for m in win.menuBar().actions():
    if m.text() == '多人日志':
        for a in m.menu().actions():
            if a.text() == '多人日志管理':
                act = a
ok('菜单动作找到', act is not None)
act.trigger()

dlg = getattr(win, '_mp_dialog', None)
ok('管理窗口已创建', dlg is not None)
ok('parent 为 None（独立窗口）', dlg.parent() is None,
   f'parent={dlg.parent()}')
flags = dlg.windowFlags()
ok('含 Qt.Window 顶层标志', bool(flags & Qt.Window), f'flags={int(flags)}')
ok('含最小化按钮', bool(flags & Qt.WindowMinimizeButtonHint), f'flags={int(flags)}')
ok('非模态', dlg.windowModality() == Qt.NonModal)

# 二次触发复用同一实例
act.trigger()
ok('二次触发复用同一实例', getattr(win, '_mp_dialog', None) is dlg)

# 确认定时器存在（用于验证关闭后被停掉/回收）
timers = dlg.findChildren(QTimer)
ok('管理窗口带刷新定时器', len(timers) >= 1, f'count={len(timers)}')

# 关闭项目窗口 → 管理窗口应被 close + deleteLater
# 项目窗口无未保存变化，关闭守卫应直接放行
win.close()
app.processEvents()
ok('项目窗口已关闭', win.isVisible() is False)
ok('管理窗口引用已清空', getattr(win, '_mp_dialog', None) is None)
app.processEvents()
# deleteLater 生效后 C++ 对象被删，正是期望结果：用 project._qt_alive 判活
ok('管理窗口已被销毁回收', not project._qt_alive(dlg))

print(f"\nSUMMARY {sum(results)}/{len(results)}", flush=True)
sys.exit(0 if all(results) else 1)
