import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import cv2
import jsonc
import numpy as np

from agent.actions import arena_npc_action
from agent.actions.artena_forge_action import CARD_COUNT, CARD_PITCH, CARD_ROI, PAGES
from agent.core import failure_snapshot, network_recovery
from agent.core.weak_net import Frame, RecoveryStatus
from agent.domains.secret_shop.refresh import _RefreshShelf
from agent.domains.secret_shop.shelf import _ICON_STRIP, _buy_panel, _shelf


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "real_frames"
PIPELINE_DIR = ROOT / "assets" / "resource" / "pipeline"
IMAGE_DIR = ROOT / "assets" / "resource" / "image"


def _load_fixture(name):
    path = FIXTURES / name
    img = cv2.imread(str(path))
    if img is None:
        raise AssertionError(f"无法读取真机回归样本: {path}")
    return img


def _load_pipeline(name):
    return jsonc.loads((PIPELINE_DIR / name).read_text(encoding="utf-8"))


def _color_match_count(img, node_cfg):
    param = node_cfg["recognition"]["param"]
    x, y, w, h = param["roi"]
    crop = img[y:y + h, x:x + w]
    method = param.get("method", 4)
    if method == 40:
        converted = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    elif method == 4:
        converted = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    else:
        raise AssertionError(f"暂未覆盖的 ColorMatch method={method}")
    lower = np.array(param["lower"], dtype=np.uint8)
    upper = np.array(param["upper"], dtype=np.uint8)
    mask = cv2.inRange(converted, lower, upper)
    return int(np.count_nonzero(mask)), int(param["count"])


def _template_match_score(img, node_cfg, *, with_box=False):
    param = node_cfg["recognition"]["param"]
    x, y, w, h = param["roi"]
    crop = img[y:y + h, x:x + w]
    best = 0.0
    best_box = None
    use_green_mask = bool(param.get("green_mask", False))
    for rel in param["template"]:
        tpl = cv2.imread(str(IMAGE_DIR / rel))
        if tpl is None:
            raise AssertionError(f"模板缺失: {rel}")
        if use_green_mask:
            is_green = (tpl[:, :, 0] == 0) & (tpl[:, :, 1] == 255) & (tpl[:, :, 2] == 0)
            mask = np.where(is_green, 0, 255).astype(np.uint8)
            res = cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED, mask=mask)
            res = np.nan_to_num(res, nan=-1.0, posinf=-1.0, neginf=-1.0)
        else:
            res = cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED)
        score = float(res.max())
        if score > best:
            best = score
            if with_box:
                dy, dx = np.unravel_index(res.argmax(), res.shape)
                best_box = (x + dx, y + dy, tpl.shape[1], tpl.shape[0])
    threshold = float(param.get("threshold", 0.7))
    return (best, threshold, best_box) if with_box else (best, threshold)


def _artena_match(img, pipeline, name, *, card_slot=0):
    boxes = {}

    def match(rule):
        if isinstance(rule, str):
            boxes[rule] = match(pipeline[rule])
            return boxes[rule]
        recognition = rule["recognition"]
        kind = recognition["type"]
        param = recognition["param"]
        if kind == "And":
            hits = []
            for child in param["all_of"]:
                box = match(child)
                if box is None:
                    return None
                hits.append(box)
            return hits[param.get("box_index", 0)]
        if kind == "Or":
            return next((box for child in param["any_of"] if (box := match(child)) is not None), None)

        roi = param["roi"]
        if isinstance(roi, str):
            roi = [v + d for v, d in zip(boxes[roi], param["roi_offset"])]
        if rule is pipeline["Find_ArtenaCardUpgradeable"]:
            roi = (roi[0] + round(card_slot * CARD_PITCH), *roi[1:])
        config = {"recognition": {"param": dict(param, roi=roi)}}
        if kind == "TemplateMatch":
            score, threshold, box = _template_match_score(img, config, with_box=True)
            return box if score >= threshold else None
        if kind == "ColorMatch":
            count, minimum = _color_match_count(img, config)
            return roi if count >= minimum else None
        raise AssertionError(f"未覆盖的阿蒂娜识别算法：{kind}")

    return match("Find_Artena" + name) is not None


class RealFrameRegressionTests(unittest.TestCase):
    def test_artena_snapshot_uses_platform_error_directory_and_tolerates_io_failure(self):
        with patch.object(failure_snapshot, "detect_platform", return_value="android"):
            self.assertEqual(failure_snapshot._directory(), ROOT.parent / "log" / "on_error")
        with patch.object(failure_snapshot, "detect_platform", return_value="windows"):
            self.assertEqual(failure_snapshot._directory(), ROOT / "debug" / "on_error")
        bar = _load_fixture("artena_lobby.jpg")[900:1080, 600:1600]
        with patch.object(failure_snapshot, "_directory", side_effect=PermissionError("只读")):
            with redirect_stdout(io.StringIO()) as output:
                failure_snapshot.save_entry_miss("ArtenaForge", bar)
            self.assertIn("只读", output.getvalue())

    def test_artena_entry_miss_png_preserves_pixels_and_limits_own_files(self):
        bar = _load_fixture("artena_cn_lobby.jpg")[900:1080, 600:1600]
        with tempfile.TemporaryDirectory() as tmp, patch.object(failure_snapshot, "_directory", return_value=Path(tmp)):
            original = Path(tmp) / "2026.12.12-03.08.09.891_ArtenaForge.png"
            original.touch()
            for _ in range(4):
                failure_snapshot.save_entry_miss("ArtenaForge", bar)
            files = sorted(Path(tmp).glob("*_EntryMiss_*.png"))
            self.assertEqual(len(files), 3)
            decoded = cv2.imdecode(np.frombuffer(files[-1].read_bytes(), np.uint8), cv2.IMREAD_COLOR)
            np.testing.assert_array_equal(decoded, bar)
            with patch.object(failure_snapshot, "MAX_BYTES", files[-1].stat().st_size):
                failure_snapshot.save_entry_miss("Other", bar)
            self.assertEqual(len(list(Path(tmp).glob("*_EntryMiss_*.png"))), 1)
            self.assertTrue(original.exists())

    def test_artena_navigation_popups_and_challenge_countdown(self):
        pipeline = _load_pipeline("artena_forge.json")
        pages = {
            "lobby": "LobbyAnvil",
            "cn_lobby": "LobbyAnvil",
            "bili_background": None,
            "main_ready": "Main",
            "main_upgrade": "Main",
            "shop_upgrade_popup": "ShopUpgradePopup",
            "shop_upgrade_popup_compact": "ShopUpgradePopup",
            "storage": "Storage",
            "challenge_confirm": "ChallengeConfirm",
            "challenge_countdown": None,
            "challenge_battle_1": "ChallengeBattle",
            "challenge_battle_2": "ChallengeBattle",
            "challenge_failure": "ChallengeFailure",
            "challenge_success": "ChallengeSuccess",
        }
        for frame, expected in pages.items():
            with self.subTest(frame=frame):
                img = _load_fixture(f"artena_{frame}.jpg")
                actual = [page for page in PAGES if _artena_match(img, pipeline, page)]
                self.assertEqual(actual, [] if expected is None else [expected])
                self.assertEqual(_artena_match(img, pipeline, "StorageSell"), frame == "storage")

    def test_artena_lobby_candidate_and_label_position(self):
        pipeline = _load_pipeline("artena_forge.json")
        verify = pipeline["Find_ArtenaLobbyVerified"]["recognition"]["param"]
        checks = verify["all_of"]
        self.assertEqual(checks[:2], ["Find_HomeBright", "Find_ArtenaLobbyCandidate"])
        self.assertEqual(checks[verify["box_index"]], "Find_ArtenaLobbyCandidate")
        label = checks[-1]["recognition"]
        self.assertEqual(label["type"], "OCR")
        self.assertEqual(label["param"]["roi"], "Find_ArtenaLobbyCandidate")
        candidate = pipeline["Find_ArtenaLobbyCandidate"]
        for name, center in (("artena_lobby", 1211), ("artena_cn_lobby", 1079)):
            with self.subTest(name=name):
                img = _load_fixture(name + ".jpg")
                score, threshold, box = _template_match_score(img, candidate, with_box=True)
                self.assertGreaterEqual(score, threshold)
                x, y, w, h = [a + b for a, b in zip(box, label["param"]["roi_offset"])]
                self.assertTrue(x <= center - 60 and x + w >= center + 60)
                self.assertTrue(y <= 994 and y + h >= 1045)
        for name in ("artena_bili_background", "arena_home_clean", "exit_game_popup"):
            with self.subTest(name=name):
                self.assertFalse(_artena_match(_load_fixture(name + ".jpg"), pipeline, "LobbyCandidate"))

    def test_artena_main_badges_task_edge_and_fever_variants(self):
        pipeline = _load_pipeline("artena_forge.json")
        states = {
            "main_ready": {"ChallengeReady", "FeverReady"},
            "main_upgrade": {"MainUpgrade", "FeverReady", "TaskGlow"},
            "bag_full": {"MainUpgrade", "BagFull", "FeverReady", "TaskGlow"},
            "bag_1010": set(),
            "fever_dark_61": {"TaskGlow"},
            "fever_dark_0": {"MainUpgrade", "TaskGlow"},
            "fever_dark_23": {"MainUpgrade", "TaskGlow"},
            "fever_95": set(),
            "fever_active_79": {"MainUpgrade", "FeverReady", "FeverFlames", "TaskGlow"},
            "fever_active_46": {"MainUpgrade", "FeverReady", "FeverFlames", "TaskGlow"},
        }
        nodes = ("ChallengeReady", "MainUpgrade", "BagFull", "FeverReady", "FeverFlames", "TaskGlow")
        for frame, expected in states.items():
            with self.subTest(frame=frame):
                img = _load_fixture(f"artena_{frame}.jpg")
                self.assertTrue(_artena_match(img, pipeline, "Main"))
                actual = {name for name in nodes if _artena_match(img, pipeline, name)}
                self.assertEqual(actual, expected)

    def test_artena_upgrade_cards_distinguish_affordable_red_price_and_gray_lock(self):
        pipeline = _load_pipeline("artena_forge.json")
        self.assertEqual(pipeline["Find_ArtenaCardUpgradeable"]["recognition"]["param"]["roi"], list(CARD_ROI))
        states = {
            "upgrades_all": ({0, 1, 2, 3, 4}, False),
            "upgrades_mixed": ({0, 1}, False),
            # 提示条把第 3 张卡压暗时，只点仍明亮的第 2、5 张卡。
            "upgrades_partial_funds": ({1, 4}, False),
            "upgrades_insufficient": (set(), False),
            "upgrades_locked": (set(), True),
        }
        for frame, (upgradeable, first_locked) in states.items():
            with self.subTest(frame=frame):
                img = _load_fixture(f"artena_{frame}.jpg")
                self.assertTrue(_artena_match(img, pipeline, "UpgradePanel"))
                self.assertFalse(_artena_match(img, pipeline, "Main"))
                actual = {
                    slot for slot in range(CARD_COUNT)
                    if _artena_match(img, pipeline, "CardUpgradeable", card_slot=slot)
                }
                self.assertEqual(actual, upgradeable)
                self.assertEqual(_artena_match(img, pipeline, "CardLock"), first_locked)
                self.assertEqual(_artena_match(img, pipeline, "CardSilver"), not first_locked)

    def test_secret_shop_sparse_normal_shelf_passes_buy_panel_and_blocks_dim_masks(self):
        real_shop = _load_fixture("secret_shop_sparse_normal.jpg")
        light = _buy_panel(real_shop)
        self.assertGreaterEqual(light, 80.0)

        # 模拟上一轮更亮/更满货架，真实短价格留黑新货架仍应通过 0.85 稳态门槛。
        brighter_prev = np.clip(real_shop.astype(np.float32) * 1.08, 0, 255).astype(np.uint8)
        old_shelf = _shelf(brighter_prev)
        shelf = _RefreshShelf(old_shelf, old_shelf, panel_light=_buy_panel(brighter_prev))

        # 经过空载暗帧后回到真实新货架，必须能判稳并完成跳变确认。
        blank_mask = np.clip(real_shop.astype(np.float32) * 0.25, 0, 255).astype(np.uint8)
        stable_blank, jumped_blank = shelf.observe(blank_mask)
        self.assertFalse(stable_blank)
        self.assertFalse(jumped_blank)

        # 半透明加载遮罩（0.55x 压暗）必须被拦截，不得误判停稳。
        dim_mask = np.clip(real_shop.astype(np.float32) * 0.55, 0, 255).astype(np.uint8)
        shelf.observe(dim_mask)
        stable_dim, _ = shelf.observe(dim_mask)
        self.assertFalse(stable_dim)

        # 切回真实无遮挡新货架（平移模拟不同商品）连读两帧即可判稳跳变。
        shifted_fresh = np.roll(real_shop, 120, axis=0)
        shelf.observe(shifted_fresh)
        stable_fresh, jumped_fresh = shelf.observe(shifted_fresh)
        self.assertTrue(stable_fresh)
        self.assertTrue(jumped_fresh)

    def test_net_banner_tint_matches_real_banner_and_rejects_normal_screens(self):
        net_cfg = _load_pipeline("common_network.json")
        banner = _load_fixture("net_banner_click_retry.jpg")
        home = _load_fixture("arena_home_clean.jpg")
        shop = _load_fixture("secret_shop_sparse_normal.jpg")

        for node_name in ("Find_NetBannerLeft", "Find_NetBannerRight"):
            cnt_banner, need = _color_match_count(banner, net_cfg[node_name])
            self.assertGreaterEqual(cnt_banner, need, f"{node_name} 应在真实断网横幅图命中")

            cnt_home, _ = _color_match_count(home, net_cfg[node_name])
            self.assertLess(cnt_home, need, f"{node_name} 不应在大厅图误命中")

            cnt_shop, _ = _color_match_count(shop, net_cfg[node_name])
            self.assertLess(cnt_shop, need, f"{node_name} 不应在秘密商店图误命中")

        # 横幅重试按钮正则严禁匹配通用「确认/确定/关闭/取消」，防止误点退出弹窗。
        patterns = net_cfg["OCR_NetBannerRetryBtn"]["recognition"]["param"]["expected"]
        self.assertTrue(any(re.search(p, "点击重试") for p in patterns))
        self.assertTrue(any(re.search(p, "重新连接") for p in patterns))
        for forbidden in ("确认", "确定", "关闭", "取消"):
            self.assertFalse(any(re.search(p, forbidden) for p in patterns), f"禁止匹配 {forbidden}")

    def test_home_bright_passes_clean_home_and_blocks_dim_overlay(self):
        startup_cfg = _load_pipeline("startup.json")
        home = _load_fixture("arena_home_clean.jpg")
        banner = _load_fixture("net_banner_click_retry.jpg")

        cnt_home, need = _color_match_count(home, startup_cfg["Find_HomeBright"])
        self.assertGreaterEqual(cnt_home, need)

        dim_home = np.clip(home.astype(np.float32) * 0.45, 0, 255).astype(np.uint8)
        cnt_dim, _ = _color_match_count(dim_home, startup_cfg["Find_HomeBright"])
        self.assertLess(cnt_dim, need)

        cnt_banner, _ = _color_match_count(banner, startup_cfg["Find_HomeBright"])
        self.assertLess(cnt_banner, need)

    def test_key_templates_match_real_screens_without_cross_hit(self):
        shop_cfg = _load_pipeline("secret_shop.json")
        arena_cfg = _load_pipeline("arena.json")
        shop = _load_fixture("secret_shop_sparse_normal.jpg")
        home = _load_fixture("arena_home_clean.jpg")
        prep = _load_fixture("side_story_quick_battle_prep.jpg")

        score_refresh, thr_refresh = _template_match_score(shop, shop_cfg["Find_ShopRefreshBtn"])
        self.assertGreaterEqual(score_refresh, thr_refresh)
        score_refresh_home, _ = _template_match_score(home, shop_cfg["Find_ShopRefreshBtn"])
        self.assertLess(score_refresh_home, thr_refresh)

        score_arena, thr_arena = _template_match_score(home, arena_cfg["Find_ArenaIcon"])
        self.assertGreaterEqual(score_arena, thr_arena)
        score_arena_prep, _ = _template_match_score(prep, arena_cfg["Find_ArenaIcon"])
        self.assertLess(score_arena_prep, thr_arena)

    def test_secret_shop_friendship_matches_two_shelf_rows_without_cross_hit(self):
        config = _load_pipeline("secret_shop.json")
        cfg = config["Find_ShopFriendship"]
        shop = _load_fixture("secret_shop_friendship.jpg")
        sparse_shop = _load_fixture("secret_shop_sparse_normal.jpg")
        for screen, expected_y in ((shop, 208), (sparse_shop, 426)):
            score, threshold, box = _template_match_score(screen[_ICON_STRIP], cfg, with_box=True)
            self.assertGreaterEqual(score, threshold)
            x, y, w, h = box
            self.assertAlmostEqual(x + w // 2 + _ICON_STRIP[1].start, 901, delta=3)
            self.assertAlmostEqual(y + h // 2 + _ICON_STRIP[0].start, expected_y, delta=3)

        negatives = {
            "equipment": shop[300:1065, 810:995],
            "heroes_and_equipment": sparse_shop[510:1065, 810:995],
            "lobby": _load_fixture("arena_home_clean.jpg")[_ICON_STRIP],
        }
        for name, strip in negatives.items():
            with self.subTest(name=name):
                score, threshold = _template_match_score(strip, cfg)
                self.assertLess(score, threshold)
        for node in ("Find_ShopCovenant", "Find_ShopMystic"):
            with self.subTest(node=node):
                score, threshold = _template_match_score(shop[_ICON_STRIP], config[node])
                self.assertLess(score, threshold)

    def test_startup_compact_announcement_close_requires_title_and_targets_cross(self):
        startup = _load_pipeline("startup.json")
        close = startup["CloseAnnouncement"]["recognition"]["param"]
        self.assertEqual(close["all_of"], ["WaitAnnouncement", "Find_NetLoginCancel"])
        self.assertEqual(close["box_index"], 1)
        node = _load_pipeline("common_network.json")["Find_NetLoginCancel"]
        param = node["recognition"]["param"]
        self.assertEqual(param["template"], ["login/LoginCancel.png", "login/LoginCancel_compact.png"])
        self.assertEqual(len(param["threshold"]), 2)

        def match(img, index):
            single = dict(param, template=[param["template"][index]], threshold=param["threshold"][index])
            return _template_match_score(img, {"recognition": {"param": single}}, with_box=True)

        scene = _load_fixture("startup_announcement_compact.jpg")
        original, original_threshold, _ = match(scene, 0)
        self.assertLess(original, original_threshold)
        score, threshold, box = match(scene, 1)
        self.assertGreaterEqual(score, threshold)
        x, y, w, h = box
        dx, dy, dw, dh = startup["CloseAnnouncement"]["action"]["param"]["target_offset"]
        self.assertGreater(w + dw, 0)
        self.assertGreater(h + dh, 0)
        self.assertAlmostEqual(x + dx + (w + dw) // 2, 1716, delta=3)
        self.assertAlmostEqual(y + dy + (h + dh) // 2, 113, delta=3)
        for name in ("arena_home_clean", "exit_game_popup", "startup_web_banner_popup", "artena_cn_lobby", "artena_bili_background"):
            with self.subTest(name=name):
                img = _load_fixture(name + ".jpg")
                for index in (0, 1):
                    score, threshold, _ = match(img, index)
                    self.assertLess(score, threshold)

    def test_startup_web_banner_popup_matches_close_and_rejects_normal_screens(self):
        startup_cfg = _load_pipeline("startup.json")
        popup = _load_fixture("startup_web_banner_popup.jpg")
        home = _load_fixture("arena_home_clean.jpg")
        shop = _load_fixture("secret_shop_sparse_normal.jpg")
        prep = _load_fixture("side_story_quick_battle_prep.jpg")

        score_popup, thr_close = _template_match_score(popup, startup_cfg["Find_WebBannerClose"])
        self.assertGreaterEqual(score_popup, thr_close)
        for name, img in (("home", home), ("shop", shop), ("prep", prep)):
            score_neg, _ = _template_match_score(img, startup_cfg["Find_WebBannerClose"])
            self.assertLess(score_neg, thr_close, f"Find_WebBannerClose 不应在 {name} 误命中")

        patterns = startup_cfg["OCR_WebBannerNoShow"]["recognition"]["param"]["expected"]
        self.assertTrue(any(re.search(p, "1天内不再查看") for p in patterns))
        self.assertTrue(any(re.search(p, "今日不再显示") for p in patterns))
        for node_name in ("StartUp", "LaunchGame", "CheckAnnouncementGone", "WaitHomeQuick", "WaitHomeAfterLogin", "ConfirmHomeSettled"):
            self.assertIn("[JumpBack]CloseWebBannerPopup", startup_cfg[node_name]["next"])
        self.assertIn("CloseWebBannerPopup", startup_cfg["Find_StartupLobbyUncovered"]["recognition"]["param"]["any_of"])

    def test_exit_game_popup_blocks_home_bright_and_keeps_cancel_guard(self):
        startup_cfg = _load_pipeline("startup.json")
        net_cfg = _load_pipeline("common_network.json")
        exit_popup = _load_fixture("exit_game_popup.jpg")

        # 真实「确定要结束游戏吗？」半透明黑罩必须被 Find_HomeBright 拦截，防止穿透 HomeFlag。
        cnt_home, need_home = _color_match_count(exit_popup, startup_cfg["Find_HomeBright"])
        self.assertLess(cnt_home, need_home)

        # 退出弹窗与断网横幅共用深蓝底框，NetWaitBanner 必须由 OCR_NetReconnectBanner 二次把关且不得匹配退出文案。
        self.assertIn("OCR_NetReconnectBanner", net_cfg["NetWaitBanner"]["recognition"]["param"]["all_of"])
        banner_patterns = net_cfg["OCR_NetReconnectBanner"]["recognition"]["param"]["expected"]
        self.assertFalse(any(re.search(p, "确定要结束游戏吗？") for p in banner_patterns))

        # 退出弹窗只允许取消，禁止误点「确认」。
        exit_patterns = net_cfg["OCR_ExitGamePrompt"]["recognition"]["param"]["expected"]
        if isinstance(exit_patterns, str):
            exit_patterns = [exit_patterns]
        self.assertTrue(any(re.search(p, "确定要结束游戏吗？") for p in exit_patterns))
        cancel_patterns = net_cfg["OCR_ExitGameCancel"]["recognition"]["param"]["expected"]
        if isinstance(cancel_patterns, str):
            cancel_patterns = [cancel_patterns]
        self.assertTrue(any(re.search(p, "取消") for p in cancel_patterns))
        self.assertFalse(any(re.search(p, "确认") for p in cancel_patterns))

    def test_timeout_diagnostic_logs_emitted_on_failure(self):
        # 1. 弱网恢复失败打印结构化诊断行
        ctx = MagicMock()
        ctx.tasker.stopping = False
        clock_vals = iter([0.0, 0.0, 22.0, 22.0])
        buf = io.StringIO()
        with patch.object(network_recovery, "observe_network", return_value=None), \
                patch.object(network_recovery, "_screencap", return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
                redirect_stdout(buf):
            res = network_recovery.recover_episode(
                ctx, np.zeros((10, 10, 3), dtype=np.uint8),
                clock=lambda: next(clock_vals, 22.0), blocked=True,
            )
        self.assertEqual(res.status, RecoveryStatus.FAILED)
        self.assertIn("[Network] 恢复失败", buf.getvalue())

        # 2. 竞技场单场等待失败打印结构化诊断行
        core = arena_npc_action.ArenaCore()
        core.awaiting = "出战"
        core.disconnected = False
        core._bought = False
        core._buy_attempts = 0
        core._business_window = Mock(return_value="failed")
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            self.assertEqual(core._one_fight(), "failed")
        self.assertIn("[Arena] 单场等待失败 awaiting=出战", buf2.getvalue())

    def test_common_lobby_icons_green_mask_across_backgrounds(self):
        startup = _load_pipeline("startup.json")
        cases = [
            (
                "Find_HomeSanctuaryIcon",
                ("arena_home_clean.jpg", "artena_cn_lobby.jpg"),
                ("artena_lobby.jpg", "artena_bili_background.jpg", "startup_web_banner_popup.jpg", "artena_main_ready.jpg"),
            ),
            (
                "Find_HomeSecretShopIcon",
                ("arena_home_clean.jpg", "artena_cn_lobby.jpg"),
                ("artena_lobby.jpg", "artena_bili_background.jpg", "startup_web_banner_popup.jpg", "artena_main_ready.jpg"),
            ),
            (
                "Find_CommonTopMail",
                ("arena_home_clean.jpg", "artena_lobby.jpg", "artena_cn_lobby.jpg"),
                ("artena_bili_background.jpg", "startup_web_banner_popup.jpg", "artena_main_ready.jpg"),
            ),
        ]
        for node_name, positives, negatives in cases:
            cfg = startup[node_name]
            self.assertTrue(cfg["recognition"]["param"].get("green_mask"), node_name)
            for fn in positives:
                with self.subTest(node=node_name, pos=fn):
                    score, threshold = _template_match_score(_load_fixture(fn), cfg)
                    self.assertGreaterEqual(score, threshold)
            for fn in negatives:
                with self.subTest(node=node_name, neg=fn):
                    score, threshold = _template_match_score(_load_fixture(fn), cfg)
                    self.assertLess(score, threshold)

    def test_auto_story_era6_episode_header_and_stage_state(self):
        cfg = _load_pipeline("auto_story.json")
        header = cfg["OCR_AutoStoryEpisodeHeader"]["recognition"]["param"]
        x, y, w, h = header["roi"]
        # 左上标题 ROI 需覆盖「第6时代Episode」(约 x=96..370) 及更长前缀章节标题
        self.assertLessEqual(x, 80)
        self.assertGreaterEqual(x + w, 580)
        self.assertLessEqual(y, 15)
        self.assertGreaterEqual(y + h, 85)

        patterns = header["expected"]
        if isinstance(patterns, str):
            patterns = [patterns]
        for title in ("Episode 1", "Episode 5", "第6时代Episode", "后记 Episode"):
            self.assertTrue(any(re.search(p, title) for p in patterns), f"应匹配标题: {title}")
        for non_title in ("冒险", "大厅", "竞技场", "战斗准备"):
            self.assertFalse(any(re.search(p, non_title) for p in patterns), f"不应误匹配: {non_title}")

        # 真机样本：第6时代 Episode 第1关未通关且已解锁，模板识别不应误判已通关或锁定
        era6_img = _load_fixture("auto_story_era6_episode.jpg")
        for node_name in ("Find_AutoStoryStageCleared", "Find_AutoStoryStageLocked"):
            score, threshold = _template_match_score(era6_img, cfg[node_name])
            self.assertLess(score, threshold, f"{node_name} 不应在第6时代未通关已解锁关卡误命中")

    def test_newbie_checkin_popup_roi_and_expected(self):
        startup = _load_pipeline("startup.json")
        btn_roi = startup["OCR_CheckinConfirmBtn"]["recognition"]["param"]["roi"]
        title_param = startup["OCR_CheckinTitle"]["recognition"]["param"]
        title_roi = title_param["roi"]

        # 确认按钮 ROI 需同时覆盖萌新签到(y=921..968)与普通签到(y=972..1016)
        self.assertLessEqual(btn_roi[0], 1500)
        self.assertGreaterEqual(btn_roi[0] + btn_roi[2], 1645)
        self.assertLessEqual(btn_roi[1], 915)
        self.assertGreaterEqual(btn_roi[1] + btn_roi[3], 1020)

        # 标题 ROI 需覆盖左上角「萌新玩家签到活动」(x=165..530, y=69..120)
        self.assertLessEqual(title_roi[0], 160)
        self.assertGreaterEqual(title_roi[0] + title_roi[2], 900)
        self.assertLessEqual(title_roi[1], 65)
        self.assertGreaterEqual(title_roi[1] + title_roi[3], 125)

        patterns = title_param["expected"]
        for title in ("梅露铃的签到奖励", "萌新玩家签到活动", "回归玩家签到活动"):
            self.assertTrue(any(re.search(p, title) for p in patterns), f"应匹配签到标题: {title}")
        for non_title in ("活动公告", "最新消息", "奖励发放"):
            self.assertFalse(any(re.search(p, non_title) for p in patterns), f"不应误匹配: {non_title}")

        # 确认真机样本已入库且尺寸为 1920x1080
        newbie_img = _load_fixture("startup_newbie_checkin.jpg")
        self.assertEqual(newbie_img.shape[:2], (1080, 1920))


if __name__ == "__main__":
    unittest.main()
