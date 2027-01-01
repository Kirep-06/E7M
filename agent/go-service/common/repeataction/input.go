package repeataction

import (
	"encoding/json"
	"strings"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// input_after 只列能证明已到达下一阶段的识别（例如已进目标页），不能是
// Gone、任意父节点或仅表示已发出动作的节点。空数组不随业务节点重置。
type inputPolicy struct {
	Identity bool     `json:"input_identity,omitempty"`
	After    []string `json:"input_after"`
	Resume   string   `json:"input_resume,omitempty"`
	Peer     string   `json:"input_peer,omitempty"`
}

type inputUsage struct {
	key           string
	AwaitingFirst bool             `json:"AwaitingFirst,omitempty"`
	Deadlines     map[string]int64 `json:"Deadlines,omitempty"`
	Body          pageBody         `json:"Body,omitempty"`
	SignIns       []signInPage     `json:"SignIns,omitempty"`
	Layer         string           `json:"Layer,omitempty"`
	Pending       *pendingRetry    `json:"Pending,omitempty"`
	LoginEpoch    uint64           `json:"LoginEpoch,omitempty"`
	ResumeHits    uint64           `json:"ResumeHits,omitempty"`
	Progress      []uint64
	Sent          map[string]int
	NoticeUntil   map[string]int64 `json:"NoticeUntil,omitempty"`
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
	if p.After == nil || name == "" || limit < 1 || limit > inputLimit(name) {
		return nil
	}
	count, err := ctx.GetHitCount(name)
	if err != nil || count == 0 {
		return nil
	}
	// 同一目标的正常选路和重登选路共用输入记录。
	if name == "__ExploreMap" || name == "__ExploreResumeMap" {
		alias := "__ExploreResumeMap"
		if name == alias {
			alias = "__ExploreMap"
		}
		hits, err := ctx.GetHitCount(alias)
		if err != nil {
			return nil
		}
		count += hits
		name = "__ExploreMap"
	}
	if name == anyExit || exitLayer(name) != "" {
		for _, alias := range []string{anyExit, "__ScenePrivateForestExit", "__ScenePrivateMailboxExit", "__ScenePrivateArenaReturnToList"} {
			if alias == name {
				continue
			}
			hits, err := ctx.GetHitCount(alias)
			if err != nil {
				return nil
			}
			count += hits
		}
		name = anyExit
		p.After = []string{"__ScenePrivateAnyEnterHomeSuccess", "__ScenePrivateSanctuaryReached", "__ScenePrivateArenaListReached"}
	}
	if p.Peer != "" {
		hits, err := ctx.GetHitCount(p.Peer)
		if err != nil || p.Peer == name {
			return nil
		}
		count += hits
		name = min(name, p.Peer)
	}
	return p.readUsage(ctx, name, limit, first, count)
}

// VideoHoldAvailable 在识别阶段只读核对同一阶段的实际发送次数，不占用输入额度。
func VideoHoldAvailable(ctx *maa.Context) bool {
	if ctx == nil {
		return false
	}
	return videoHoldAvailable(ctx)
}

func videoHoldAvailable(ctx inputContext) bool {
	const name = "EpisodeVideoHold"
	p := inputPolicy{After: []string{"EpisodeAdvanced", "EpisodeVictoryConfirmed", "__EpisodeCombatReturn"}}
	hits, err := ctx.GetHitCount(name)
	if err != nil {
		return false
	}
	u := p.readUsage(ctx, name, defaultRepeatCount, hits == 0, hits+1)
	return u != nil && u.Sent[""] < defaultRepeatCount
}

func verifyBeforeInput(name string) bool {
	return name == "__SummonScroll" || name == "__ArenaPromotionConfirm" || name == "__ArenaPromotionReward"
}

func (p inputPolicy) readUsage(ctx inputContext, name string, limit int, first bool, count uint64) *inputUsage {
	key := "__E7MInput_" + name
	var u inputUsage
	raw, err := ctx.GetAnchor(key)
	recovered := err == nil && raw == networkReset && (name == networkRetry || name == networkClose)
	if err != nil || recovered {
		if !first || (!recovered && count != 1) {
			return nil
		}
		u.Progress = make([]uint64, len(p.After))
		u.Sent = make(map[string]int)
	} else if json.Unmarshal([]byte(raw), &u) != nil || len(u.Progress) != len(p.After) || u.Sent == nil {
		return nil
	} else if u.AwaitingFirst {
		// 晋升与召唤侧栏回跳使用父节点的等待窗口，没有独立的操作截止时间。
		validWindow := len(u.Deadlines) == 1 && u.Deadlines[""] > 0
		if verifyBeforeInput(name) {
			validWindow = len(u.Deadlines) == 0
		}
		if p.Identity || len(u.Sent) != 0 || !validWindow {
			return nil
		}
	} else if len(u.Sent) == 0 {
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
			u.AwaitingFirst = false
			u.Deadlines = nil
			u.Layer = ""
			u.Body = nil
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
	if u.Sent[identity] >= limit {
		return false
	}
	u.AwaitingFirst = false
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

const anyExit = "__ScenePrivateAnyExit"

// 专用返回与回厅末位共用当前层，正向证据不足不能以失认刷新次数。
func exitLayer(name string) string {
	switch name {
	case "__ScenePrivateForestExit":
		return "__ScenePrivateForestTitle"
	case "__ScenePrivateMailboxExit":
		return "__ScenePrivateMailboxTitle"
	case "__ScenePrivateArenaReturnToList":
		return "InArenaTeamReady"
	}
	return ""
}

func (u *inputUsage) enterLayer(layer string) {
	if layer == "" {
		return
	}
	if u.Layer != "" && u.Layer != layer {
		clear(u.Sent)
		u.Pending = nil
	}
	u.Layer = layer
}

// SceneInput 只发送一次。回厅与开放通知都由父级回跳重新识别。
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
	d := arg.RecognitionDetail
	if task == nil || task.Stopping() || d == nil || !d.Hit || d.Name != arg.CurrentTaskName {
		return false
	}
	box := arg.Box
	if !sceneTarget(d.Name, d.Box, box) {
		return false
	}
	identity, layer := "", ""
	var body pageBody
	switch p.Mode {
	case "back":
		if d.Name != anyExit || d.Box != box {
			return false
		}
		img, err := task.GetController().CacheImage()
		if err != nil || img == nil {
			return false
		}
		source := child(d, "__ScenePrivateAnyExitSource")
		if source == nil || len(source.CombinedResult) != 2 || source.CombinedResult[1] == nil {
			return false
		}
		// 页标与返回箭头在同一帧识别。只有箭头时沿用画面比较。
		page := child(source.CombinedResult[1], "__ScenePrivateExitPage")
		if page != nil && page.Hit && len(page.CombinedResult) > 0 {
			if last := page.CombinedResult[len(page.CombinedResult)-1]; last != nil && last.Box == page.Box {
				layer = last.Name
			}
		}
		body = sampleBody(img)
	case "notice":
		if d.Results == nil || d.Results.Best == nil || d.Box != arg.Box {
			return false
		}
		result, ok := d.Results.Best.AsCustom()
		if !ok || result == nil || result.Box != arg.Box || result.Detail == "" {
			return false
		}
		identity = result.Detail
	default:
		return false
	}
	u := p.usage(ctx, d.Name, defaultRepeatCount, true)
	if u != nil {
		u.enterPage(layer, body)
	}
	if u == nil || !u.reserve(ctx, identity, defaultRepeatCount) || task.Stopping() {
		log.Warn().Str("node", d.Name).Msg("同一操作已达上限或无法确认剩余次数")
		return false
	}
	result, err := runInput(ctx, box, map[string]any{"type": "Click", "param": map[string]any{}})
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

// inputBox 只在发送前将已核对的整框收窄到原业务点击区域。
func inputBox(name string, box maa.Rect) (maa.Rect, bool) {
	switch name {
	case "__SecretShopOpenRefresh":
		inner := maa.Rect{232, 650, 67, 19}
		return inner, inner[0] >= box[0] && inner[1] >= box[1] && inner[0]+inner[2] <= box[0]+box[2] && inner[1]+inner[3] <= box[1]+box[3]
	case "SceneAdvanceKromcruz":
		// 首次展示的对白遮住按钮。来源已核对白及场景，沿用底部落点。
		return maa.Rect{640, 694, 1, 1}, true
	case "SceneCloseAccountRankUp":
		inner := maa.Rect{637, 692, 1, 1}
		return inner, sceneTarget(name, box, inner)
	case "__ScenePrivateOpenSummon":
		// 只收窄落点，稳定性仍按最新原始识别框复核。奇数宽高向上取整。
		w, h := (box[2]+1)/2, (box[3]+1)/2
		return maa.Rect{box[0] + (box[2]-w)/2, box[1] + (box[3]-h)/2, w, h}, true
	case "__ScenePrivateOpenSecretShop":
		return maa.Rect{box[0] + 12, box[1] + 18, 21, 12}, box[2] == 45 && box[3] == 32
	}
	return box, true
}

// 账号升级的原坐标须位于本次识别的底部箭头内。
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
