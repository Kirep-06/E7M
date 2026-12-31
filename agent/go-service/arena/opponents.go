package arena

import (
	"encoding/json"
	"image"
	"math/bits"
	"sync"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// 只有选行等待发现冲突时才锁定该任务，不能让后来的正确画面覆盖冲突。
// 复用 exploration 的任务结束清理，锁内不读取截图或调用 Framework。
type opponents struct {
	mu       sync.Mutex
	rejected map[int64]bool
}

func (o *opponents) OnTaskerTask(_ *maa.Tasker, status maa.EventStatus, d maa.TaskerTaskDetail) {
	if status == maa.EventStatusSucceeded || status == maa.EventStatusFailed || status == maa.EventStatusCancelled {
		o.mu.Lock()
		delete(o.rejected, d.TaskID)
		o.mu.Unlock()
	}
}

func (o *opponents) blocked(id int64) bool {
	o.mu.Lock()
	defer o.mu.Unlock()
	return id <= 0 || o.rejected[id]
}

var _ maa.CustomRecognitionRunner = &opponents{}

// 只比较玩家名的亮字轮廓。积分会变，英雄数量也不固定。
// 沿用 SecretShop 的任务内 attach 和 Dice 相似度，避免共享账号或任务状态。
type names [3][]byte

func nameMask(img image.Image, area image.Rectangle, rejectClipped bool) []byte {
	if img == nil || !area.In(img.Bounds()) {
		return nil
	}
	mask := make([]byte, (area.Dx()*area.Dy()+7)/8)
	n, count := 0, 0
	for y := area.Min.Y; y < area.Max.Y; y++ {
		for x := area.Min.X; x < area.Max.X; x++ {
			_, g, _, _ := img.At(x, y).RGBA()
			if g>>8 > 159 {
				if rejectClipped && (x == area.Min.X || y == area.Min.Y || x == area.Max.X-1 || y == area.Max.Y-1) {
					return nil
				}
				mask[n/8] |= 1 << (n % 8)
				count++
			}
			n++
		}
	}
	if count < 18 {
		return nil
	}
	return mask
}

// NPC 徽标相同，名称可能有两行。完整轮廓须逐位相同，碎裂动画触边时不取样。
func npcName(img image.Image, badge maa.Rect) []byte {
	if img == nil || img.Bounds() != image.Rect(0, 0, 1280, 720) ||
		badge[2] != 29 || badge[3] != 29 || badge[0] < 297 || badge[0] > 367-29 ||
		badge[1] < 164 || badge[1] > 519-29 {
		return nil
	}
	return nameMask(img, image.Rect(82, 10, 294, 78).Add(image.Pt(badge[0], badge[1])), true)
}

func readNames(img image.Image) (names, bool) {
	var rows names
	for i := range rows {
		top := 198 + 128*i
		rows[i] = nameMask(img, image.Rect(394, top, 553, top+34), false)
		if rows[i] == nil {
			return names{}, false
		}
	}
	return rows, true
}

func sameName(a, b []byte) (bool, bool) {
	if len(a) == 0 || len(a) != len(b) {
		return false, false
	}
	total, both := 0, 0
	for j, v := range a {
		total += bits.OnesCount8(v) + bits.OnesCount8(b[j])
		both += bits.OnesCount8(v & b[j])
	}
	return 200*both >= 65*total, total != 0
}

func changedRows(before, after names) (int, bool) {
	different := 0
	for i, a := range before {
		same, valid := sameName(a, after[i])
		if !valid {
			return 0, false
		}
		if !same {
			different++
		}
	}
	return different, true
}

// 主动刷新允许一位重复。单行变化既不能确认刷新成功，也不能补点。
func matchOpponents(component string, before, after names) (int, bool) {
	count, valid := changedRows(before, after)
	if !valid {
		return -1, component == "ArenaRosterUnconfirmed"
	}
	switch component {
	case "ArenaSameOpponents":
		return count, count == 0
	case "ArenaRosterUnconfirmed":
		return count, count > 0
	case "ArenaNewOpponents":
		return count, count >= 2
	default:
		return count, false
	}
}

func (o *opponents) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil {
		return nil, false
	}
	if arg.CustomRecognitionName == "ArenaObserveSelection" {
		task := ctx.GetTasker()
		if task == nil || task.Stopping() {
			return nil, false
		}
		progress := o.observe(arg.TaskID, arg.CurrentTaskName, func(node string) (bool, bool) {
			d, err := ctx.RunRecognition(node, arg.Img)
			if err != nil || d == nil {
				return false, false
			}
			return d.Hit, true
		})
		if !progress || task.Stopping() {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: arg.Roi}, true
	}
	if arg.CustomRecognitionName == "ArenaSelectionAllowed" || arg.CustomRecognitionName == "ArenaSelectionRejected" {
		if o.blocked(arg.TaskID) != (arg.CustomRecognitionName == "ArenaSelectionRejected") {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: arg.Roi}, true
	}
	rows, ok := readNames(arg.Img)
	if !ok {
		if arg.CustomRecognitionName == "ArenaRosterUnconfirmed" {
			return &maa.CustomRecognitionResult{Box: arg.Roi}, true
		}
		return nil, false
	}
	const node = "__ArenaPvpList"
	switch arg.CustomRecognitionName {
	case "ArenaNewOpponents", "ArenaSameOpponents", "ArenaRosterUnconfirmed":
		// A missing or invalid snapshot ends the refresh attempt as a conflict.
		unconfirmed := arg.CustomRecognitionName == "ArenaRosterUnconfirmed"
		data, err := ctx.GetNodeJSON(node)
		if err != nil {
			log.Error().Err(err).Msg("读取竞技场对手列表失败")
			if unconfirmed {
				return &maa.CustomRecognitionResult{Box: arg.Roi}, true
			}
			return nil, false
		}
		var saved struct{ Attach struct{ Rows names } }
		if err = json.Unmarshal([]byte(data), &saved); err != nil {
			log.Error().Err(err).Msg("解析竞技场对手列表失败")
			if unconfirmed {
				return &maa.CustomRecognitionResult{Box: arg.Roi}, true
			}
			return nil, false
		}
		count, matched := matchOpponents(arg.CustomRecognitionName, saved.Attach.Rows, rows)
		log.Debug().Int64("task_id", arg.TaskID).Str("component", arg.CustomRecognitionName).
			Int("changed_rows", count).Bool("matched", matched).Msg("竞技场对手列表复核")
		if !matched {
			return nil, false
		}
	default:
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: arg.Roi}, true
}

// Repeat 只把首项命中作为进展，不会把命中时的画面交给父节点。
// 错排或双亮即使只出现一帧也必须终止本次选人。
func (o *opponents) observe(id int64, node string, recognize func(string) (bool, bool)) bool {
	if o.blocked(id) {
		return true
	}
	var check string
	switch node {
	case "__ArenaObserveFirst":
		check = "__ArenaConflictFirstSource"
	case "__ArenaObserveSecond":
		check = "__ArenaConflictSecondSource"
	case "__ArenaObserveThird":
		check = "__ArenaConflictThirdSource"
	}
	if check != "" {
		if hit, ok := recognize(check); ok && !hit {
			if visible, valid := recognize("__ArenaSelectionVisible"); valid {
				return visible
			}
		}
	}
	o.mu.Lock()
	if o.rejected == nil {
		o.rejected = make(map[int64]bool)
	}
	o.rejected[id] = true
	o.mu.Unlock()
	log.Warn().Int64("task_id", id).Str("node", node).Msg("竞技场选人冲突或识别失败，禁止继续选人或挑战")
	return true
}
