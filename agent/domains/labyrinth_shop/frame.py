from agent.core.network_recovery import _NetRecoveryFailed
from agent.core.weak_net import ActionOutcome, FrameView


class Frame(FrameView):
    def dispatch_box(self, box, reverify, *, max_age=0.8):
        return self.screen.dispatch_box(
            self.frame, box, max_age=max_age, reverify=lambda fresh: reverify(Frame(self.screen, fresh)),
        )

    def number(self, roi):
        return self.parse_int(self.words('OCR_LabNumber', roi))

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

    def giveup_finish(self, awaiting):
        finish = self.box('Find_LabGiveupDialogFinish')
        if not finish and awaiting:
            finish = self.box('OCR_LabGiveupFinish')
        if finish and not self.box('Find_LabBuyDialogTitle') and not self.box('Find_LabTeleportTitle'):
            return finish

    def teleport_title(self):
        return self.box('Find_LabTeleportTitle') or self.box('OCR_LabTeleportTitle')

    def buy_title(self):
        return self.box('OCR_LabBuyDialogTitle')

    def dialog_confirm(self):
        return self.box('Find_LabBuyDialogConfirm') or self.box('OCR_LabDialogConfirm')

    def dialog_cancel(self):
        return self.box('OCR_LabDialogCancel')


def frames(shop, seconds, interval=0.08):
    screen = shop.screen
    for frame in screen.poll_frames(seconds, interval, can_recover=lambda: not shop.awaiting_purchase):
        yield Frame(screen, frame)
    if screen.take_home():
        shop.entered = False
        raise _NetRecoveryFailed("网络恢复后已回到大厅，迷宫流程中断")


def click(view, box):
    if box is None:
        return False
    return view.screen.dispatch_box(view.frame, box, max_age=None) is ActionOutcome.DISPATCHED
