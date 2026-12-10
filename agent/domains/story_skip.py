class StorySkipGuard:
    """识别剧情跳过控件，并在确认后的过场保护右上角。"""

    def __init__(self, skip_node, confirm_node, *, skip_cooldown=0.5, confirm_cooldown=0.5):
        self.skip_node = skip_node
        self.confirm_node = confirm_node
        self.skip_cooldown = skip_cooldown
        self.confirm_cooldown = confirm_cooldown
        self.last_skip_at = float("-inf")
        self.last_confirm_at = float("-inf")

    def allows_skip(self, now):
        return now - self.last_confirm_at >= 1.8

    def probe_skip(self, image, recognize, now):
        if self.allows_skip(now):
            return recognize(self.skip_node, image)
        return None

    def probe_confirmation(self, image, recognize):
        return recognize(self.confirm_node, image)

    def ready(self, now, *, confirm=False, tutorial=False):
        if confirm:
            return now - self.last_confirm_at >= self.confirm_cooldown
        cooldown = 0.8 if tutorial else self.skip_cooldown
        return self.allows_skip(now) and now - self.last_skip_at >= cooldown

    def record(self, now, *, confirm=False):
        if confirm:
            self.last_confirm_at = now
        else:
            self.last_skip_at = now
