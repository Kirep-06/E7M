import re
import time

import cv2

from agent.core.weak_net import ActionOutcome

from .frame import frames


def _scan_buyable_row(run, frame, button, balance_cached=None):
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
        (run.params.get('buy_charm', True) is True and any('强化石' in x for x in cat_texts) and '强化石' in combined)
        or (run.params.get('buy_covenant', True) is True and any(x in combined for x in ('圣约书签', '誓约书签')))
        or (run.params.get('buy_mystic', True) is True and any(x in combined for x in ('神秘奖牌', '神秘书签')))
        or (run.params.get('buy_friendship', True) is True and '友情点数' in combined)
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


def shop(run, frame):
    unchanged = 0
    skipped_insufficient = set()
    while not run.context.tasker.stopping:
        if not frame or not frame.shop_title():
            run.fail('商店页面状态不明')
            return
        buttons = sorted(frame.boxes('Find_LabBuyButton'), key=lambda b: b[1])
        # 商店刚打开时商品行会从左向右滑入，等待按钮列对齐落稳后再扫描点击。
        if not buttons or (max(b[0] for b in buttons) - min(b[0] for b in buttons) > 8) or min(b[0] for b in buttons) < 1720:
            settled = None
            for current in frames(run, 2.0):
                if not current.shop_title():
                    continue
                cur_btns = sorted(current.boxes('Find_LabBuyButton'), key=lambda b: b[1])
                if cur_btns and (max(b[0] for b in cur_btns) - min(b[0] for b in cur_btns) <= 8) and min(b[0] for b in cur_btns) >= 1720:
                    settled = current
                    buttons = cur_btns
                    break
            if settled is None:
                run.fail('商店商品列表未落稳')
                return
            frame = settled
        candidate = None
        balance_cached = None
        for button in buttons:
            if run.context.tasker.stopping:
                return
            row, balance_cached, err = _scan_buyable_row(run, frame, button, balance_cached)
            if err:
                run.fail(err)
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
            fresh = purchase(run, frame, *candidate)
            if fresh is None:
                return
            if run.max_purchases and run.count >= run.max_purchases:
                run.limit = True
                return
            frame = fresh
            continue
        if run.scrolls >= 3 or unchanged >= 1:
            run.done = True
            return
        before = frame.image[100:1020, 990:1850].copy()
        before_ys = [b[1] for b in buttons]
        # 行程 520px（约 2.4 行）：5 行商店 1 次滑到底；若实测净位移显著小于滑动行程说明已触底，无需二次空滑。
        if not frame.screen.swipe(frame.frame, 1400, 880, 1400, 360, 320):
            run.fail('商店滚动失败')
            return
        run.scrolls += 1
        skipped_insufficient.clear()
        frame = None
        prev_crop = None
        for current in frames(run, 2.5):
            if not current.shop_title():
                continue
            cur_crop = current.image[100:1020, 990:1850]
            # 等待列表滑动/回弹惯性完全落稳，避免点击旧坐标。
            if prev_crop is not None and cv2.absdiff(prev_crop, cur_crop).mean() < 1.2:
                frame = current
                break
            prev_crop = cur_crop.copy()
        if frame is None:
            run.fail('滚动后未回到商店')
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


def _purchase_row(run, frame, name, price, balance, previous):
    if (not frame.shop_title() or frame.buy_title() or frame.dialog_cancel()
            or frame.balance() != balance):
        return None
    matches = []
    for button in frame.boxes('Find_LabBuyButton'):
        if button[0] < 1720 or abs(button[1] - previous[1]) > 45:
            continue
        row, _, error = _scan_buyable_row(run, frame, button, balance)
        if not error and row and row[1:3] == (name, price):
            matches.append(row[0])
    if len(matches) == 1 and not frame.box('OCR_LabPurchaseWarning'):
        return matches[0]


def _purchase_confirm(frame, name, price):
    if not frame.buy_title() or not frame.dialog_cancel():
        return None
    confirm = frame.dialog_confirm()
    price_roi = (880, 688, 490, 140)
    if not confirm or not frame.box('Find_LabRowGold', price_roi, 'TemplateMatch'):
        return None
    items = frame.words_with_boxes('OCR_LabText', (560, 250, 810, 578))
    text = ''.join(word for word, _ in items)
    if not name or name not in text or re.search(r'天空石|生命之叶|不足|传送|放弃', text):
        return None
    footer = ' '.join(word for word, (x, y, w, h) in items
                      if x >= 880 and y >= 688 and x + w <= 1370 and y + h <= 828)
    amounts = {int(value.replace(',', '').replace('，', ''))
               for value in re.findall(r'\d[\d,，]*', footer)}
    if amounts == {price} and not frame.box('OCR_LabPurchaseWarning'):
        return confirm


def purchase(run, frame, button, name, price, balance):
    active_button = button

    def recheck_row(fresh):
        nonlocal active_button
        box = _purchase_row(run, fresh, name, price, balance, active_button)
        if box is not None:
            active_button = box
        return box

    if run.awaiting_purchase or frame.box('OCR_LabPurchaseWarning'):
        run.fail('存在未决购买或异常弹窗')
        return None
    outcome = frame.dispatch_box(button, recheck_row)
    if outcome is ActionOutcome.DEFERRED:
        run.fail(f'当前画面无法复核商品 {name}')
        return None
    clicked_at = time.monotonic()
    retried_click = outcome is ActionOutcome.UNCERTAIN
    for f in frames(run, 6.0):
        if f.buy_title():
            # 标题可能先于按钮出现，等同帧双按钮就绪再核价。
            if not f.dialog_cancel() or not f.dialog_confirm():
                continue
            confirm = _purchase_confirm(f, name, price)
            if not confirm:
                cancel = f.dialog_cancel()
                if cancel and not f.box('OCR_LabPurchaseWarning'):
                    f.screen.dispatch_box(f.frame, cancel, max_age=None)
                run.fail(f'购买弹窗内容与目标不符或无法核实（期望={name}/{price}）')
                return None
            outcome = f.dispatch_box(confirm, lambda fresh: _purchase_confirm(fresh, name, price))
            if outcome is ActionOutcome.DEFERRED:
                run.fail(f'当前画面无法复核购买确认 {name}')
                return None
            run.awaiting_purchase = True
            break
        # 弱网兜底：1.8s 后仍未弹确认框时先查网络弹窗；严禁复用旧坐标补点，须在新帧重新完整匹配同一商品行。
        if not retried_click and f.captured_at - clicked_at >= 1.8:
            net = run._handle_network_popup(f)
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
    else:
        run.fail('购买确认弹窗未出现')
        return None
    # 游戏内重试可能重放购买请求，待对账时保留当前弹窗与交易证据。
    next_warning_at = time.monotonic() + 1.8
    unchecked = None
    for f in frames(run, 9.0):
        if f.shop_title() and not f.buy_title():
            after = f.balance()
            if after is not None and balance - after == price:
                if _row_sold(f, active_button):
                    run.awaiting_purchase = False
                    f.screen.net.mark_progress()
                    run.count += 1
                    print(f'[LabyrinthShop] 已购买 {name}，单价 {price}，金币 {balance} → {after}')
                    return f
        unchecked = f
        if f.captured_at >= next_warning_at:
            if _purchase_warning(run, f):
                return None
            next_warning_at = f.captured_at + 1.8
            unchecked = None
    if unchecked is not None and _purchase_warning(run, unchecked):
        return None
    run.fail(f'确认购买 {name} 后扣款与售罄未能同时核实')
    return None


def _purchase_warning(run, frame):
    if run.context.tasker.stopping:
        return False
    if frame.screen.is_current(frame.frame):
        warning = frame.visible('OCR_LabPurchaseWarning')
    else:
        # 后续截屏失败可能已使末帧缓存失效，保留的图像仅用于核对异常提示。
        result = run.context.run_recognition('OCR_LabPurchaseWarning', frame.image)
        warning = result and result.hit
    if not warning:
        return False
    run.fail('购买后出现异常提示，保留未决交易')
    return True


def _row_sold(frame, button):
    x, y, w, h = map(int, button)
    left, top = max(0, x - 20), max(0, y - 20)
    matching = frame.boxes('Find_LabBuyButton',
                           (left, top, min(1920 - left, w + 40), min(1080 - top, h + 40)),
                           'TemplateMatch')
    if matching and not any(frame.white(b) for b in matching):
        return True
    quota = frame.words('OCR_LabQuota', (1590, max(0, int(y + h / 2) - 35), 145, 70))
    return any('售罄' in q or re.fullmatch(r'0[/／][1-9]\d*', q) for q in quota)
