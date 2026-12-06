import gc
import re
import time

import cv2
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

from auto_battle import AutoBattleGuard
from agent_common import _ControllerActionFailed, _parse_param
from network_recovery import NET_OK, NET_RECOVERED_HOME, NET_RECOVERED_INPLACE, _recover_network
from weak_net import ActionOutcome, FrameSession, OperationStatus, PendingOperation


class Frame:
    def __init__(self, screen, frame):
        self.screen, self.frame = screen, frame
        self.context, self.image = screen.context, frame.image
        self.captured_at = frame.captured_at
        self.cache = {}

    def dispatch_box(self, box, reverify):
        return self.screen.dispatch_box(
            self.frame, box, reverify=lambda fresh: reverify(Frame(self.screen, fresh)),
        )

    def result(self, node, roi=None, kind='OCR'):
        key = (node, tuple(roi) if roi else None)
        if key not in self.cache:
            override = {node: {'recognition': {'type': kind, 'param': {'roi': list(roi)}}}} if roi else {}
            self.cache[key] = self.context.run_recognition(node, self.image, override)
        return self.cache[key]

    def visible(self, node, roi=None, kind='OCR'):
        r = self.result(node, roi, kind)
        return bool(r and r.hit)

    def boxes(self, node, roi=None, kind='OCR'):
        r = self.result(node, roi, kind)
        if not r or not r.hit:
            return []
        return [m.box for m in r.filtered_results if hasattr(m, 'box') and m.box is not None]

    def box(self, node, roi=None, kind='OCR'):
        r = self.result(node, roi, kind)
        if not r or not r.hit:
            return None
        if getattr(r, 'box', None) is not None:
            return r.box
        boxes = self.boxes(node, roi, kind)
        return boxes[0] if boxes else None

    def words_with_boxes(self, node, roi):
        r = self.result(node, roi)
        return [(re.sub(r'\s+', '', m.text), m.box) for m in r.filtered_results] if r and r.hit else []

    def words(self, node, roi):
        return [text for text, _ in self.words_with_boxes(node, roi)]

    def number(self, roi):
        words = self.words('OCR_LabNumber', roi)
        if len(words) != 1:
            return None
        text = words[0].replace(',', '').replace('，', '')
        return int(text) if text.isdecimal() else None

    def balance(self):
        icon = self.box('Find_LabGold')
        if not icon:
            return None
        x = icon[0] + icon[2]
        sky = self.box('Find_LabSkystone')
        right = sky[0] - 4 if sky and sky[0] > x + 40 else min(1920, x + 210)
        return self.number((x, 12, max(1, right - x), 72))

    def white(self, box):
        x, y, w, h = map(int, box)
        if x < 0 or y < 0 or x + w > 1920 or y + h > 1050:
            return False
        crop = self.image[y:y+h, x:x+w]
        return crop.size > 0 and int((crop.max(axis=2) >= 200).sum()) >= 400

    def shop_title(self, ocr_fallback=False):
        return self.box('Find_LabShopTitle') or (self.box('OCR_LabShopTitle') if ocr_fallback else None)

    def pause_title(self):
        return self.box('Find_LabPauseTitle') or self.box('OCR_LabPauseTitle')

    def giveup_button(self):
        return self.box('Find_LabGiveupButton') or self.box('OCR_LabGiveupButton')

    def giveup_finish(self):
        return self.box('Find_LabGiveupDialogFinish') or self.box('OCR_LabGiveupFinish')

    def teleport_title(self):
        return self.box('Find_LabTeleportTitle') or self.box('OCR_LabTeleportTitle')

    def buy_title(self):
        return self.box('Find_LabBuyDialogTitle') or self.box('OCR_LabBuyDialogTitle')

    def dialog_confirm(self):
        return self.box('Find_LabBuyDialogConfirm') or self.box('Find_LabTeleportConfirmButton') or self.box('OCR_LabDialogConfirm')

    def dialog_cancel(self):
        return self.box('Find_LabBuyDialogCancel') or self.box('Find_LabTeleportCancelButton') or self.box('OCR_LabDialogCancel')


def frames(context, seconds, interval=0.08):
    screen = FrameSession(context, _ControllerActionFailed)
    for frame in screen.poll_frames(seconds, interval):
        yield Frame(screen, frame)


def click(context, box):
    if box is None or context.tasker.stopping:
        return False
    cx = int(box[0] + box[2] // 2)
    cy = int(box[1] + box[3] // 2)
    return bool(context.tasker.controller.post_click(cx, cy).wait().succeeded)


@AgentServer.custom_action('labyrinth_shop_core')
class LabyrinthShop(CustomAction):
    ENTRY_NODES = ('LabyrinthOpenBattle', 'LabyrinthOpenCard', 'LabyrinthOpenCastle', 'LabyrinthSelectRegion')
    MAX_ENTRY_RETRIES = 2

    def run(self, context, argv):
        self.context = context
        self.params = _parse_param(argv.custom_action_param)
        self.blocked = None
        self.entered = self.done = self.limit = self.teleported = self.teleport_armed = False
        self.auto_battle = AutoBattleGuard(
            cooldown=0.8, stability_box=(1656, 18, 70, 62), confirm_on_motion=True,
        )
        self.pending = None
        self.teleport_landed = False
        self.pre_teleport_crop = None
        self.last_net_check = 0.0
        self.count = self.scrolls = self.drags = self.walks = self.net_recoveries = 0
        self.max_purchases = self.params.get('max_purchases', 0)
        if not isinstance(self.max_purchases, int) or isinstance(self.max_purchases, bool) or self.max_purchases < 0:
            self.blocked = 'max_purchases 参数无效'
        try:
            if not self.blocked and self.select_region():
                self.explore()
        except _ControllerActionFailed as error:
            self.fail(str(error))
        finally:
            if self.pending is not None:
                print(self.pending.log())
                home = False
            else:
                home = self.exit_home()
            self.pre_teleport_crop = None
            self.auto_battle = None
            self.context = None
            gc.collect()
        if self.blocked:
            print('[LabyrinthShop] ' + self.blocked)
        elif self.limit:
            print(f'[LabyrinthShop] 已达本次购买上限（{self.count} 件），安全退出')
        else:
            print(f'[LabyrinthShop] 迷宫商店巡检完成，共购买 {self.count} 件')
        return bool(home and not context.tasker.stopping and not self.blocked and (self.done or self.limit))

    def fail(self, message):
        if not self.blocked:
            self.blocked = message

    def _handle_network_popup(self, f, *, allow_home=False):
        """零正常热路径开销的网络弹窗兜底：仅在主态失配且距上次探测 >= 1.5s 时调用；超限即明确失败停止。"""
        if self.pending is not None:
            return None
        now = time.monotonic()
        if now - self.last_net_check < 1.5:
            return None
        self.last_net_check = now
        if self.net_recoveries >= 3:
            self.fail('网络断线弹窗恢复超限')
            return 'limit'
        try:
            status = _recover_network(self.context, f.image)
        except RuntimeError as error:
            self.fail(f'网络恢复动作失败：{error}')
            return 'limit'
        if status == NET_OK:
            return None
        self.net_recoveries += 1
        self.auto_battle.interrupt()
        if status == NET_RECOVERED_INPLACE:
            return 'handled'
        if status == NET_RECOVERED_HOME:
            self.entered = False
            if allow_home:
                return 'home'
            self.fail('网络恢复后已回到大厅，迷宫流程中断')
        else:
            self.fail('网络恢复失败')
        return 'limit'

    def select_region(self):
        stage = None
        reentries = 0
        selecting = False
        region_clicks = 0
        last_click = float('-inf')
        deadline = time.monotonic() + 8
        probe_home_at = float('inf')
        region_node = self.ENTRY_NODES[-1]
        for f in frames(self.context, 8 + (self.MAX_ENTRY_RETRIES + 1) * 40):
            if self.context.tasker.stopping:
                return False
            now = time.monotonic()
            if now >= deadline:
                break
            label = f.box('OCR_LabyrinthRegion1') if selecting else None
            selected = f.box('Find_LabyrinthRegionSelected') if selecting else None
            current = len(self.ENTRY_NODES) - 1 if label else self._entry_stage(f, stage)
            if current is None:
                at_home = f.captured_at >= probe_home_at and f.visible('HomeFlag')
                net = None if at_home else self._handle_network_popup(f, allow_home=True)
                if net == 'limit':
                    return False
                if at_home or net == 'home':
                    if reentries >= self.MAX_ENTRY_RETRIES:
                        self.fail('回到大厅后重进迷宫超过上限')
                        return False
                    reentries += 1
                    stage = 0
                    selecting = False
                    region_clicks = 0
                    last_click = float('-inf')
                    probe_home_at = float('inf')
                    deadline = time.monotonic() + 8
                continue
            stage = current
            node = self.ENTRY_NODES[stage]
            if node != region_node:
                dy = 80 if node == 'LabyrinthOpenCard' else 0

                def target(check):
                    box = check.box(node)
                    if box is not None:
                        x, y, w, h = box
                        return x, y + dy, w, h
                    return None

                if f.dispatch_box(target(f), target) is not ActionOutcome.DEFERRED:
                    stage += 1
                    deadline = time.monotonic() + 10
                    probe_home_at = time.monotonic() + 0.7
                continue

            if not selecting:
                selecting = True
                deadline = now + 8
                probe_home_at = f.captured_at
                label = f.box('OCR_LabyrinthRegion1')
                selected = f.box('Find_LabyrinthRegionSelected')
            if self._region_selected(label, selected):
                def selected_target(check):
                    detail = check.box(region_node)
                    if detail and self._region_selected(
                        check.box('OCR_LabyrinthRegion1'), check.box('Find_LabyrinthRegionSelected'),
                    ):
                        return detail
                    return None

                detail = f.box(region_node)
                if detail is not None and f.dispatch_box(detail, selected_target) is not ActionOutcome.DEFERRED:
                    return True
                continue
            if label and region_clicks < 3 and now - last_click >= 1.1:
                if f.dispatch_box(label, lambda check: (
                    check.box('OCR_LabyrinthRegion1') if check.box(region_node) else None
                )) is not ActionOutcome.DEFERRED:
                    region_clicks += 1
                    last_click = time.monotonic()
        self.fail('未能进入迷宫并确认选中 1 区域')
        return False

    def _entry_stage(self, frame, expected):
        stages = range(len(self.ENTRY_NODES) - 1, -1, -1) if expected is None else (expected,)
        return next((stage for stage in stages if frame.box(self.ENTRY_NODES[stage]) is not None), None)

    @staticmethod
    def _region_selected(label, selected):
        if label and selected:
            dy = selected[1] + selected[3] / 2 - label[1] - label[3] / 2
            return 20 <= dy <= 130
        return False

    def _step_auto_battle(self, frame):
        def off_box(check):
            return check.box('Find_LabAutoBattleOff')

        return self.auto_battle.step(
            frame.image, battle_ready=True, battle_ending=False,
            find_off_box=lambda _: off_box(frame),
            click_box=lambda box: frame.dispatch_box(box, off_box),
            is_stopping=lambda: self.context.tasker.stopping,
            captured_at=frame.captured_at, clock=frame.screen.clock,
        )

    def explore(self):
        acted = None
        last_action = time.monotonic()
        last_matched = last_action
        teleport_done_at = 0.0
        teleport_landed_at = 0.0
        w_seen_at = 0.0
        merchant_seen = False
        start_clicked = False
        for f in frames(self.context, 95):
            now = time.monotonic()
            # 阶段 1：尚未确认进入迷宫前，持续检查准备战斗页；命中局内/过场标志后再置 entered。
            if not self.entered:
                if f.box('Find_LabMoraleSmiley') or f.box('OCR_LabMapClose') or f.box('OCR_LabSkip') or f.shop_title():
                    self.entered = True
                else:
                    start = f.box('OCR_LabBattleStart')
                    if start:
                        last_matched = now
                        if not start_clicked or now - last_action > 1.5:
                            if not click(self.context, start):
                                self.fail('点击迷宫战斗开始失败')
                                break
                            start_clicked = True
                            acted, last_action = 'start', now
                        continue
                    if not start_clicked and now - last_action > 1.2 and f.box('OCR_LabyrinthDetail'):
                        last_matched = now
                        click(self.context, f.box('OCR_LabyrinthDetail'))
                        acted, last_action = 'detail_retry', now
                        continue
                    if now - last_matched >= 1.2:
                        net = self._handle_network_popup(f)
                        if net == 'limit':
                            break
                        if net == 'handled':
                            last_matched = time.monotonic()
                    continue

            # 阶段 2：已进迷宫且已传送，高频热路径为商店 / 商人房 / 走廊遇怪 / 房间向西走。
            if self.teleported:
                if f.shop_title():
                    self.shop(f)
                    return
                body = f.box('Find_LabMerchantBody')
                if body:
                    self.auto_battle.interrupt()
                    last_matched = now
                    merchant_seen = True
                    # 刚进商人房首击可能被进房动画吞掉，0.45s 幂等快补点，商店一开即切走。
                    if acted != 'merchant' or now - last_action > 0.45:
                        click(self.context, body)
                        acted, last_action = 'merchant', now
                    continue
                if merchant_seen:
                    self.auto_battle.interrupt()
                    # 已经到商人房，不再误点 W/左箭头离开；若短时未打开商店则直接快补点或用标签兜底。
                    if now - last_action > 0.45:
                        tag = f.box('OCR_LabMerchant')
                        if tag:
                            last_matched = now
                            self.context.tasker.controller.post_click(int(tag[0] + tag[2] / 2), int(tag[1] + tag[3] + 120)).wait()
                            acted, last_action = 'merchant', now
                            continue
                    if now - last_matched >= 1.5:
                        net = self._handle_network_popup(f)
                        if net == 'limit':
                            break
                        if net == 'handled':
                            last_matched = time.monotonic()
                    continue
                if f.box('Find_LabBattleHourglass') or f.box('Find_LabBattleTurnBar'):
                    last_matched = now
                    w_seen_at = 0.0
                    # 战斗期间刷新动作计时，避免清怪刚结束回到走廊就误触发左箭头兜底长按。
                    last_action = now
                    self._step_auto_battle(f)
                    continue
                if f.box('Find_LabMoraleSmiley'):
                    last_matched = now
                    # 传送落地必须由真实状态跃迁证据确认（地图已关闭且画面与出发房间产生明显变化），严禁以超时当切房成功。
                    if not self.teleport_landed:
                        if f.box('OCR_LabMapClose'):
                            self.auto_battle.interrupt()
                            continue
                        cur_center = f.image[260:860, 420:1500]
                        if self.pre_teleport_crop is not None and cv2.absdiff(self.pre_teleport_crop, cur_center).mean() < 12.0:
                            self.auto_battle.interrupt()
                            if teleport_done_at and now - teleport_done_at > 8.0:
                                self.fail('传送后未能确认进入目标房间')
                                break
                            continue
                        self.teleport_landed = True
                        teleport_landed_at = now
                    # 先确保右上角自动模式 A 开启：开启后点一次 W 即可自动走完整条走廊并清怪直达胡奇。
                    if self._step_auto_battle(f):
                        acted, last_action = 'auto_battle', f.screen.clock()
                        continue
                    if self.auto_battle.observing_off and now - teleport_landed_at < 0.45:
                        continue
                    w_marker = f.box('Find_LabRoomMarkerW')
                    if w_marker:
                        # 已走过走廊后再出现 W，先观察 0.45s 确认非商人房（避免刚进商人房就把 W 点走）。
                        if self.walks > 0:
                            if w_seen_at == 0.0:
                                w_seen_at = now
                                continue
                            if now - w_seen_at < 0.45:
                                continue
                        if acted != 'walk_w' or now - last_action > 2.0:
                            if self.walks >= 10:
                                self.fail('向西行走后未到商人房')
                                break
                            click(self.context, w_marker)
                            self.walks += 1
                            w_seen_at = 0.0
                            acted, last_action = 'walk_w', now
                        continue
                    w_seen_at = 0.0
                    # A 已确认开启时自动走完走廊，仅在停滞超过 5.0s 时用银色左箭头兜底推进。
                    left_cd = 5.0 if self.auto_battle.confirmed_on else 2.5
                    left_arrow = f.box('Find_LabMoveLeftArrow')
                    if left_arrow and (acted not in ('walk_w', 'walk_left') or now - last_action > left_cd):
                        if self.walks >= 10:
                            self.fail('向西行走后未到商人房')
                            break
                        cx = int(left_arrow[0] + left_arrow[2] / 2)
                        cy = int(left_arrow[1] + left_arrow[3] / 2)
                        self.context.tasker.controller.post_swipe(cx, cy, cx, cy, 1000).wait()
                        self.walks += 1
                        acted, last_action = 'walk_left', time.monotonic()
                    continue
                self.auto_battle.interrupt()
                if now - last_matched >= 1.2:
                    net = self._handle_network_popup(f)
                    if net == 'limit':
                        break
                    if net == 'handled':
                        last_matched = time.monotonic()
                continue

            # 阶段 3：刚点出口 pin 等待传送确认框，持续确认直到弹窗真正关闭再置 teleported。
            if self.teleport_armed:
                if f.teleport_title():
                    last_matched = now
                    confirm = f.box('Find_LabTeleportConfirmButton') or f.box('OCR_LabDialogConfirm')
                    if confirm and (acted != 'teleport' or now - last_action > 0.7):
                        click(self.context, confirm)
                        acted, last_action = 'teleport', now
                    continue
                if acted == 'teleport':
                    # 传送确认弹窗已消失，进入传送后阶段并等待真实切房证据。
                    self.teleported = True
                    self.teleport_armed = False
                    teleport_done_at = now
                    last_action = now
                    last_matched = now
                    continue
                cancel = f.box('Find_LabTeleportCancelButton') or f.box('OCR_LabDialogCancel')
                confirm = f.box('Find_LabTeleportConfirmButton') or f.box('OCR_LabDialogConfirm')
                if cancel and confirm:
                    click(self.context, cancel)
                    self.teleport_armed = False
                    self.fail('出现未知双按钮弹窗')
                    break

            # 通用分支：弹窗安全兜底 -> 战斗 -> 地图 -> 房间开图 -> 跳过剧情。
            if f.buy_title():
                click(self.context, f.dialog_cancel())
                self.fail('出现未授权购买弹窗')
                break
            if f.teleport_title():
                last_matched = now
                cancel = f.dialog_cancel()
                if cancel:
                    click(self.context, cancel)
                acted, last_action = 'teleport_cancel', now
                continue
            if f.pause_title():
                self.fail('意外进入暂停菜单')
                break
            if f.box('Find_LabBattleTurnBar'):
                self.fail('遇到真实战斗')
                break
            if f.box('OCR_LabMapClose'):
                last_matched = now
                if acted == 'pin' and now - last_action < 2.5:
                    continue
                if acted == 'drag' and now - last_action < 0.45:
                    continue
                pin = f.box('Find_LabMapPinMerchant')
                if pin:
                    x, y = int(pin[0] + pin[2] / 2 + 171), int(pin[1] + pin[3] / 2 - 159)
                    if 20 <= x < 1130 and 35 <= y < 1030:
                        self.context.tasker.controller.post_click(x, y).wait()
                        self.teleport_armed = True
                        acted, last_action = 'pin', now
                        continue
                    # 蓝松鼠已露头但出口传送点仍在视口外，按缺失方向继续微拖地图。
                    if self.drags < 3 and (acted != 'drag' or now - last_action > 0.5):
                        dx = 260 if x < 20 else (-260 if x >= 1130 else 0)
                        dy = 280 if y < 35 else (-240 if y >= 1030 else 0)
                        sx, sy = 450, 420
                        self.context.tasker.controller.post_swipe(sx, sy, sx + dx, sy + dy, 350).wait()
                        self.drags += 1
                        acted, last_action = 'drag', now
                        continue
                    self.fail(f'出口传送点超出地图范围（target=({x},{y})）')
                    break
                elif self.drags < 3 and (acted != 'drag' or now - last_action > 0.5):
                    self.context.tasker.controller.post_swipe(220, 400, 780, 920, 400).wait()
                    self.drags += 1
                    acted, last_action = 'drag', now
                elif self.drags >= 3 and now - last_action > 0.5:
                    click(self.context, f.box('OCR_LabMapClose'))
                    self.fail('地图未找到商人标记')
                    break
                continue
            if f.box('Find_LabMoraleSmiley'):
                last_matched = now
                if not self.teleported and (acted != 'map' or now - last_action > 2.5):
                    # 开地图前记录出发房间中心画面快照，用于传送后验证是否真正切到新房间。
                    self.pre_teleport_crop = f.image[260:860, 420:1500].copy()
                    button = f.box('Find_LabMapButton')
                    if button:
                        click(self.context, button)
                        acted, last_action = 'map', now
                    else:
                        crop = f.image[0:188, 0:260]
                        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
                        if ((hsv[:, :, 0] >= 95) & (hsv[:, :, 0] <= 135) & (hsv[:, :, 1] >= 60)).mean() >= 0.15:
                            self.context.tasker.controller.post_click(100, 80).wait()
                            acted, last_action = 'map', now
                continue
            skip = f.box('OCR_LabSkip')
            if skip and (acted != 'skip' or now - last_action > 2.0):
                last_matched = now
                click(self.context, skip)
                acted, last_action = 'skip', now
                continue
            if now - last_matched >= 2.5:
                net = self._handle_network_popup(f)
                if net == 'limit':
                    break
                if net == 'handled':
                    last_matched = time.monotonic()
        if not self.blocked and not self.done and not self.limit:
            self.fail('迷宫状态等待超时')

    def _scan_buyable_row(self, frame, button, balance_cached=None):
        """同帧校验单行商品：亮按钮 + 类别/名称双锁 + 限购 + 行内金币图标 + 价格与余额。"""
        if not frame.white(button):
            return None, balance_cached, None
        cy = int(button[1] + button[3] / 2)
        if cy + 30 >= 1050:
            return None, balance_cached, None
        row_items = frame.words_with_boxes('OCR_LabText', (1000, max(0, cy - 120), 540, 125))
        if not row_items:
            return None, balance_cached, None
        row_items.sort(key=lambda item: item[1][1])
        cat_texts = [t for t, b in row_items if b[1] + b[3] / 2 < cy - 55]
        name_texts = [t for t, b in row_items if b[1] + b[3] / 2 >= cy - 55]
        combined = ''.join(name_texts)
        target = (
            (self.params.get('buy_charm', True) is True and any('强化石' in x for x in cat_texts) and '强化石' in combined)
            or (self.params.get('buy_covenant', True) is True and any(x in combined for x in ('圣约书签', '誓约书签')))
            or (self.params.get('buy_mystic', True) is True and any(x in combined for x in ('神秘奖牌', '神秘书签')))
            or (self.params.get('buy_friendship', True) is True and '友情点数' in combined)
        )
        if not target:
            return None, balance_cached, None
        quota = frame.words('OCR_LabQuota', (1590, max(0, cy - 35), 145, 70))
        if any('售罄' in x or re.search(r'0[/／]\d+', x) for x in quota):
            return None, balance_cached, None
        if not any(re.fullmatch(r'[1-9]\d*[/／][1-9]\d*', x) for x in quota):
            return None, balance_cached, f'目标商品 {combined} 限购状态无法确认（OCR={quota}）'
        icon = frame.box('Find_LabRowGold', (1585, max(0, cy - 120), 95, 85), 'TemplateMatch')
        if not icon:
            return None, balance_cached, f'目标商品 {combined} 金币图标无法确认'
        px = icon[0] + icon[2]
        price = frame.number((px, max(0, icon[1] - 6), max(1, 1900 - px), icon[3] + 12))
        if balance_cached is None:
            balance_cached = frame.balance()
        if price is None or price <= 0 or balance_cached is None:
            return None, balance_cached, f'目标商品 {combined} 价格或金币余额无法确认（price={price}, balance={balance_cached}）'
        return (button, combined, price, balance_cached), balance_cached, None

    def shop(self, frame):
        unchanged = 0
        skipped_insufficient = set()
        while not self.context.tasker.stopping:
            if not frame or not frame.shop_title():
                self.fail('商店页面状态不明')
                return
            buttons = sorted(frame.boxes('Find_LabBuyButton'), key=lambda b: b[1])
            # 商店刚打开时商品行会从左向右滑入，等待按钮列对齐落稳后再扫描点击。
            if not buttons or (max(b[0] for b in buttons) - min(b[0] for b in buttons) > 8) or min(b[0] for b in buttons) < 1720:
                settled = None
                for current in frames(self.context, 2.0):
                    if not current.shop_title():
                        continue
                    cur_btns = sorted(current.boxes('Find_LabBuyButton'), key=lambda b: b[1])
                    if cur_btns and (max(b[0] for b in cur_btns) - min(b[0] for b in cur_btns) <= 8) and min(b[0] for b in cur_btns) >= 1720:
                        settled = current
                        buttons = cur_btns
                        break
                if settled is None:
                    self.fail('商店商品列表未落稳')
                    return
                frame = settled
            candidate = None
            balance_cached = None
            for button in buttons:
                if self.context.tasker.stopping:
                    return
                row, balance_cached, err = self._scan_buyable_row(frame, button, balance_cached)
                if err:
                    self.fail(err)
                    return
                if row is None:
                    continue
                btn, combined, price, balance = row
                row_key = (combined, price, round((btn[1] + btn[3] / 2) / 30))
                if balance < price:
                    if row_key not in skipped_insufficient:
                        print(f'[LabyrinthShop] {combined} 金币不足：余额 {balance}，价格 {price}')
                        skipped_insufficient.add(row_key)
                    continue
                candidate = (btn, combined, price, balance)
                break
            if candidate:
                fresh = self.purchase(frame, *candidate)
                if fresh is None:
                    return
                if self.max_purchases and self.count >= self.max_purchases:
                    self.limit = True
                    return
                frame = fresh
                continue
            if self.scrolls >= 3 or unchanged >= 1:
                self.done = True
                return
            before = frame.image[100:1020, 990:1850].copy()
            before_ys = [b[1] for b in buttons]
            # 行程 520px（约 2.4 行）：5 行商店 1 次滑到底；若实测净位移显著小于滑动行程说明已触底，无需二次空滑。
            if not self.context.tasker.controller.post_swipe(1400, 880, 1400, 360, 320).wait().succeeded:
                self.fail('商店滚动失败')
                return
            self.scrolls += 1
            skipped_insufficient.clear()
            frame = None
            prev_crop = None
            for current in frames(self.context, 2.5):
                if not current.shop_title():
                    continue
                cur_crop = current.image[100:1020, 990:1850]
                # 等待列表滑动/回弹惯性完全落稳，避免点击旧坐标。
                if prev_crop is not None and cv2.absdiff(prev_crop, cur_crop).mean() < 1.2:
                    frame = current
                    break
                prev_crop = cur_crop.copy()
            if frame is None:
                self.fail('滚动后未回到商店')
                return
            diff = cv2.absdiff(before, frame.image[100:1020, 990:1850]).mean()
            after_ys = sorted(b[1] for b in frame.boxes('Find_LabBuyButton'))
            # 若列表几乎未动，或大幅滑动 520px 后首/末行按钮位移 < 160px（撞底回弹），判定本屏已是底部。
            hit_bottom = diff < 2.5 or (
                bool(before_ys) and bool(after_ys)
                and abs(before_ys[0] - after_ys[0]) < 160
                and abs(before_ys[-1] - after_ys[-1]) < 160
            )
            unchanged = 1 if hit_bottom else 0

    def _purchase_row(self, frame, name, price, balance, previous):
        if (not frame.shop_title() or frame.buy_title() or frame.teleport_title()
                or frame.pause_title() or frame.box('OCR_LabInsufficient')
                or frame.visible('OCR_NetSystemErrorPopup') or frame.visible('OCR_NetInGameDisconnect')
                or frame.balance() != balance):
            return None
        matches = []
        for button in frame.boxes('Find_LabBuyButton'):
            if button[0] < 1720 or abs(button[1] - previous[1]) > 45:
                continue
            row, _, error = self._scan_buyable_row(frame, button, balance)
            if not error and row and row[1:3] == (name, price):
                matches.append(row[0])
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _purchase_dialog_text(frame, name, price):
        text = ''.join(frame.words('OCR_LabText', (560, 250, 800, 570)))
        amounts = {
            int(token.replace(',', '').replace('，', ''))
            for token in re.findall(r'\d[\d,，]*', text.replace(name, '', 1))
        }
        return text, bool(name and name in text and price in amounts)

    def _purchase_confirm(self, frame, name, price):
        if (not frame.buy_title() or frame.teleport_title() or frame.pause_title()
                or frame.box('OCR_LabInsufficient') or frame.visible('OCR_NetSystemErrorPopup')
                or frame.visible('OCR_NetInGameDisconnect') or not frame.dialog_cancel()):
            return None
        confirm = frame.box('Find_LabBuyDialogConfirm') or frame.box('OCR_LabDialogConfirm')
        price_roi = (880, 688, 490, 140)
        if confirm is None or not frame.box('Find_LabRowGold', price_roi, 'TemplateMatch'):
            return None
        text, valid = self._purchase_dialog_text(frame, name, price)
        footer = ''.join(frame.words('OCR_LabText', price_roi))
        amounts = {int(value.replace(',', '').replace('，', ''))
                   for value in re.findall(r'\d[\d,，]*', footer)}
        if valid and amounts == {price} and not re.search(r'天空石|生命之叶|不足|传送|放弃', text):
            return confirm

    @staticmethod
    def _purchase_cancel(frame):
        if frame.buy_title() and not frame.teleport_title() and not frame.pause_title():
            return frame.dialog_cancel()

    def purchase(self, frame, button, name, price, balance):
        active_button = button

        def recheck_row(fresh):
            nonlocal active_button
            box = self._purchase_row(fresh, name, price, balance, active_button)
            if box is not None:
                active_button = box
            return box

        outcome = frame.dispatch_box(button, recheck_row)
        if outcome is ActionOutcome.DEFERRED:
            self.fail(f'当前画面无法复核商品 {name}')
            return None
        clicked_at = time.monotonic()
        confirmed = False
        retried_click = outcome is ActionOutcome.UNCERTAIN
        for f in frames(self.context, 6.0):
            title = f.buy_title()
            cancel = f.dialog_cancel()
            confirm = f.dialog_confirm()
            if title and cancel and confirm:
                # 确认框内同帧同时核对商品名与完整金额，防止同价邻行或金额子串误放行。
                dialog_text, valid = self._purchase_dialog_text(f, name, price)
                if not valid:
                    f.dispatch_box(cancel, self._purchase_cancel)
                    self.fail(f'购买弹窗内容与目标不符（期望={name}/{price}，识别={dialog_text}）')
                    return None
                outcome = f.dispatch_box(confirm, lambda fresh: self._purchase_confirm(fresh, name, price))
                if outcome is ActionOutcome.DEFERRED:
                    self.fail(f'当前画面无法复核购买确认 {name}')
                    return None
                self.pending = PendingOperation('迷宫商店购买', name, '金币', 1, price, balance,
                                                phase='等待扣款与售罄核对')
                if outcome is ActionOutcome.UNCERTAIN:
                    self.pending.evidence['发送失败'] = '购买确认发送结果未知'
                confirmed = True
                break
            if cancel and confirm and not title:
                f.dispatch_box(cancel, self._purchase_cancel)
                self.fail('购买弹窗标题无法确认')
                return None
            # 弱网兜底：1.8s 后仍未弹确认框时先查网络弹窗；严禁复用旧坐标补点，须在新帧重新完整匹配同一商品行。
            if not retried_click and f.captured_at - clicked_at >= 1.8:
                net = self._handle_network_popup(f)
                if net == 'limit':
                    return None
                if net == 'handled':
                    continue
                fresh_btn = recheck_row(f)
                if fresh_btn is not None:
                    outcome = f.dispatch_box(fresh_btn, recheck_row)
                    if outcome is ActionOutcome.DEFERRED:
                        continue
                    clicked_at = time.monotonic()
                    retried_click = True
        if not confirmed:
            self.fail('购买确认弹窗未出现')
            return None
        # 游戏内重试可能重放购买请求，待对账时保留当前弹窗与交易证据。
        for f in frames(self.context, 9.0):
            if f.box('OCR_LabInsufficient'):
                self.pending.evidence['界面'] = '提示金币不足'
                self.fail('购买后提示金币不足')
                return None
            if not f.shop_title() or f.buy_title():
                continue
            after = f.balance()
            if after is None:
                continue
            x, y, w, h = map(int, active_button)
            matching = f.boxes(
                'Find_LabBuyButton',
                (max(0, x - 20), max(0, y - 20), min(1920 - max(0, x - 20), w + 40), min(1080 - max(0, y - 20), h + 40)),
                'TemplateMatch',
            )
            sold_gray = bool(matching) and not any(f.white(b) for b in matching)
            quota_after = f.words('OCR_LabQuota', (1590, max(0, int(y + h / 2) - 35), 145, 70))
            sold_quota = any('售罄' in q or re.search(r'0[/／]\d+', q) for q in quota_after)
            self.pending.evidence.update(最新余额=after, 售罄=bool(sold_gray or sold_quota))
            if (sold_gray or sold_quota) and balance - after == price:
                self.pending.status = OperationStatus.CONFIRMED
                self.pending = None
                self.count += 1
                print(f'[LabyrinthShop] 已购买 {name}，单价 {price}，金币 {balance} → {after}')
                return f
        self.fail(f'确认购买 {name} 后扣款与售罄未能同时核实')
        return None

    def exit_home(self):
        last_state = None
        last_time = 0.0
        last_matched = time.monotonic()
        giveup_at = 0.0
        for f in frames(self.context, 32):
            now = time.monotonic()
            # 仅在已离开迷宫局内时检查大厅，避免每帧浪费 HomeFlag/OCR_DailyHomeMenu。
            if not self.entered:
                if f.visible('HomeFlag') or f.visible('OCR_DailyHomeMenu'):
                    if not f.visible('OCR_DailyHomeOverlay'):
                        return True
            state = None
            action = None
            if self.entered:
                finish = f.giveup_finish()
                if finish:
                    state, action = 'giveup_finish', lambda b=finish: click(self.context, b)
                elif f.pause_title():
                    box = f.giveup_button()
                    if box:
                        state, action = 'pause', lambda b=box: click(self.context, b)
                elif f.buy_title() or f.teleport_title():
                    cancel = f.dialog_cancel()
                    if cancel:
                        state, action = 'cancel', lambda b=cancel: click(self.context, b)
                elif f.shop_title():
                    state, action = 'shop', lambda: self.context.tasker.controller.post_click_key(4).wait()
                elif f.box('OCR_LabMapClose'):
                    box = f.box('OCR_LabMapClose')
                    state, action = 'map_close', lambda b=box: click(self.context, b)
                elif f.box('OCR_LabyrinthDetail') or f.box('OCR_LabyrinthList') or f.box('OCR_AltarBattleMenu') or f.box('OCR_LabBattleStart'):
                    self.entered = False
                    state, action = 'back_nav', lambda: self.context.tasker.controller.post_click_key(4).wait()
                elif (now - giveup_at > 2.0) and (
                    f.box('Find_LabMoraleSmiley') or f.box('OCR_LabMerchant') or f.box('Find_LabBattleHourglass') or f.box('Find_LabBattleTurnBar')
                ):
                    box = f.box('Find_LabPauseIcon')
                    if box:
                        state, action = 'pause_icon', lambda b=box: click(self.context, b)
            else:
                if f.box('OCR_LabyrinthDetail') or f.box('OCR_LabyrinthList') or f.box('OCR_AltarBattleMenu') or f.box('OCR_LabBattleStart'):
                    state, action = 'back_nav', lambda: self.context.tasker.controller.post_click_key(4).wait()
            if state is None:
                if now - last_matched >= 1.5:
                    net = self._handle_network_popup(f)
                    if net == 'limit':
                        return False
                    if net == 'handled':
                        last_matched = time.monotonic()
                continue
            last_matched = now
            if state == last_state and now - last_time < 0.65:
                continue
            action()
            if state == 'giveup_finish':
                giveup_at = now
            last_state, last_time = state, now
        self.fail('未能确认安全返回大厅')
        return False
