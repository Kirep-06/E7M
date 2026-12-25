package repeataction

import (
	"encoding/json"
	"time"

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
	// Action is a built-in action type (e.g. "Click"). Mutually exclusive
	// with CustomAction; exactly one of them must be provided.
	Action string `json:"action"`
	// CustomAction repeats a registered custom action (e.g. "AutoAltClickAction").
	CustomAction string `json:"custom_action,omitempty"`
	// CustomActionParam is forwarded to the custom action as-is.
	CustomActionParam json.RawMessage `json:"custom_action_param,omitempty"`
	WaitNodes         []string        `json:"wait_nodes"`
	RepeatCount       int             `json:"repeat_count,omitempty"`
	IntervalMs        int64           `json:"interval_ms,omitempty"`
}

type repeatUntilNotFoundParam struct {
	Action            string          `json:"action"`
	CustomAction      string          `json:"custom_action,omitempty"`
	CustomActionParam json.RawMessage `json:"custom_action_param,omitempty"`
	WaitNode          string          `json:"wait_node"`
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
	return runRepeatUntil(ctx, arg, "RepeatUntilFoundAction", actionNode, p.WaitNodes, p.RepeatCount, p.IntervalMs, true)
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
	return runRepeatUntil(ctx, arg, "RepeatUntilNotFoundAction", actionNode, waitNodes, p.RepeatCount, p.IntervalMs, false)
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

func runRepeatUntil(
	ctx *maa.Context,
	arg *maa.CustomActionArg,
	component string,
	actionNode map[string]any,
	waitNodes []string,
	repeatCount int,
	intervalMs int64,
	untilFound bool,
) bool {
	if len(waitNodes) == 0 || intervalMs < 0 {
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

	if ctx == nil {
		return false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return false
	}
	ctrl := task.GetController()
	if ctrl == nil {
		return false
	}
	act := func() (*maa.ActionDetail, error) {
		return ctx.RunAction(innerActionEntry, arg.Box, "", map[string]any{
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
	observe := func() observation {
		job, err := ctrl.PostScreencap()
		if err != nil || job == nil || !job.Wait().Success() || task.Stopping() {
			// 截图失败时控制器可能仍保留上次的缓存。
			return unknown
		}
		img, err := ctrl.CacheImage()
		if err != nil || img == nil || img.Bounds().Empty() {
			return unknown
		}
		return checkTargets(waitNodes, untilFound, func(node string) (*maa.RecognitionDetail, error) {
			return ctx.RunRecognition(node, img)
		})
	}
	return repeat(component, repeatCount, time.Duration(intervalMs)*time.Millisecond, task.Stopping, act, observe)
}

type observation uint8

const (
	unknown observation = iota
	unsatisfied
	satisfied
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

func repeat(component string, count int, window time.Duration, stopping func() bool,
	act func() (*maa.ActionDetail, error), observe func() observation,
) bool {
	for i := 0; i < count; i++ {
		if stopping() {
			return false
		}
		// 控制器报告失败时页面也可能已切换，仍需用新帧确认，不能立即重发。
		if detail, err := act(); err != nil || detail == nil || !detail.Success {
			log.Warn().Err(err).Str("component", component).Int("attempt", i+1).Msg("inner action failed")
		}
		last := unknown
		deadline := time.Now().Add(window)
		for {
			if stopping() {
				return false
			}

			remaining := time.Until(deadline)
			if remaining <= 0 {
				break
			}

			// 保持原有轮询节奏，窗口末尾也检查一次。
			time.Sleep(min(pollIntervalMs*time.Millisecond, remaining))

			if stopping() {
				return false
			}

			last = observe()
			if last == satisfied {
				return !stopping()
			}
		}
		// 早先的有效帧不能授权在失去画面后再次点击原框。
		if last != unsatisfied {
			log.Warn().Str("component", component).Int("attempt", i+1).Msg("last observation in retry window unreliable")
			return false
		}
	}
	return false
}
