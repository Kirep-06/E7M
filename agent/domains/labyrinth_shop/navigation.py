import time

import cv2

from agent.core.agent_common import _ControllerActionFailed
from agent.core.click_budget import ClickBudget
from agent.core.weak_net import ActionOutcome

from .frame import click, frames
from .purchase import shop


def select_region(run):
    region = ClickBudget(3, 1.1)
    last_seen = time.monotonic()
    for f in frames(run, 8):
        if run.context.tasker.stopping:
            return False
        now = time.monotonic()
        label = f.box('OCR_LabyrinthRegion1')
        selected = f.box('Find_LabyrinthRegionSelected')
        if label or selected:
            f.screen.net.mark_progress()
            last_seen = now
        if label and selected:
            dy = selected[1] + selected[3] / 2 - label[1] - label[3] / 2
            if 20 <= dy <= 130:
                return click(f, f.box('OCR_LabyrinthDetail'))
        if label and region.ready(f):
            if f.screen.dispatch_box(f.frame, label, max_age=None) is not ActionOutcome.DEFERRED:
                region.record_sent(f.screen.clock)
            continue
        if now - last_seen >= 1.2:
            net = run._handle_network_popup(f)
            if net == 'limit':
                return False
            if net == 'handled':
                last_seen = time.monotonic()
    run.fail('未能确认选中 1 区域')
    return False


def _step_auto_battle(guard, frame):
    def off_box(check):
        return check.box('Find_LabAutoBattleOff')

    return guard.step_frame(
        frame.screen, frame, battle_ready=True, battle_ending=False,
        find_off_box=off_box,
        click_box=lambda box: frame.dispatch_box(box, off_box),
    )


def _inside_labyrinth(f):
    return f.box('Find_LabMoraleSmiley') or f.box('OCR_LabMapClose') or f.box('OCR_LabSkip') or f.shop_title()


def _start_button(f):
    if not _inside_labyrinth(f):
        return f.box('OCR_LabBattleStart')


def explore(run):
    acted = None
    last_action = time.monotonic()
    last_matched = last_action
    teleport_done_at = 0.0
    w_seen_at = 0.0
    merchant_seen = False
    start_clicked = False
    last_bag_check = 0.0
    for f in frames(run, 95):
        now = time.monotonic()
        # 阶段 1：尚未确认进入迷宫前，持续检查准备战斗页；命中局内/过场标志后再置 entered。
        if not run.entered:
            if _inside_labyrinth(f):
                f.screen.net.mark_progress()
                run.entered = True
            else:
                if start_clicked and now - last_action >= 0.8 and now - last_bag_check >= 1.2:
                    last_bag_check = now
                    if f.box('OCR_BattleBagFull'):
                        f.screen.net.mark_progress()
                        dismiss = f.box('OCR_BattleBagDismiss')
                        if dismiss:
                            click(f, dismiss)
                        run.fail('装备或英雄背包已满')
                        break
                start = f.box('OCR_LabBattleStart')
                if start:
                    f.screen.net.mark_progress()
                    last_matched = now
                    if not start_clicked:
                        outcome = f.dispatch_box(start, _start_button)
                        if outcome is ActionOutcome.DEFERRED:
                            continue
                        if outcome is ActionOutcome.UNCERTAIN:
                            run.fail('点击迷宫战斗开始失败')
                            break
                        start_clicked = True
                        acted, last_action = 'start', now
                    continue
                if not start_clicked and now - last_action > 1.2 and f.box('OCR_LabyrinthDetail'):
                    f.screen.net.mark_progress()
                    last_matched = now
                    click(f, f.box('OCR_LabyrinthDetail'))
                    acted, last_action = 'detail_retry', now
                    continue
                if now - last_matched >= 1.2:
                    net = run._handle_network_popup(f)
                    if net == 'limit':
                        break
                    if net == 'handled':
                        last_matched = time.monotonic()
                continue

        # 阶段 2：已进迷宫且已传送，高频热路径为商店 / 商人房 / 走廊遇怪 / 房间向西走。
        if run.teleported:
            landing_arrow = None
            if not run.teleport_landed:
                if now - teleport_done_at > 20:
                    run.fail('传送后未能确认进入目标房间')
                    break
                arrow = f.box('Find_LabMoveLeftArrow')
                if not arrow and not f.box('Find_LabRoomMarkerW'):
                    if now - last_matched >= 1.5:
                        net = run._handle_network_popup(f)
                        if net == 'limit':
                            break
                        if net == 'handled':
                            last_matched = time.monotonic()
                    continue
                if (run.pre_teleport_crop is None
                        or cv2.absdiff(run.pre_teleport_crop, f.image[260:860, 420:1500]).mean() < 12
                        or not f.box('Find_LabMoraleSmiley') or f.box('OCR_LabMapClose')
                        or f.box('Find_LabTeleportConfirmButton') or f.box('OCR_LabDialogConfirm')):
                    continue
                run.teleport_landed = True
                landing_arrow = arrow
            if f.shop_title():
                shop(run, f)
                return
            body = f.box('Find_LabMerchantBody')
            if body:
                run.auto_battle.interrupt()
                f.screen.net.mark_progress()
                last_matched = now
                merchant_seen = True
                # 刚进商人房首击可能被进房动画吞掉，0.45s 幂等快补点，商店一开即切走。
                if acted != 'merchant' or now - last_action > 0.45:
                    click(f, body)
                    acted, last_action = 'merchant', now
                continue
            if merchant_seen:
                run.auto_battle.interrupt()
                # 已经到商人房，不再误点 W/左箭头离开；若短时未打开商店则直接快补点或用标签兜底。
                if now - last_action > 0.45:
                    tag = f.box('OCR_LabMerchant')
                    if tag:
                        f.screen.net.mark_progress()
                        last_matched = now
                        f.screen.click_at(f.frame, int(tag[0] + tag[2] / 2), int(tag[1] + tag[3] + 120))
                        acted, last_action = 'merchant', now
                        continue
                if now - last_matched >= 1.5:
                    net = run._handle_network_popup(f)
                    if net == 'limit':
                        break
                    if net == 'handled':
                        last_matched = time.monotonic()
                continue
            if f.box('Find_LabBattleHourglass'):
                f.screen.net.mark_progress()
                last_matched = now
                w_seen_at = 0.0
                # 战斗期间刷新动作计时，避免清怪刚结束回到走廊就误触发左箭头兜底长按。
                last_action = now
                _step_auto_battle(run.auto_battle, f)
                continue
            if landing_arrow or f.box('Find_LabMoraleSmiley'):
                f.screen.net.mark_progress()
                last_matched = now
                # 先确保右上角自动模式 A 开启：开启后点一次 W 即可自动走完整条走廊并清怪直达胡奇。
                if not landing_arrow and _step_auto_battle(run.auto_battle, f):
                    acted, last_action = 'auto_battle', f.screen.clock()
                    continue
                w_marker = None if landing_arrow else f.box('Find_LabRoomMarkerW')
                if w_marker:
                    # 已走过走廊后再出现 W，先观察 0.45s 确认非商人房（避免刚进商人房就把 W 点走）。
                    if run.walks > 0:
                        if w_seen_at == 0.0:
                            w_seen_at = now
                            continue
                        if now - w_seen_at < 0.45:
                            continue
                    if acted not in ('walk_w', 'walk_left') or now - last_action > 2.0:
                        if run.walks >= 10:
                            run.fail('向西行走后未到商人房')
                            break
                        click(f, w_marker)
                        run.walks += 1
                        w_seen_at = 0.0
                        acted, last_action = 'walk_w', now
                    continue
                w_seen_at = 0.0
                # A 已确认开启时自动走完走廊，仅在停滞超过 5.0s 时用银色左箭头兜底推进。
                left_cd = 5.0 if run.auto_battle.confirmed_on else 2.5
                left_arrow = landing_arrow or f.box('Find_LabMoveLeftArrow')
                if left_arrow and (acted not in ('walk_w', 'walk_left') or now - last_action > left_cd):
                    if run.walks >= 10:
                        run.fail('向西行走后未到商人房')
                        break
                    cx = int(left_arrow[0] + left_arrow[2] / 2)
                    cy = int(left_arrow[1] + left_arrow[3] / 2)
                    if not f.screen.swipe(f.frame, cx, cy, cx, cy, 1000):
                        raise _ControllerActionFailed("迷宫滑动未确认发送成功")
                    run.walks += 1
                    acted, last_action = 'walk_left', time.monotonic()
                continue
            run.auto_battle.interrupt()
            if now - last_matched >= 1.2:
                net = run._handle_network_popup(f)
                if net == 'limit':
                    break
                if net == 'handled':
                    last_matched = time.monotonic()
            continue

        # 阶段 3：刚点出口 pin 等待传送确认框，确认成功后只轮询落地证据。
        if run.teleport_armed:
            if f.teleport_title():
                f.screen.net.mark_progress()
                last_matched = now
                confirm = f.box('Find_LabTeleportConfirmButton') or f.box('OCR_LabDialogConfirm')
                if confirm:
                    if not click(f, confirm):
                        run.fail('点击传送确认失败')
                        break
                    run.teleported = True
                    run.teleport_armed = False
                    teleport_done_at = time.monotonic()
                    last_matched = teleport_done_at
                continue
            cancel = f.dialog_cancel()
            confirm = f.box('Find_LabTeleportConfirmButton') or f.box('OCR_LabDialogConfirm')
            if cancel and confirm:
                click(f, cancel)
                run.teleport_armed = False
                run.fail('出现未知双按钮弹窗')
                break

        # 通用分支：弹窗安全兜底 -> 战斗 -> 地图 -> 房间开图 -> 跳过剧情。
        if f.buy_title():
            click(f, f.dialog_cancel())
            run.fail('出现未授权购买弹窗')
            break
        if f.teleport_title():
            f.screen.net.mark_progress()
            last_matched = now
            cancel = f.dialog_cancel()
            if cancel:
                click(f, cancel)
            acted, last_action = 'teleport_cancel', now
            continue
        if f.pause_title():
            run.fail('意外进入暂停菜单')
            break
        if f.box('Find_LabBattleHourglass'):
            run.fail('遇到真实战斗')
            break
        if f.box('OCR_LabMapClose'):
            f.screen.net.mark_progress()
            last_matched = now
            if acted == 'pin' and now - last_action < 2.5:
                continue
            if acted == 'drag' and now - last_action < 0.45:
                continue
            pin = f.box('Find_LabMapPinMerchant')
            if pin:
                x, y = int(pin[0] + pin[2] / 2 + 171), int(pin[1] + pin[3] / 2 - 159)
                if 20 <= x < 1130 and 35 <= y < 1030:
                    f.screen.click_at(f.frame, x, y)
                    run.teleport_armed = True
                    acted, last_action = 'pin', now
                    continue
                # 蓝松鼠已露头但出口传送点仍在视口外，按缺失方向继续微拖地图。
                if run.drags < 3 and (acted != 'drag' or now - last_action > 0.5):
                    dx = 260 if x < 20 else (-260 if x >= 1130 else 0)
                    dy = 280 if y < 35 else (-240 if y >= 1030 else 0)
                    sx, sy = 450, 420
                    if not f.screen.swipe(f.frame, sx, sy, sx + dx, sy + dy, 350):
                        raise _ControllerActionFailed("迷宫滑动未确认发送成功")
                    run.drags += 1
                    acted, last_action = 'drag', now
                    continue
                run.fail(f'出口传送点超出地图范围（target=({x},{y})）')
                break
            elif run.drags < 3 and (acted != 'drag' or now - last_action > 0.5):
                if not f.screen.swipe(f.frame, 220, 400, 780, 920, 400):
                    raise _ControllerActionFailed("迷宫滑动未确认发送成功")
                run.drags += 1
                acted, last_action = 'drag', now
            elif run.drags >= 3 and now - last_action > 0.5:
                click(f, f.box('OCR_LabMapClose'))
                run.fail('地图未找到商人标记')
                break
            continue
        if f.box('Find_LabMoraleSmiley'):
            f.screen.net.mark_progress()
            last_matched = now
            if not run.teleported and (acted != 'map' or now - last_action > 2.5):
                # 开地图前记录出发房间中心画面快照，用于传送后验证是否真正切到新房间。
                run.pre_teleport_crop = f.image[260:860, 420:1500].copy()
                button = f.box('Find_LabMapButton')
                if button:
                    click(f, button)
                    acted, last_action = 'map', now
                else:
                    crop = f.image[0:188, 0:260]
                    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
                    if ((hsv[:, :, 0] >= 95) & (hsv[:, :, 0] <= 135) & (hsv[:, :, 1] >= 60)).mean() >= 0.15:
                        f.screen.click_at(f.frame, 100, 80)
                        acted, last_action = 'map', now
            continue
        skip = f.box('OCR_LabSkip')
        if skip and (acted != 'skip' or now - last_action > 2.0):
            f.screen.net.mark_progress()
            last_matched = now
            click(f, skip)
            acted, last_action = 'skip', now
            continue
        if now - last_matched >= 2.5:
            net = run._handle_network_popup(f)
            if net == 'limit':
                break
            if net == 'handled':
                last_matched = time.monotonic()
    if not run.blocked and not run.done and not run.limit:
        run.fail('迷宫状态等待超时')
