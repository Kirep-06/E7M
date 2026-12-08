class ClickBudget:
    """单个幂等导航或关闭按钮的点击次数和冷却。"""

    def __init__(self, limit, cooldown):
        self.limit = limit
        self.cooldown = cooldown
        self.count = 0
        self.last_sent = float("-inf")

    def ready(self, frame):
        return self.count < self.limit and frame.captured_at - self.last_sent >= self.cooldown

    def record_sent(self, clock):
        self.last_sent = clock()
        self.count += 1
