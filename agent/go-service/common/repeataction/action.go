package repeataction

import (
	"encoding/json"
	"errors"
	"slices"
	"strings"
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
	return runRepeatUntil(ctx, arg, "RepeatUntilFoundAction", actionNode, p.WaitNodes, p.repeatParams, true, p.FastFirstPoll)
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
	return runRepeatUntil(ctx, arg, "RepeatUntilNotFoundAction", actionNode, waitNodes, p.repeatParams, false, true)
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

func runRepeatUntil(
	ctx *maa.Context,
	arg *maa.CustomActionArg,
	component string,
	actionNode map[string]any,
	waitNodes []string,
	p repeatParams,
	untilFound, fastFirstPoll bool,
) bool {
	retryNode, risk, policy := p.RetryNode, repeatRisk(p.PositionRisk), p.inputPolicy
	intervalMs := p.IntervalMs
	if p.TotalMs < 0 || p.TotalMs > int64((1<<63-1)/time.Millisecond) || intervalMs > int64((1<<63-1)/time.Millisecond) || len(waitNodes) == 0 || intervalMs < 0 || risk == 0 {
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

	if value, fixed := p.ActionParam["target"]; fixed {
		raw, err := json.Marshal(value)
		if err != nil {
			return false
		}
		switch arg.CurrentTaskName {
		case "EpisodeDismissGold", "EpisodeDismissVictory":
			if string(raw) != "[640,446]" {
				return false
			}
		case "EpisodeVideoHold":
			if string(raw) != "[640,360]" {
				return false
			}
		case "__ForgeLoss":
			if string(raw) != "[570,504,22,22]" {
				return false
			}
		default:
			return false
		}
	}
	if ctx == nil {
		return false
	}
	if arg.CurrentTaskName == "OpenGamePatchDownload" {
		ctx = startupContext(ctx)
		if ctx == nil {
			return false
		}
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
	if err != nil || firstDetail == nil || firstDetail.Name != arg.CurrentTaskName || firstDetail.Box != arg.Box {
		return false
	}
	var signIn struct{ Body pageBody }
	peer, err := signInPeer(ctx, arg.CurrentTaskName)
	if err != nil {
		return false
	}
	if peer != "" {
		policy.Peer = peer
		if arg.RecognitionDetail.Results == nil || arg.RecognitionDetail.Results.Best == nil {
			return false
		}
		v, ok := arg.RecognitionDetail.Results.Best.AsCustom()
		if !ok || v == nil || json.Unmarshal([]byte(v.Detail), &signIn) != nil || !signIn.Body.stable(signIn.Body) {
			return false
		}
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
	// 动作类型不决定额度，必须由业务提供只读复核来源。
	repeatCount := attemptLimit(retryNode, p.RepeatCount)
	identity := ""
	if policy.Identity {
		identity = inputIdentity(firstDetail)
		if identity == "" || policy.After == nil {
			return false
		}
	}
	var deadline time.Time
	if p.TotalMs > 0 {
		deadline = time.Now().Add(time.Duration(p.TotalMs) * time.Millisecond)
	}
	networkControl := arg.CurrentTaskName == networkRetry || arg.CurrentTaskName == networkClose
	if networkControl {
		node, err := ctx.GetNode(arg.CurrentTaskName)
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
	// 网络恢复后允许用新帧核实原结果。业务期限仍约束每一次实际输入。
	recheckNetwork := false
	inputExpired := func() bool { return !deadline.IsZero() && !time.Now().Before(deadline) }
	stopping := func() bool { return task.Stopping() || (!recheckNetwork && inputExpired()) }
	window := time.Duration(intervalMs) * time.Millisecond
	samples := retrySamples{risk: risk}
	sent := 0
	var resumeUntil, until, blockedUntil time.Time
	var source retryIdentity
	if repeatCount > 1 && (policy.After != nil || retryNode == arg.CurrentTaskName) {
		source = retrySource(arg.RecognitionDetail, retryNode, matchedText)
	}
	var initial *inputUsage
	if policy.After != nil {
		usage := policy.usage(ctx, arg.CurrentTaskName, repeatCount, true)
		if peer != "" {
			identity = usage.signInIdentity(signIn.Body)
			if identity == "" {
				return false
			}
		}
		if usage != nil && !usage.resumeControl(ctx, arg.CurrentTaskName, identity, source, window, repeatCount, networkControl) {
			return false
		}
		if usage == nil || usage.Sent[identity] >= repeatCount || !policy.observeReentry(ctx, usage, identity, source, window) {
			return false
		}
		if !networkControl && usage.Deadlines[identity] != 0 {
			deadline = time.Unix(0, usage.Deadlines[identity])
		} else if !networkControl && !deadline.IsZero() {
			if usage.Deadlines == nil {
				usage.Deadlines = map[string]int64{}
			}
			usage.Deadlines[identity] = deadline.UnixNano()
			// 重寻关后已有预留，后续补发会再次从根任务读取这笔记录。
			if usage.Sent[identity] > 0 && !usage.save(ctx) {
				return false
			}
		}
		initial = usage
		sent = usage.Sent[identity]
		if sent > 0 {
			resumeUntil, samples.changed = usage.resume(source, window)
			if usage.Pending == nil || usage.Pending.Identity != identity || resumeUntil.IsZero() {
				return false
			}
			if usage.Pending.BlockedUntil != 0 {
				blockedUntil = time.Unix(0, usage.Pending.BlockedUntil)
			}
		}
	}
	reached, networkCleared := false, false
	// 网络控件自身不得递归进入网络等待。竞技场断线交原业务分流。
	interruptNode := ""
	switch {
	case strings.HasPrefix(arg.CurrentTaskName, "__Arena"):
		interruptNode = "__ArenaInterrupted"
	case strings.HasPrefix(arg.CurrentTaskName, "__WorldBoss"):
		interruptNode = "__WorldBossInterrupted"
	}
	recoverable := !networkControl && !slices.Contains(waitNodes, "InArenaDisconnected") && (!untilFound || slices.Contains(waitNodes, "__ScenePrivateNetworkVisible") || slices.Contains(waitNodes, "InNetworkDiamond") && slices.Contains(waitNodes, "InNetworkPrompt"))
	blocked, pendingUnknown, networkObserved := false, false, false
	observe := func() observation {
		f := retryFrame{started: time.Now(), source: retryNode}
		img := recogtarget.FreshImage(task)
		if img == nil || img.Bounds().Empty() || stopping() {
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
		state := unknown
		// 恢复复拍先排除网络，避免前景下透出的业务目标先命中，漏掉新一轮重试。
		checkAfterOverlay := recoverable && (!untilFound || networkObserved)
		if checkAfterOverlay {
			if !untilFound && interruptNode != "" {
				d, err := ctx.RunRecognition(interruptNode, img)
				if err != nil || d == nil {
					samples.reset()
					return unknown
				}
				if d.Hit {
					return satisfied
				}
			}
			d, err := ctx.RunRecognition(networkVisible, img)
			if err != nil || d == nil || d.Name != networkVisible {
				samples.reset()
				return unknown
			}
			network = d.Hit
		} else {
			state = checkTargets(waitNodes, untilFound, f.lookup)
		}
		if networkControl {
			// 普通和版本提示可直接切换。原控件已离开，先交回父级重新核实新控件。
			if state == unsatisfied && arg.CurrentTaskName == networkRetry && !sameBranch(firstDetail, f.detail) {
				return satisfied
			}
			if state == satisfied {
				clear, err := ctx.RunRecognition(networkRecoveredSource, img)
				if err != nil || clear == nil || clear.Name != networkRecoveredSource || stopping() {
					return aborted
				}
				if clear.Hit {
					if !clearNetworkInputs(ctx) {
						return aborted
					}
					networkCleared = true
				}
			}
		}
		if recoverable && (network || state != satisfied || blocked) {
			if network {
				samples.reset()
				pendingUnknown = false
				var stageDeadline time.Time
				if arg.CurrentTaskName == "OpenGamePatchDownload" {
					stageDeadline = deadline
				}
				result := waitNetwork(ctx, task, arg.CurrentTaskName, waitNodes, stageDeadline)
				if result == interrupted {
					// 仅暂停黑屏计时，保留已用时长和业务输入截止。
					if !blockedUntil.IsZero() {
						blockedUntil = blockedUntil.Add(time.Since(f.started))
					}
					blocked, recheckNetwork, networkObserved = true, true, true
				}
				return result
			}
			if blocked && !recheckNetwork && !blockedUntil.IsZero() && !time.Now().Before(blockedUntil) {
				return aborted
			}
			d, err := ctx.RunRecognition(blackScreen, img)
			if err == nil && d != nil && d.Name == blackScreen && d.Hit {
				pendingUnknown = false
			}
			if err != nil || d == nil || d.Name != blackScreen || stopping() {
				samples.reset()
				if blocked && !recheckNetwork && !blockedUntil.IsZero() {
					return interrupted
				}
				return unknown
			}
			if d.Hit {
				recheckNetwork = false
				samples.reset()
				if blockedUntil.IsZero() {
					blockedUntil = f.started.Add(20 * time.Second)
					if !deadline.IsZero() && deadline.Before(blockedUntil) {
						blockedUntil = deadline
					}
				}
				blocked = true
				if !time.Now().Before(blockedUntil) {
					return aborted
				}
				return interrupted
			}
			if networkObserved {
				// 同帧已依次排除网络与黑屏，与 networkRecoveredSource 条件一致。
				if !clearNetworkInputs(ctx) {
					return aborted
				}
				networkObserved = false
			}
			if checkAfterOverlay {
				state = checkTargets(waitNodes, untilFound, f.lookup)
				// 截图或识别跨过输入截止时仍保留上一张有效帧的转场判断。
				if state != unknown {
					pendingUnknown = false
				}
				if state == unsatisfied && retryNode == "__ExplorePending" && !f.readEvidence() {
					recheckNetwork = false
					samples.reset()
					// 业务暂失认不等于原目标消失。只在原时限内重建连续观察。
					if deadline.IsZero() {
						return unknown
					}
					pendingUnknown = !blocked
					return interrupted
				}
			}
			if blocked {
				// 从第一张无遮挡画面重新计时，父级回跳也使用这次观察的期限。
				blocked = false
				until = time.Now().Add(window)
				if state != satisfied {
					recheckNetwork = false
					return interrupted
				}
			}
		}
		if state == unsatisfied && peer != "" {
			// 下一页也有确认按钮。结束旧动作，交回登录观察重新复核，不能当作补点。
			body := sampleBody(img)
			if signIn.Body.changed(body) {
				return satisfied
			}
			if !signIn.Body.stable(body) {
				samples.reset()
				return unknown
			}
		}
		if state != unsatisfied || sent >= repeatCount || stopping() {
			samples.reset()
			return state
		}
		if samples.changed {
			return unknown
		}
		_, ok := f.target(arg)
		if !ok || time.Since(f.started) >= window || stopping() {
			// 失帧和位移可以重新观察。有效变值后即使恢复原读数，也只核原回执。
			var current retryIdentity
			if !ok && source.Path != "" && f.detail != nil && inside(f.detail.Box, f.bounds) {
				current = retrySource(f.detail, retryNode, matchedText)
			}
			samples.reject(source, current)
			return unknown
		}
		if policy.Identity && inputIdentity(f.detail) != identity {
			samples.reset()
			return aborted
		}
		if !samples.record(&f) {
			return unknown
		}
		return unsatisfied
	}
	act := func() (*maa.ActionDetail, error) {
		first := sent == 0
		box := arg.Box
		currentAction := actionNode
		id, sourceNode := firstDetail.ID, arg.CurrentTaskName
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
			id, sourceNode = samples.last.ID, retryNode
		}
		if actionNode["type"] == "Custom" {
			var ok bool
			currentAction, ok = innerAction(ctx, arg, actionNode, sourceNode, id)
			if !ok {
				return nil, errUnsafeRetry
			}
		}
		box, valid := inputBox(arg.CurrentTaskName, box)
		if !valid {
			return nil, errUnsafeRetry
		}
		if task.Stopping() || inputExpired() {
			return nil, errUnsafeRetry
		}
		if policy.After != nil {
			usage := initial
			if !first || usage == nil {
				usage = policy.usage(ctx, arg.CurrentTaskName, repeatCount, first)
			}
			if usage == nil || usage.Sent[identity] != sent || stopping() {
				return nil, errUnsafeRetry
			}
			// 原截止点用于安排末拍。发送前核对同一笔记录和末拍的新框，
			// 不能再要求当前时间早于已经等满的截止点。
			if !resumeUntil.IsZero() && !usage.matchesWindow(source, resumeUntil, samples.started) {
				return nil, errUnsafeRetry
			}
			if !usage.reserve(ctx, identity, repeatCount) {
				return nil, errUnsafeRetry
			}
		}
		// 锚点跨进程读写也会耗时，发送前复查，已记录的次数不回滚。
		if task.Stopping() || inputExpired() || (!first && !samples.fresh(window)) {
			return nil, errUnsafeRetry
		}
		samples.reset()
		sent++
		blockedUntil = time.Time{}
		resumeUntil = time.Time{}
		detail, err := runInput(ctx, box, currentAction)
		if currentAction["type"] == "Custom" && err == nil && detail != nil && !detail.Success {
			return nil, errUnsafeRetry
		}
		until = time.Now().Add(window)
		return detail, err
	}
	saveWindow := func() bool {
		if networkCleared || policy.After == nil || source.Exact == "" || sent >= repeatCount || reached || samples.changed {
			return true
		}
		u := policy.usage(ctx, arg.CurrentTaskName, repeatCount, false)
		if u == nil || u.Sent[identity] != sent {
			return false
		}
		return u.rememberWindow(ctx, identity, source, until, blockedUntil, networkControl)
	}
	finish := func() bool {
		if task.Stopping() {
			return false
		}
		if retryNode == "__ExplorePending" && p.TotalMs > 0 {
			remaining := exploreRemaining(arg.CurrentTaskName, deadline, p.TotalMs, pendingUnknown)
			if remaining <= 0 && recheckNetwork && !pendingUnknown {
				// 网络恢复时原操作已结束，原后继按新画面分流，不再开放这笔输入。
				return true
			}
			return remaining > 0 && (pendingUnknown || saveWindow()) &&
				ctx.OverridePipeline(map[string]any{arg.CurrentTaskName: map[string]any{"timeout": remaining}}) == nil
		}
		if recheckNetwork && inputExpired() && arg.CurrentTaskName != "OpenGamePatchDownload" {
			return true
		}
		if stopping() || !saveWindow() {
			return false
		}
		if p.TotalMs == 0 {
			return true
		}
		remaining := time.Until(deadline).Milliseconds()
		if remaining <= 0 {
			return false
		}
		switch arg.CurrentTaskName {
		case "OpenGamePatchDownload":
			return ctx.SetAnchor("__E7MPatchDeadline", deadline.Format(time.RFC3339Nano)) == nil
		case "__SecretShopOpenRefresh", "__SecretShopBookBuy", "__SecretShopMedalBuy", "__SecretShopPointsBuy":
			return ctx.OverridePipeline(map[string]any{arg.CurrentTaskName: map[string]any{"timeout": remaining}}) == nil
		}
		return true
	}
	if sent > 0 {
		state := resumeObservation(resumeUntil, window, stopping, observe, func() bool { return samples.fresh(window) })
		if state != unsatisfied {
			// 恢复中已经到页或见过变值，旧窗口不再允许再次补发。
			if reached || samples.changed {
				u := policy.usage(ctx, arg.CurrentTaskName, repeatCount, false)
				if u == nil || u.Sent[identity] != sent {
					return false
				}
				if !u.closeWindow(ctx) {
					return false
				}
			}
			return (state == satisfied || pendingUnknown) && finish()
		}
	}
	// 只提前首击后的观察。网络处理、重入和补点沿用原节奏。
	firstPoll := firstPollDelay(risk, fastFirstPoll && !networkControl && sent == 0 && actionNode["type"] == "Click")
	if !repeat(component, repeatCount-sent, window, firstPoll, stopping, act, observe) {
		if pendingUnknown {
			return finish()
		}
		// 次元原末次提交仍需等到该笔业务截止，只核后继，不再授权输入。
		switch arg.CurrentTaskName {
		case "__ExploreBuy", "__ExploreCancelPurchase", "__ExploreSupplyLoot", "__ExploreCloseLoot":
			if sent == repeatCount && !deadline.IsZero() && !stopping() {
				return observeWindow(deadline, window, pollIntervalMs*time.Millisecond, unknown, stopping, observe) == satisfied && finish()
			}
		}
		return false
	}
	return finish()
}

// 仅战斗转场在输入到期且仍暂失认时交回原后继。后继总时限从首次操作起算。
func exploreRemaining(name string, deadline time.Time, totalMs int64, pendingUnknown bool) int64 {
	left := time.Until(deadline)
	if pendingUnknown && left > 0 {
		return 0
	}
	switch name {
	case "__ExploreBeginBattle", "__ExploreAuto", "__ExploreSkipStory", "__ExploreConfirmStory":
		return (left + time.Duration(90000-totalMs)*time.Millisecond).Milliseconds()
	case "__ExploreCloseLoot":
		if left > 0 {
			return left.Milliseconds() + 92000 - totalMs
		}
	}
	return max(0, left.Milliseconds())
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

func firstPollDelay(risk recogtarget.Risk, firstClick bool) time.Duration {
	if firstClick {
		switch risk {
		case recogtarget.RiskNormal, recogtarget.RiskSelection:
			return 200 * time.Millisecond
		case recogtarget.RiskIrreversible:
			return 250 * time.Millisecond
		}
	}
	return pollIntervalMs * time.Millisecond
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
