package repeataction

import (
	"encoding/json"
	"strings"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// input_after 只列能证明已到达下一阶段的识别（例如已进目标页），不能是
// Gone、任意父节点或仅表示已发出动作的节点。空数组表示本任务内不重置。
type inputPolicy struct {
	After  []string `json:"input_after"`
	Resume string   `json:"input_resume,omitempty"`
	Peer   string   `json:"input_peer,omitempty"`
}

type inputUsage struct {
	key         string
	Pending     *pendingRetry `json:"Pending,omitempty"`
	ResumeHits  uint64        `json:"ResumeHits,omitempty"`
	Progress    []uint64
	Sent        map[string]int
	NoticeUntil map[string]int64 `json:"NoticeUntil,omitempty"`
}

type inputContext interface {
	GetHitCount(string) (uint64, error)
	GetAnchor(string) (string, error)
	SetAnchor(string, string) error
}

// 子任务的 pipeline override 是副本，锚点与命中数才由整个根任务共享。
// 当前节点在执行动作前已经记了一次命中。只有它和别名首次合计命中一次时
// 才能初始化，之后读写失败、倒退或记录损坏均不得恢复额度。
func (p inputPolicy) usage(ctx inputContext, name string, limit int, first bool) *inputUsage {
	if p.After == nil || name == "" || limit < 1 || limit > defaultRepeatCount {
		return nil
	}
	count, err := ctx.GetHitCount(name)
	if err != nil || count == 0 {
		return nil
	}
	if p.Peer != "" {
		hits, err := ctx.GetHitCount(p.Peer)
		if err != nil || p.Peer == name {
			return nil
		}
		count += hits
		name = min(name, p.Peer)
	}
	key := "__E7MInput_" + name
	var u inputUsage
	raw, err := ctx.GetAnchor(key)
	if err != nil {
		if !first || count != 1 {
			return nil
		}
		u.Progress = make([]uint64, len(p.After))
		u.Sent = make(map[string]int)
	} else if json.Unmarshal([]byte(raw), &u) != nil || len(u.Progress) != len(p.After) || len(u.Sent) == 0 {
		return nil
	}
	for _, n := range u.Sent {
		if n < 1 || n > limit {
			return nil
		}
	}
	for i, node := range p.After {
		hits, err := ctx.GetHitCount(node)
		if err != nil || node == "" || hits < u.Progress[i] {
			return nil
		}
		if hits > u.Progress[i] {
			clear(u.Sent)
			u.Pending = nil
			u.Progress[i] = hits
		}
	}
	u.key = key
	return &u
}

func (p inputPolicy) reserve(ctx inputContext, name, identity string, limit int, first bool) bool {
	u := p.usage(ctx, name, limit, first)
	return u != nil && u.reserve(ctx, identity, limit)
}

func (u *inputUsage) reserve(ctx inputContext, identity string, limit int) bool {
	// 无法区分箭头所在页面时仅允许首次退出，不因失认或恢复识别另起一次。
	if len(u.Sent) > 0 && (identity == unknownPage || u.Sent[unknownPage] != 0) {
		return false
	}
	if u.Sent[identity] >= limit {
		return false
	}
	u.Sent[identity]++
	u.Pending = nil
	return u.save(ctx)
}

func (u *inputUsage) save(ctx inputContext) bool {
	key := u.key
	data, err := json.Marshal(u)
	if err != nil || ctx.SetAnchor(key, string(data)) != nil {
		return false
	}
	got, err := ctx.GetAnchor(key)
	return err == nil && got == string(data)
}

const unknownPage = "__ScenePrivateUnknownExitPage"

// SceneInput 保留原单击和父级回跳。仅返回箭头、Esc 和可辨认的开放通知
// 允许父级复核后重试，其余原先单击后等 Gone 的动作仍只发一次。
type SceneInput struct{}

func (*SceneInput) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	var p struct {
		inputPolicy
		Mode string `json:"mode"`
	}
	if ctx == nil || arg == nil || json.Unmarshal([]byte(arg.CustomActionParam), &p) != nil {
		return false
	}
	task := ctx.GetTasker()
	d, err := recogtarget.Unwrap(ctx, arg.RecognitionDetail)
	if err != nil || task == nil || task.Stopping() || d == nil || !d.Hit || d.Name != arg.CurrentTaskName {
		return false
	}
	box := arg.Box
	if !sceneTarget(d.Name, d.Box, box) {
		return false
	}
	identity, limit := "", 1
	action := "Click"
	params := map[string]any{}
	switch p.Mode {
	case "back", "escape":
		// 两端都在外层先检查本轮，内层仍是原始页面与箭头判据。
		source := child(d, "__ScenePrivateAnyExitSource")
		if source == nil || source.Box != d.Box {
			return false
		}
		page := child(source, "__ScenePrivateExitPage")
		if page == nil || len(page.CombinedResult) == 0 {
			return false
		}
		// v4.1.0 的 CombinedResult 不填子项 Hit。Or 按序返回直到命中的末项，
		// 前面的未命中分支也在列表中，不能拿第一项作当前页面。
		selected := page.CombinedResult[len(page.CombinedResult)-1]
		if selected == nil || selected.Name == "" || selected.Box != page.Box || (selected.Name != unknownPage && (selected.Box[2] <= 0 || selected.Box[3] <= 0)) {
			return false
		}
		identity, limit = selected.Name, defaultRepeatCount
		if p.Mode == "escape" {
			action = "ClickKey"
			params["key"] = 27
		}
	case "notice":
		if d.Results == nil || d.Results.Best == nil || d.Box != arg.Box {
			return false
		}
		result, ok := d.Results.Best.AsCustom()
		if !ok || result == nil || result.Box != arg.Box || result.Detail == "" {
			return false
		}
		identity, limit = result.Detail, defaultRepeatCount
	case "center":
		params["target_method"] = "Center"
	case "click":
	default:
		return false
	}
	var deadline time.Time
	if d.Name == "__ScenePrivateRetry" || d.Name == "__ScenePrivateDisconnectClose" {
		node, err := ctx.GetNode(d.Name)
		if err != nil || node == nil {
			return false
		}
		if raw, ok := node.Attach["startup_deadline_ms"]; ok {
			ms, valid := raw.(float64)
			if !valid {
				return false
			}
			deadline = time.UnixMilli(int64(ms))
		}
	}
	u := p.usage(ctx, d.Name, limit, true)
	if !deadline.IsZero() && !time.Now().Before(deadline) {
		return false
	}
	if u == nil || !u.reserve(ctx, identity, limit) || task.Stopping() {
		log.Warn().Str("node", d.Name).Msg("同一操作已达上限或无法确认剩余次数")
		return false
	}
	if !deadline.IsZero() && !time.Now().Before(deadline) {
		return false
	}
	result, err := runInput(ctx, box, map[string]any{"type": action, "param": params})
	if err != nil || result == nil || !result.Success || task.Stopping() {
		return false
	}
	if p.Mode == "notice" {
		if u.NoticeUntil == nil {
			u.NoticeUntil = make(map[string]int64)
		}
		u.NoticeUntil[identity] = time.Now().UnixMilli() + defaultIntervalMs
		return u.save(ctx)
	}
	return true
}

// 唯一固定落点沿用账号升级的原坐标，须位于本次识别的底部箭头内。
func sceneTarget(name string, detected, target maa.Rect) bool {
	if name != "SceneCloseAccountRankUp" {
		return detected == target
	}
	return target == (maa.Rect{637, 692, 1, 1}) && detected[0] <= target[0] && target[0]-detected[0] < detected[2] &&
		detected[1] <= target[1] && target[1]-detected[1] < detected[3]
}

func noticeID(d *maa.RecognitionDetail) string {
	general := d.Name == "__ScenePrivateGeneralNotice"
	title := child(d, "InFeatureUnlockNotice")
	if general {
		title = child(d, "__ScenePrivateNoticeText")
	}
	if title == nil || title.Results == nil || len(title.Results.Filtered) != 1 || title.Results.Best == nil {
		return ""
	}
	ocr, ok := title.Results.Best.AsOCR()
	if !ok || ocr == nil {
		return ""
	}
	text := strings.TrimRight(strings.Join(strings.Fields(ocr.Text), ""), "。.")
	if general && text != "" {
		return strings.TrimSuffix(text, "现已开放")
	}
	id, ok := strings.CutSuffix(text, "现已开放")
	if !ok {
		return ""
	}
	return id
}

func child(d *maa.RecognitionDetail, name string) *maa.RecognitionDetail {
	for _, c := range d.CombinedResult {
		if c != nil && c.Name == name {
			return c
		}
	}
	return nil
}
