package repeataction

import (
	"encoding/json"
	"errors"
	"slices"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"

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

type repeatUntilFoundParam struct {
	inputPolicy
	PositionRisk string `json:"position_risk"`
	// Action is a built-in action type (e.g. "Click"). Mutually exclusive
	// with CustomAction; exactly one of them must be provided.
	Action string `json:"action"`
	// CustomAction repeats a registered custom action (e.g. "AutoAltClickAction").
	CustomAction string `json:"custom_action,omitempty"`
	// CustomActionParam is forwarded to the custom action as-is.
	CustomActionParam json.RawMessage `json:"custom_action_param,omitempty"`
	FastFirstPoll     bool            `json:"fast_first_poll,omitempty"`
	WaitNodes         []string        `json:"wait_nodes"`
	RetryNode         string          `json:"retry_node,omitempty"`
	RepeatCount       int             `json:"repeat_count,omitempty"`
	IntervalMs        int64           `json:"interval_ms,omitempty"`
}

type repeatUntilNotFoundParam struct {
	inputPolicy
	PositionRisk      string          `json:"position_risk"`
	Action            string          `json:"action"`
	CustomAction      string          `json:"custom_action,omitempty"`
	CustomActionParam json.RawMessage `json:"custom_action_param,omitempty"`
	WaitNode          string          `json:"wait_node"`
	RetryNode         string          `json:"retry_node,omitempty"`
	RepeatCount       int             `json:"repeat_count,omitempty"`
	IntervalMs        int64           `json:"interval_ms,omitempty"`
}

// RepeatUntilFoundAction repeats a built-in or custom action until any wait node hits.
type RepeatUntilFoundAction struct{}

var _ maa.CustomActionRunner = &RepeatUntilFoundAction{}

func (a *RepeatUntilFoundAction) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if arg == nil {
		return false
	}
	var p repeatUntilFoundParam
	if err := json.Unmarshal([]byte(arg.CustomActionParam), &p); err != nil {
		log.Error().Err(err).Str("component", "RepeatUntilFoundAction").Msg("failed to parse params")
		return false
	}
	actionNode, ok := buildActionNode(p.Action, p.CustomAction, p.CustomActionParam)
	if !ok {
		log.Error().Str("component", "RepeatUntilFoundAction").Msg("either action or custom_action is required")
		return false
	}
	return runRepeatUntil(ctx, arg, "RepeatUntilFoundAction", actionNode, p.WaitNodes, p.RetryNode, repeatRisk(p.PositionRisk), p.inputPolicy, p.RepeatCount, p.IntervalMs, true, p.FastFirstPoll)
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
	actionNode, ok := buildActionNode(p.Action, p.CustomAction, p.CustomActionParam)
	if !ok {
		log.Error().Str("component", "RepeatUntilNotFoundAction").Msg("either action or custom_action is required")
		return false
	}
	return runRepeatUntil(ctx, arg, "RepeatUntilNotFoundAction", actionNode, waitNodes, p.RetryNode, repeatRisk(p.PositionRisk), p.inputPolicy, p.RepeatCount, p.IntervalMs, false, false)
}

// buildActionNode constructs the v2 action override for the inner node. When
// customAction is set, it wraps the custom action (and its param); otherwise it
// falls back to the built-in action type. Returns false when neither is given.
func buildActionNode(action, customAction string, customActionParam json.RawMessage) (map[string]any, bool) {
	if customAction != "" {
		param := map[string]any{"custom_action": customAction}
		if len(customActionParam) > 0 {
			var v any
			if err := json.Unmarshal(customActionParam, &v); err != nil {
				log.Warn().Err(err).Str("custom_action", customAction).Msg("invalid custom_action_param, forwarding empty param")
			} else {
				param["custom_action_param"] = v
			}
		}
		return map[string]any{"type": "Custom", "param": param}, true
	}
	if action != "" {
		return map[string]any{"type": action, "param": map[string]any{}}, true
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

func runRepeatUntil(
	ctx *maa.Context,
	arg *maa.CustomActionArg,
	component string,
	actionNode map[string]any,
	waitNodes []string,
	retryNode string,
	risk recogtarget.Risk,
	policy inputPolicy,
	repeatCount int,
	intervalMs int64,
	untilFound, fastFirstPoll bool,
) bool {
	if len(waitNodes) == 0 || intervalMs < 0 || risk == 0 {
		log.Error().
			Str("component", component).
			Int("wait_nodes", len(waitNodes)).
			Int64("interval_ms", intervalMs).
			Msg("invalid params")
		return false
	}

	if intervalMs == 0 {
		intervalMs = defaultIntervalMs
	}

	if ctx == nil {
		return false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return false
	}
	if task.GetController() == nil {
		return false
	}
	// 还原原始末拍，保留当前动作名及同帧子树。等待和补点不得再启动前置复拍。
	firstDetail, err := recogtarget.Unwrap(ctx, arg.RecognitionDetail)
	if err != nil || firstDetail.Name != arg.CurrentTaskName || firstDetail.Box != arg.Box {
		return false
	}
	current := *arg
	current.RecognitionDetail = firstDetail
	arg = &current
	sources := make(map[string]string)
	for _, name := range append([]string{retryNode}, waitNodes...) {
		if name == "" || sources[name] != "" {
			continue
		}
		b, err := recogtarget.Resolve(ctx, name)
		if err != nil || name == arg.CurrentTaskName && b.PositionRisk != "" && repeatRisk(b.PositionRisk) != risk {
			return false
		}
		sources[name] = b.Source
	}
	// 只有明确提供了只读复核来源的原生 Click 才允许补点。
	repeatCount = attemptLimit(actionNode, retryNode, repeatCount)
	window := time.Duration(intervalMs) * time.Millisecond
	samples := retrySamples{risk: risk}
	sent := 0
	var resumeUntil, until, blockedUntil time.Time
	var source retryIdentity
	if repeatCount > 1 && (policy.After != nil || retryNode == arg.CurrentTaskName) {
		source = retrySource(arg.RecognitionDetail, retryNode, matchedText)
	}
	var initial *inputUsage
	if policy.After != nil && repeatCount > 1 {
		usage := policy.usage(ctx, arg.CurrentTaskName, repeatCount, true)
		if usage == nil || usage.Sent[""] >= repeatCount || !policy.observeReentry(ctx, usage, source, window) {
			return false
		}
		initial = usage
		sent = usage.Sent[""]
		if sent > 0 {
			resumeUntil, samples.changed = usage.resume(source, window)
			if resumeUntil.IsZero() {
				return false
			}
			if usage.Pending.BlockedUntil != 0 {
				blockedUntil = time.Unix(0, usage.Pending.BlockedUntil)
			}
		}
	}
	reached := false
	// 竞技场有独立断线分流，等待消失的动作也有自己的回执语义。
	recoverable := untilFound && !slices.Contains(waitNodes, "InArenaDisconnected") &&
		(slices.Contains(waitNodes, "__ScenePrivateNetworkVisible") ||
			slices.Contains(waitNodes, "InNetworkDiamond") && slices.Contains(waitNodes, "InNetworkPrompt"))
		// 同一击反复遇到遮挡仍共用首次截止时间，未知过渡帧不能续期。
	blocked := false
	observe := func() observation {
		f := retryFrame{started: time.Now(), source: retryNode}
		img := recogtarget.FreshImage(task)
		if img == nil || img.Bounds().Empty() || task.Stopping() {
			samples.reset()
			return unknown
		}
		f.bounds = img.Bounds()
		var network bool
		f.recognize = func(node string) (*maa.RecognitionDetail, error) {
			d, err := ctx.RunRecognition(sources[node], img)
			if err == nil && d != nil {
				if d.Name != sources[node] {
					return nil, errUnsafeRetry
				}
				d.Name = node
				network = recoverable && d.Hit && (node == "InNetworkDiamond" || node == "InNetworkPrompt" || node == "__ScenePrivateNetworkVisible")
			}
			// Found 的首项是目标；命中过目标时不再允许沿旧入口续点。
			if untilFound && node == waitNodes[0] && err == nil && d != nil && d.Hit {
				reached = true
			}
			return d, err
		}
		// 先核结果和中断。最后一次发出后只看结果，不再运行补点来源。
		state := checkTargets(waitNodes, untilFound, f.lookup)
		if recoverable && (network || state != satisfied || blocked) {
			if blocked && !time.Now().Before(blockedUntil) {
				return aborted
			}
			const black = "SceneWaitBlackScreenLoadingExitSource"
			d, err := ctx.RunRecognition(black, img)
			if err != nil || d == nil || d.Name != black || task.Stopping() {
				samples.reset()
				if blocked {
					return interrupted
				}
				return unknown
			}
			if d.Hit || network {
				samples.reset()
				if blockedUntil.IsZero() {
					blockedUntil = f.started.Add(20 * time.Second)
				}
				blocked = true
				if !time.Now().Before(blockedUntil) {
					return aborted
				}
				if !d.Hit {
					if result := waitNetwork(ctx, task, arg.CurrentTaskName, waitNodes, blockedUntil); result != interrupted {
						return result
					}
				}
				return interrupted
			}
			if blocked {
				// 从第一张无遮挡画面重新计时，父级回跳也使用这次观察的期限。
				blocked = false
				until = time.Now().Add(window)
				if state != satisfied {
					return interrupted
				}
			}
		}
		if state != unsatisfied || sent >= repeatCount || task.Stopping() {
			samples.reset()
			return state
		}
		if samples.changed {
			return unknown
		}
		_, ok := f.target(arg)
		if !ok || time.Since(f.started) >= window || task.Stopping() {
			// 失帧和位移可以重新观察。有效变值后即使恢复原读数，也只核原回执。
			var current retryIdentity
			if !ok && source.Path != "" && f.detail != nil && inside(f.detail.Box, f.bounds) {
				current = retrySource(f.detail, retryNode, matchedText)
			}
			samples.reject(source, current)
			return unknown
		}
		if !samples.record(&f) {
			return unknown
		}
		return unsatisfied
	}
	act := func() (*maa.ActionDetail, error) {
		first := sent == 0
		box := arg.Box
		if !first {
			node, err := ctx.GetNode(arg.CurrentTaskName)
			if err != nil || !selfTarget(node) || !samples.fresh(window) {
				return nil, errUnsafeRetry
			}
			// 框架同帧选择的子结果必须与最终动作框严格一致。
			target, err := recogtarget.SelectDetail(ctx, sources[retryNode], samples.last)
			if err != nil || target == nil || target.Box != samples.last.Box {
				return nil, errUnsafeRetry
			}
			box = samples.last.Box
		}
		// 首击和补点均按最新的完整图标复核，仅在发送时取双问号中下部。
		if arg.CurrentTaskName == "__ScenePrivateOpenSecretShop" {
			if box[2] != 45 || box[3] != 32 {
				return nil, errUnsafeRetry
			}
			box = maa.Rect{box[0] + 12, box[1] + 18, 21, 12}
		}
		if task.Stopping() {
			return nil, errUnsafeRetry
		}
		if policy.After != nil {
			usage := initial
			if !first || usage == nil {
				usage = policy.usage(ctx, arg.CurrentTaskName, repeatCount, first)
			}
			if usage == nil || usage.Sent[""] != sent || task.Stopping() {
				return nil, errUnsafeRetry
			}
			// 原截止点用于安排末拍。发送前核对同一笔记录和末拍的新框，
			// 不能再要求当前时间早于已经等满的截止点。
			if !resumeUntil.IsZero() && !usage.matchesWindow(source, resumeUntil, samples.started) {
				return nil, errUnsafeRetry
			}
			if !usage.reserve(ctx, "", repeatCount) {
				return nil, errUnsafeRetry
			}
		}
		// 锚点跨进程读写也会耗时，发送前复查，已记录的次数不回滚。
		if task.Stopping() || (!first && !samples.fresh(window)) {
			return nil, errUnsafeRetry
		}
		samples.reset()
		sent++
		blockedUntil = time.Time{}
		resumeUntil = time.Time{}
		detail, err := runInput(ctx, box, actionNode)
		until = time.Now().Add(window)
		return detail, err
	}
	saveWindow := func() bool {
		if policy.After == nil || source.Exact == "" || sent >= repeatCount || reached || samples.changed || !time.Now().Before(until) {
			return true
		}
		u := policy.usage(ctx, arg.CurrentTaskName, repeatCount, false)
		if u == nil || u.Sent[""] != sent {
			return false
		}
		u.Pending = &pendingRetry{Source: source, Until: until.UnixNano()}
		if !blockedUntil.IsZero() {
			u.Pending.BlockedUntil = blockedUntil.UnixNano()
		}
		return u.save(ctx)
	}
	if sent > 0 {
		state := resumeObservation(resumeUntil, window, task.Stopping, observe, func() bool { return samples.fresh(window) })
		if state != unsatisfied {
			// 恢复中已经到页或见过变值，旧窗口不再允许再次补发。
			if reached || samples.changed {
				u := policy.usage(ctx, arg.CurrentTaskName, repeatCount, false)
				if u == nil || u.Sent[""] != sent {
					return false
				}
				if !u.closeWindow(ctx) {
					return false
				}
			}
			return state == satisfied && !task.Stopping() && saveWindow()
		}
	}
	// 只提前普通导航的首击观察，恢复和补点沿用原节奏。截止时间不变。
	firstPoll := pollIntervalMs * time.Millisecond
	if fastFirstPoll && untilFound && risk == recogtarget.RiskNormal && actionNode["type"] == "Click" && sent == 0 {
		firstPoll = 200 * time.Millisecond
	}
	if !repeat(component, repeatCount-sent, window, firstPoll, task.Stopping, act, observe) {
		return false
	}
	return !task.Stopping() && saveWindow()
}

var errUnsafeRetry = errors.New("没有可确认的补点目标")

type observation uint8

const (
	unknown observation = iota
	unsatisfied
	satisfied
	interrupted
	aborted
)

func checkTargets(nodes []string, untilFound bool, recognize func(string) (*maa.RecognitionDetail, error)) observation {
	// 等任一目标出现时，只有同帧所有目标都明确未命中，才有补点依据。
	result := unsatisfied
	for _, node := range nodes {
		detail, err := recognize(node)
		if err != nil || detail == nil {
			result = unknown
			continue
		}
		if detail.Hit == untilFound {
			return satisfied
		}
	}
	return result
}

func repeat(component string, count int, window, firstPoll time.Duration, stopping func() bool,
	act func() (*maa.ActionDetail, error), observe func() observation,
) bool {
	for i := 0; i < min(count, defaultRepeatCount); i++ {
		if stopping() {
			return false
		}
		// 控制器报告失败时页面也可能已切换，仍需用新帧确认，不能立即重发。
		if detail, err := act(); err == errUnsafeRetry {
			log.Warn().Str("component", component).Int("attempt", i+1).Msg("补点目标不明或任务停止，取消输入")
			return false
		} else if err != nil || detail == nil || !detail.Success {
			log.Warn().Err(err).Str("component", component).Int("attempt", i+1).Msg("inner action failed")
		}
		delay := pollIntervalMs * time.Millisecond
		if i == 0 {
			delay = firstPoll
		}
		switch observeWindow(time.Now().Add(window), window, delay, unknown, stopping, observe) {
		case satisfied:
			return true
		case unknown:
			log.Warn().Str("component", component).Int("attempt", i+1).Msg("insufficient consecutive observations")
			return false
		}
	}
	return false
}

// observeWindow 在截止点重新取末帧。常规窗口从首次轮询开始，
// 父级重入可带入刚复核的结果，但两条路径均只允许提前结束等待，不提前补点。
func observeWindow(deadline time.Time, window, delay time.Duration, last observation, stopping func() bool, observe func() observation) observation {
	for !stopping() {
		if last == aborted {
			return unknown
		}
		if last == interrupted {
			// 遮挡只打断连续观察，已发次数和目标身份仍属于原操作。
			deadline = time.Now().Add(window)
		}
		if remaining := time.Until(deadline); remaining > 0 {
			time.Sleep(min(delay, remaining))
			delay = pollIntervalMs * time.Millisecond
		}
		if stopping() {
			return unknown
		}
		// 识别耗时可能跨过截止时间。截止前拍到的画面不能替代窗口末帧。
		final := !time.Now().Before(deadline)
		previous := last
		last = observe()
		if last == interrupted || last == aborted {
			continue
		}
		if last == satisfied {
			if stopping() {
				return unknown
			}
			return satisfied
		}
		if final {
			if previous == unsatisfied && last == unsatisfied {
				return unsatisfied
			}
			return unknown
		}
	}
	return unknown
}
