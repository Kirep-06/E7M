package repeataction

import (
	"encoding/json"
	"slices"
	"strings"
	"time"

	"e7m/agent/go-service/pkg/battleauto"
	"e7m/agent/go-service/pkg/recogtarget"
	"e7m/agent/go-service/taskersink/userlog"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

const (
	defaultRepeatCount = 3
	defaultIntervalMs  = 3000
	// pollIntervalMs is the recognition cadence inside each interval_ms wait window.
	pollIntervalMs   = 500
	innerActionEntry = "__RepeatUntilActionInner"
)

type repeatParams struct {
	inputPolicy
	PositionRisk      string          `json:"position_risk"`
	Action            string          `json:"action"`
	ActionParam       map[string]any  `json:"action_param"`
	CustomAction      string          `json:"custom_action"`
	CustomActionParam json.RawMessage `json:"custom_action_param"`
	RetryNode         string          `json:"retry_node"`
	RepeatCount       int             `json:"repeat_count"`
	IntervalMs        int64           `json:"interval_ms"`
	TotalMs           int64           `json:"total_ms"`
}

type repeatUntilFoundParam struct {
	repeatParams
	FastFirstPoll bool     `json:"fast_first_poll"`
	WaitNodes     []string `json:"wait_nodes"`
}
type repeatUntilNotFoundParam struct {
	repeatParams
	WaitNode string `json:"wait_node"`
}

// RepeatUntilFoundAction repeats a built-in or custom action until any wait node hits.
type RepeatUntilFoundAction struct{}

var _ maa.CustomActionRunner = &RepeatUntilFoundAction{}

func (a *RepeatUntilFoundAction) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if arg == nil {
		return false
	}
	p := repeatUntilFoundParam{FastFirstPoll: true}
	if err := json.Unmarshal([]byte(arg.CustomActionParam), &p); err != nil {
		log.Error().Err(err).Str("component", "RepeatUntilFoundAction").Msg("failed to parse params")
		return false
	}
	actionNode, ok := p.actionNode()
	if !ok {
		log.Error().Str("component", "RepeatUntilFoundAction").Msg("either action or custom_action is required")
		return false
	}
	return runRepeatUntil(ctx, arg, "RepeatUntilFoundAction", actionNode, p.WaitNodes, p.repeatParams, true)
}

// RepeatUntilNotFoundAction repeats a built-in or custom action until the wait node misses.
type RepeatUntilNotFoundAction struct{}

var _ maa.CustomActionRunner = &RepeatUntilNotFoundAction{}

func (a *RepeatUntilNotFoundAction) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if arg == nil {
		return false
	}
	var p repeatUntilNotFoundParam
	if err := json.Unmarshal([]byte(arg.CustomActionParam), &p); err != nil {
		log.Error().Err(err).Str("component", "RepeatUntilNotFoundAction").Msg("failed to parse params")
		return false
	}
	var waitNodes []string
	if p.WaitNode != "" {
		waitNodes = []string{p.WaitNode}
	}
	actionNode, ok := p.actionNode()
	if !ok {
		log.Error().Str("component", "RepeatUntilNotFoundAction").Msg("either action or custom_action is required")
		return false
	}
	return runRepeatUntil(ctx, arg, "RepeatUntilNotFoundAction", actionNode, waitNodes, p.repeatParams, false)
}

func (p repeatParams) actionNode() (map[string]any, bool) {
	node, ok := buildActionNode(p.Action, p.CustomAction, p.CustomActionParam)
	if !ok {
		return nil, false
	}
	if p.ActionParam != nil {
		if p.Action == "" {
			return nil, false
		}
		for _, key := range []string{"target_offset", "repeat", "custom_action"} {
			if _, ok := p.ActionParam[key]; ok {
				return nil, false
			}
		}
		node["param"] = p.ActionParam
	}
	return node, true
}

func buildActionNode(action, customAction string, raw json.RawMessage) (map[string]any, bool) {
	if (action == "") == (customAction == "") {
		return nil, false
	}
	if customAction != "" {
		switch customAction {
		case "RepeatUntilFoundAction", "RepeatUntilNotFoundAction", "SubTask":
			return nil, false
		}
		params := map[string]any{"custom_action": customAction}
		if len(raw) > 0 {
			var v map[string]any
			if json.Unmarshal(raw, &v) != nil || v == nil {
				return nil, false
			}
			params["custom_action_param"] = v
		}
		return map[string]any{"type": "Custom", "param": params}, true
	}
	switch action {
	case "Click", "Swipe", "LongPress", "ClickKey", "LongPressKey":
		return map[string]any{"type": action, "param": map[string]any{}}, len(raw) == 0
	}
	return nil, false
}

func runInput(ctx *maa.Context, box maa.Rect, actionNode map[string]any) (*maa.ActionDetail, error) {
	return ctx.RunAction(innerActionEntry, box, "", map[string]any{
		innerActionEntry: map[string]any{
			// 临时节点只执行一次动作，显式清零 Framework 的节点级默认等待，
			// 使 intervalMs 成为动作完成后、轮询识别前唯一的主动等待窗口。
			"pre_delay":  0,
			"post_delay": 0,
			"rate_limit": 0,
			"action":     actionNode,
		},
	})
}

// Polling and retry semantics follow MaaEnd 261af40c2, common/repeataction/action.go.
// E7M retains the original gesture parameters, click area and exploration result.
func runRepeatUntil(
	ctx *maa.Context,
	arg *maa.CustomActionArg,
	component string,
	actionNode map[string]any,
	waitNodes []string,
	p repeatParams,
	untilFound bool,
) bool {
	repeatCount, intervalMs := p.RepeatCount, p.IntervalMs
	if len(waitNodes) == 0 || intervalMs < 0 || p.TotalMs < 0 {
		log.Error().
			Str("component", component).
			Int("wait_nodes", len(waitNodes)).
			Int64("interval_ms", intervalMs).
			Msg("invalid params")
		return false
	}

	if repeatCount <= 0 {
		repeatCount = defaultRepeatCount
	}
	if intervalMs == 0 {
		intervalMs = defaultIntervalMs
	}

	box, ok := inputBox(arg.CurrentTaskName, arg.Box)
	if !ok {
		return false
	}
	name := arg.CurrentTaskName
	// 复用业务等待的当前帧，不增加截图或轮询。
	if untilFound && slices.Contains(waitNodes, "InLogin") && !strings.HasPrefix(name, "OpenGame") && !strings.HasPrefix(name, "__Equipment") {
		if i := slices.Index(waitNodes, "InDateChange"); i >= 0 {
			waitNodes[i] = "InBusinessDateOrTitle"
		} else if name == "__ScenePrivateGuildMenu" {
			waitNodes[slices.Index(waitNodes, "InLogin")] = "InBusinessLoginOrTitle"
		}
	}
	var deadline time.Time
	if p.TotalMs > 0 {
		deadline = time.Now().Add(time.Duration(p.TotalMs) * time.Millisecond)
	}
	networkControl := name == networkRetry || name == networkClose
	if networkControl {
		node, err := ctx.GetNode(name)
		if err != nil || node == nil {
			return false
		}
		if raw, ok := node.Attach[networkDeadlineKey]; ok {
			ms, valid := raw.(float64)
			if !valid || ms <= 0 {
				return false
			}
			deadline = time.UnixMilli(int64(ms))
		}
	}
	var stageDeadline time.Time
	if name == "OpenGamePatchDownload" {
		ctx = startupContext(ctx)
		if ctx == nil {
			return false
		}
		if deadline.IsZero() || ctx.SetAnchor("__E7MPatchDeadline", deadline.Format(time.RFC3339Nano)) != nil {
			return false
		}
		stageDeadline = deadline
	}
	task := ctx.GetTasker()
	if task == nil {
		return false
	}
	ctrl := task.GetController()
	if ctrl == nil {
		return false
	}
	custom := actionNode["type"] == "Custom"
	source, detail := name, arg.RecognitionDetail
	rejected := false
	// 网络恢复后可确认已到达的后继，不能在原输入期限外补点。
	recovered := false
	expired := func() bool { return !deadline.IsZero() && !time.Now().Before(deadline) }
	stopping := func() bool {
		return rejected || task.Stopping() || (!recovered && expired())
	}
	limit := repeatCount
	// 有业务进度记录的同一操作跨重登入账。连续剧情每段单独计数，沿用五段上限。
	var usage *inputUsage
	var signPage pageBody
	identity := ""
	peer, err := signInPeer(ctx, name)
	if err != nil {
		return false
	}
	if peer != "" {
		p.Peer = peer
	}
	resumeInput := false
	business := strings.HasPrefix(name, "__") && !strings.HasPrefix(name, "__Equipment") || strings.HasPrefix(name, "Episode") && name != "EpisodeSkipStory" && name != "EpisodeConfirmStory"
	if networkControl || peer != "" || business && p.After != nil && repeatCount <= defaultRepeatCount {
		usage = p.usage(ctx, name, repeatCount, true)
		if usage == nil {
			return false
		}
		usage.enterLayer(exitLayer(name))
		if peer != "" {
			img, err := ctrl.CacheImage()
			if err != nil || img == nil {
				return false
			}
			signPage = sampleBody(img)
			identity = usage.signInIdentity(signPage)
			if identity == "" {
				return false
			}
		} else if p.Identity {
			identity = inputIdentity(detail)
			if identity == "" || (name == "__ArenaNpcPick" && usage.ChangedNPC == identity) {
				return false
			}
		}
		if !networkControl && peer == "" {
			epoch := userlog.LoginEpoch(arg.TaskID)
			// MVP 动画可能短暂遮住按钮。同一结算重入也要重新观察完整窗口，沿用已发送次数。
			resumeInput = (epoch > usage.LoginEpoch || name == "EpisodeConfirmMvp") && usage.Sent[identity] > 0
			usage.LoginEpoch = epoch
			if p.Resume != "" && !p.observeReentry(ctx, usage, identity, retrySource(detail, name, matchedText), time.Duration(intervalMs)*time.Millisecond) {
				return false
			}
			if !deadline.IsZero() {
				if original := usage.Deadlines[identity]; original != 0 {
					deadline = time.Unix(0, original)
				} else {
					if usage.Deadlines == nil {
						usage.Deadlines = map[string]int64{}
					}
					usage.Deadlines[identity] = deadline.UnixNano()
				}
			}
		}
	}
	arenaAuto := name == "__ArenaEnableAuto"
	autoSent := resumeInput
	resumedSamples := retrySamples{risk: repeatRisk(p.PositionRisk)}
	autoSamples := retrySamples{risk: repeatRisk(p.PositionRisk)}
	batch := shopObservation(name, untilFound, waitNodes)
	checkWindowEnd := batch != nil || resumeInput || arenaAuto || name == "__ArenaBuyFriendship" || name == "__ExploreConfirmStage"
	// 首击沿用候选帧作为观察起点，补点在原等待窗口内重新积累连续证据。
	var episodeBoxes []maa.Rect
	if name == "__ScenePrivateOpenEpisode" {
		episodeBoxes = []maa.Rect{box}
	}

	act := func() (*maa.ActionDetail, error) {
		if expired() {
			rejected = true
			return nil, nil
		}
		if resumeInput && !arenaAuto && !resumedSamples.fresh(time.Duration(intervalMs)*time.Millisecond) {
			rejected = true
			return nil, nil
		}
		resumedSamples.reset()
		if name == "__ScenePrivateOpenEpisode" {
			observed := episodeBoxes
			episodeBoxes = nil
			if len(observed) == 0 {
				return nil, nil
			}
			// 复用本轮借用的控制器，再次 GetController 会使后续观察的句柄失效。
			job, err := ctrl.PostScreencap()
			if err != nil || job == nil || !job.Wait().Success() {
				return nil, nil
			}
			img, err := ctrl.CacheImage()
			if err != nil || img == nil || stopping() {
				return nil, nil
			}
			d, err := ctx.RunRecognition(p.RetryNode, img)
			if err != nil || d == nil || !d.Hit || recogtarget.CheckPosition(recogtarget.RiskNormal, append(observed, d.Box)...).Reason != "" {
				return nil, nil
			}
			box = d.Box
		}
		if arenaAuto && autoSent {
			// Recheck the switch immediately before sending the click. A transition
			// returns to observation without consuming the input budget.
			job, err := ctrl.PostScreencap()
			if err != nil || job == nil || !job.Wait().Success() || stopping() {
				return nil, nil
			}
			img, err := ctrl.CacheImage()
			if err != nil || img == nil {
				return nil, nil
			}
			if on, valid := battleauto.Check(ctx, img, "__ArenaField"); !valid || on {
				return nil, nil
			}
			d, err := ctx.RunRecognition("__ArenaEnableAutoSource", img)
			observed := autoSamples.boxes
			if len(observed) == 0 {
				observed = []maa.Rect{box}
			}
			if err != nil || d == nil || !d.Hit || recogtarget.CheckPosition(recogtarget.RiskNormal, append(observed, d.Box)...).Reason != "" {
				return nil, nil
			}
			box = d.Box
		}
		current := actionNode
		if custom {
			if detail == nil {
				rejected = true
				return nil, nil
			}
			current, ok = innerAction(ctx, arg, actionNode, source, detail.ID)
			if !ok {
				rejected = true
				return nil, nil
			}
		}
		if stopping() || expired() {
			rejected = true
			return nil, nil
		}
		if usage != nil {
			if !usage.reserve(ctx, identity, limit) || stopping() {
				rejected = true
				return nil, nil
			}
		}
		if arenaAuto {
			// 截图失败或复核不足时只观察，不能沿用上次的点击框。
			if autoSent && !autoSamples.fresh(time.Duration(intervalMs)*time.Millisecond) {
				return nil, nil
			}
			autoSent = true
			autoSamples.reset()
		}
		result, err := runInput(ctx, box, current)
		if custom && (err != nil || result == nil || !result.Success) {
			rejected = true
		}
		return result, err
	}
	recoverable := !networkControl && !slices.Contains(waitNodes, "InArenaDisconnected") && (!untilFound || slices.Contains(waitNodes, networkVisible) || slices.Contains(waitNodes, "InNetworkDiamond") && slices.Contains(waitNodes, "InNetworkPrompt"))
	var blackUntil time.Time
	observe := func() (result observation) {
		var frame retryFrame
		if resumeInput {
			frame.started = time.Now()
			frame.source = p.RetryNode
			defer func() {
				if result != unsatisfied {
					resumedSamples.reset()
				}
			}()
		}
		if arenaAuto {
			defer func() {
				if result != unsatisfied {
					autoSamples.reset()
				}
			}()
		}
		// 网络、遮挡、截图失败或入口消失都中断本段观察。
		previous := episodeBoxes
		episodeBoxes = nil
		job, err := ctrl.PostScreencap()
		if err != nil || job == nil {
			return unknown
		}
		job.Wait()
		if ((batch != nil || resumeInput || arenaAuto || name == "__ScenePrivateOpenEpisode") && !job.Success()) || (batch != nil && stopping()) {
			return unknown
		}
		img, err := ctrl.CacheImage()
		if err != nil || img == nil {
			return unknown
		}
		if !untilFound && (name == "__WorldBossLaunch" || name == "__ArenaNpcStart" || name == "__ArenaPvpStart") {
			interrupt := "__ArenaInputInterrupted"
			if name == "__WorldBossLaunch" {
				interrupt = "__WorldBossInterrupted"
			}
			if d, err := ctx.RunRecognition(interrupt, img); err == nil && d != nil && d.Hit {
				return satisfied
			}
		}
		// 只在正常命中或开窗完整未命中时复用同帧结果。网络、遮挡、异常返回原观察链，沿用同一张图。
		if recoverable && batch != nil && !resumeInput {
			result, err := ctx.RunRecognitionDirect(batch.Type, batch.Param, img)
			if err == nil && untilFound && shopOpenPending(result, waitNodes) {
				blackUntil = time.Time{}
				recovered = false
				return unsatisfied
			}
			if err == nil && shopObserved(result, untilFound, waitNodes[0]) {
				if !untilFound {
					blackUntil = time.Time{}
				}
				return satisfied
			}
		}
		if recoverable {
			visible, err := ctx.RunRecognition(networkVisible, img)
			if err == nil && visible != nil && visible.Hit {
				result := waitNetwork(ctx, task, name, waitNodes, stageDeadline)
				if result == interrupted {
					recovered = stageDeadline.IsZero()
					return networkResumed
				}
				return result
			}
		}
		// 自动战斗是开关。头像栏出现后，本场只等结算，不能再次切换。
		if arenaAuto {
			on, valid := battleauto.Check(ctx, img, "")
			if !valid {
				return unknown
			}
			if on {
				return satisfied
			}
		}
		pendingUnknown := false
		state := checkTargets(waitNodes, untilFound, func(node string) (*maa.RecognitionDetail, error) {
			d, err := ctx.RunRecognition(node, img)
			if err == nil && d != nil && d.Hit {
				if resumeInput && node == p.RetryNode {
					frame.detail = d
				}
				if custom && node == "__ExplorePending" {
					frame := retryFrame{detail: d}
					if !frame.readEvidence() {
						pendingUnknown = true
					} else {
						source, detail, box = node, d, d.Box
					}
				}
				if node == "__ArenaNpcPickSettled" && name == "__ArenaNpcPick" {
					if changed, err := ctx.RunRecognition("__ArenaNpcChanged", img); err != nil || changed == nil {
						rejected = true
					} else if changed.Hit {
						usage.ChangedNPC = identity
						if !usage.save(ctx) {
							rejected = true
						}
					}
				}
				if arenaAuto {
					field, err := ctx.RunRecognition("__ArenaField", img)
					if err != nil || field == nil || !field.Hit {
						autoSamples.reset()
					} else if autoSamples.record(&retryFrame{detail: d, bounds: img.Bounds(), started: time.Now()}) {
						box = d.Box
					}
				}
				if node == "__ShopEnergyFree" {
					box = d.Box
				}
			}
			return d, err
		})
		if recoverable && (state != satisfied || !untilFound) {
			black, err := ctx.RunRecognition(blackScreen, img)
			if err == nil && black != nil && black.Hit {
				if blackUntil.IsZero() {
					blackUntil = time.Now().Add(20 * time.Second)
				}
				if !time.Now().Before(blackUntil) {
					return aborted
				}
				return interrupted
			}
			blackUntil = time.Time{}
		}
		if pendingUnknown {
			// 次元探险用占位框表示画面未明。只在原操作期限内观察。
			if deadline.IsZero() || expired() {
				return aborted
			}
			return interrupted
		}
		if state == unsatisfied && name == "__ExploreConfirmStage" {
			d, err := ctx.RunRecognition(p.RetryNode, img)
			if err != nil || d == nil {
				return aborted
			}
			if !d.Hit {
				return satisfied
			}
			box = d.Box
		}
		if state == unsatisfied && name == "__ScenePrivateOpenEpisode" {
			d, err := ctx.RunRecognition(p.RetryNode, img)
			if err != nil || d == nil || !d.Hit {
				return unknown
			}
			episodeBoxes = append(previous, d.Box)
			if len(previous) > 0 && recogtarget.CheckPosition(recogtarget.RiskNormal, episodeBoxes...).Reason != "" {
				episodeBoxes = []maa.Rect{d.Box}
			}
		}
		if state == unsatisfied && signPage != nil {
			body := sampleBody(img)
			if signPage.changed(body) {
				return satisfied
			}
			if !signPage.stable(body) {
				return unknown
			}
		}
		if state == unsatisfied && name == "__ArenaNpcPick" {
			if d, err := ctx.RunRecognition(p.RetryNode, img); err == nil && d != nil && d.Hit && inputIdentity(d) == identity {
				box = d.Box
			} else {
				return aborted
			}
		}
		// 重登后只用原轮询帧重新确认同一操作；等待节点已经识别过的目标不再重复识别。
		if resumeInput && !arenaAuto && state == unsatisfied {
			frame.bounds = img.Bounds()
			frame.recognize = func(node string) (*maa.RecognitionDetail, error) { return ctx.RunRecognition(node, img) }
			clear, err := frame.recognize("InBusinessInputClear")
			if err != nil || clear == nil || !clear.Hit {
				return unknown
			}
			target, ok := frame.target(arg)
			if !ok || p.Identity && inputIdentity(frame.detail) != identity || custom && !frame.readEvidence() {
				return unknown
			}
			latest, ok := inputBox(name, target)
			if !ok || !resumedSamples.record(&frame) {
				return unknown
			}
			box = latest
		}
		if state != satisfied {
			recovered = false
		}
		return state
	}
	if usage != nil {
		if previous := usage.Sent[identity]; previous > 0 {
			repeatCount -= previous
			if repeatCount <= 0 {
				return false
			}
			if signPage != nil || resumeInput {
				// 重登或重入同一签到页，重新观察完整窗口后才允许再发。
				repeatCount++
				act = skipInitial(act)
			}
		}
	}
	if !repeatAfter(firstObservation(name, untilFound), component, checkWindowEnd, repeatCount, time.Duration(intervalMs)*time.Millisecond, stopping, act, observe) {
		return false
	}
	if recovered && expired() {
		return !task.Stopping()
	}
	if p.TotalMs > 0 && (p.RetryNode == "__ExplorePending" || name == "__SecretShopOpenRefresh" || name == "__SecretShopBookBuy" || name == "__SecretShopMedalBuy" || name == "__SecretShopPointsBuy") {
		remaining := time.Until(deadline).Milliseconds()
		return remaining > 0 && ctx.OverridePipeline(map[string]any{name: map[string]any{"timeout": remaining}}) == nil
	}
	return !stopping()
}

func skipInitial(act func() (*maa.ActionDetail, error)) func() (*maa.ActionDetail, error) {
	initial := true
	return func() (*maa.ActionDetail, error) {
		if initial {
			initial = false
			return nil, nil
		}
		return act()
	}
}

func repeat(component string, checkWindowEnd bool, count int, window time.Duration, stopping func() bool,
	act func() (*maa.ActionDetail, error), observe func() observation,
) bool {
	return repeatAfter(pollIntervalMs*time.Millisecond, component, checkWindowEnd, count, window, stopping, act, observe)
}

// 只提前商店开窗的首次正向观察。付款和刷新确认仍按原节奏等待消失。
func firstObservation(name string, untilFound bool) time.Duration {
	if untilFound {
		switch name {
		case "__SecretShopOpenRefresh", "__SecretShopBookBuy", "__SecretShopMedalBuy", "__SecretShopPointsBuy":
			return 250 * time.Millisecond
		}
	}
	return pollIntervalMs * time.Millisecond
}

func repeatAfter(first time.Duration, component string, checkWindowEnd bool, count int, window time.Duration, stopping func() bool,
	act func() (*maa.ActionDetail, error), observe func() observation,
) bool {
	for i := 0; i < count && !stopping(); i++ {
		if _, err := act(); err != nil {
			log.Warn().Err(err).Str("component", component).Int("attempt", i+1).Msg("inner action failed")
		}
		deadline := time.Now().Add(window)
		delay := first
		for !stopping() {
			remaining := time.Until(deadline)
			if remaining <= 0 {
				break
			}
			time.Sleep(min(delay, remaining))
			delay = pollIntervalMs * time.Millisecond
			if stopping() {
				return false
			}
			captured := time.Now()
			state := observe()
			// 识别耗时可能跨过当前窗口或网络恢复后的新窗口。补点前再观察一次。
			if checkWindowEnd && i+1 < count && (state == unknown || state == unsatisfied) && captured.Before(deadline) && !time.Now().Before(deadline) {
				if stopping() {
					return false
				}
				state = observe()
				if state == unknown {
					return false
				}
			}
			switch state {
			case aborted:
				return false
			case networkResumed:
				deadline = time.Now().Add(window)
			case interrupted:
				if next := time.Now().Add(2 * pollIntervalMs * time.Millisecond); next.After(deadline) {
					deadline = next
				}
			case satisfied:
				return !stopping()
			}
		}
	}
	return false
}

type observation uint8

const (
	unknown observation = iota
	unsatisfied
	satisfied
	interrupted
	networkResumed
	aborted
)

func checkTargets(nodes []string, untilFound bool, recognize func(string) (*maa.RecognitionDetail, error)) observation {
	// MaaEnd 的等待消失分支将识别错误或空结果也视为消失。
	result := unsatisfied
	for _, node := range nodes {
		detail, err := recognize(node)
		if err != nil || detail == nil {
			if !untilFound {
				return satisfied
			}
			result = unknown
			continue
		}
		if detail.Hit == untilFound {
			return satisfied
		}
	}
	return result
}
