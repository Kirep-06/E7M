package arena

import (
	"bytes"
	"encoding/json"
	"fmt"
	"image"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type listTarget struct{}

type listSample struct {
	NPC      []byte   `json:"npc"`
	Rows     names    `json:"rows"`
	Branch   int      `json:"branch"`
	Round    uint64   `json:"round"`
	Known    [][]byte `json:"known"`
	Identity int      `json:"identity"`
}

// 名称轻微波动不能增加额度。近似只用于归并次数，临发仍以 sameTarget 严格核对本次名称和挑战分支。
func (s *listSample) rememberNPC(known [][]byte) bool {
	s.Known = known
	for i, name := range known {
		same, valid := sameName(name, s.NPC)
		if !valid {
			return false
		}
		if same {
			s.Identity = i + 1
			return true
		}
	}
	if len(s.NPC) == 0 {
		return false
	}
	s.Known = append(known, s.NPC)
	s.Identity = len(s.Known)
	return true
}

func (s listSample) result(box maa.Rect) *maa.CustomRecognitionResult {
	r := &maa.CustomRecognitionResult{Box: box}
	if s.Identity > 0 {
		r.Detail = fmt.Sprintf(`{"InputIdentity":"%d"}`, s.Identity)
	}
	return r
}

func sameTarget(a, b listSample) bool {
	if len(a.NPC) != 0 || len(b.NPC) != 0 {
		return a.Branch == b.Branch && bytes.Equal(a.NPC, b.NPC)
	}
	_, same := matchOpponents("ArenaSameOpponents", a.Rows, b.Rows)
	return same
}

func readTarget(node string, img image.Image, d *maa.RecognitionDetail, saved []byte) (listSample, bool) {
	var sample listSample
	if d == nil || !d.Hit || d.Name != node+"Source" {
		return sample, false
	}
	badge := d.Box
	switch node {
	case "__ArenaRefresh":
		rows, ok := readNames(img)
		return listSample{Rows: rows}, ok
	case "__ArenaNpcChallenge":
		// 原挑战和再挑战共用选中金边，但两帧不能在两种按钮间切换。
		if len(d.CombinedResult) != 3 || d.CombinedResult[0] == nil || d.CombinedResult[1] == nil ||
			d.CombinedResult[1].Name != "__ArenaNpcPickSource" {
			return sample, false
		}
		sample.Branch = len(d.CombinedResult[0].CombinedResult)
		if sample.Branch != 1 && sample.Branch != 2 {
			return sample, false
		}
		badge = d.CombinedResult[1].Box
	case "__ArenaNpcPick":
	default:
		return sample, false
	}
	sample.NPC = npcName(img, badge)
	return sample, len(sample.NPC) != 0 && (node == "__ArenaNpcPick" || bytes.Equal(sample.NPC, saved))
}

const refreshConflict = "__ArenaChoiceVisible"

func (*listTarget) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	node := a.CurrentTaskName
	state := "__ArenaNpcList"
	switch a.CustomRecognitionName {
	case "ArenaNpcTarget":
		switch node {
		case "__ArenaRetryNpcPick", "__ArenaNpcChanged":
			node = "__ArenaNpcPick"
		case "__ArenaRetryNpcChallenge":
			node = "__ArenaNpcChallenge"
		}
		if node != "__ArenaNpcPick" && node != "__ArenaNpcChallenge" {
			return nil, false
		}
	case "ArenaRefreshTarget":
		if node != "__ArenaRefresh" {
			return nil, false
		}
		state = "__ArenaPvpList"
	default:
		return nil, false
	}
	before, err := ctx.GetNodeJSON(state)
	var saved struct{ Attach listSample }
	if err != nil || json.Unmarshal([]byte(before), &saved) != nil {
		return nil, false
	}
	// A valid replacement at the same badge ends the old attempt, even if the
	// old image returns. A missing badge alone is not a different opponent.
	if a.CurrentTaskName == "__ArenaNpcChanged" {
		d, err := ctx.RunRecognition("__ArenaNpcPickSource", a.Img)
		if err != nil || d == nil || !d.Hit || len(saved.Attach.NPC) == 0 {
			return nil, false
		}
		name := npcName(a.Img, d.Box)
		if len(name) == 0 || bytes.Equal(name, saved.Attach.NPC) {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: d.Box}, true
	}
	read := func(img image.Image) (listSample, maa.Rect, bool) {
		d, err := ctx.RunRecognition(node+"Source", img)
		if err != nil || d == nil {
			return listSample{}, maa.Rect{}, false
		}
		// Reject a refresh on a frame where a row can be selected or challenged.
		if node == "__ArenaRefresh" && d.Hit {
			choice, err := ctx.RunRecognition(refreshConflict, img)
			if err != nil || choice == nil || choice.Hit {
				return listSample{}, maa.Rect{}, false
			}
		}
		sample, ok := readTarget(node, img, d, saved.Attach.NPC)
		return sample, d.Box, ok
	}
	// 补点只读本帧，不覆盖首击的名称和挑战分支。
	if node != a.CurrentTaskName {
		current, box, ok := read(a.Img)
		if !ok || !sameTarget(saved.Attach, current) || task.Stopping() {
			return nil, false
		}
		return saved.Attach.result(box), true
	}
	round, err := ctx.GetHitCount(state)
	if err != nil || round == 0 {
		return nil, false
	}
	last, box, ok := read(a.Img)
	if !ok || task.Stopping() {
		return nil, false
	}
	if current, err := ctx.GetNodeJSON(state); err != nil || current != before || task.Stopping() {
		return nil, false
	}
	// A JumpBack returns to the same list visit. Never replace its identity
	// with the first image seen after network recovery.
	if saved.Attach.Round == round && (node != "__ArenaNpcChallenge" || saved.Attach.Branch != 0) {
		if !sameTarget(saved.Attach, last) {
			return nil, false
		}
		return saved.Attach.result(box), true
	}
	if node != "__ArenaRefresh" && !last.rememberNPC(saved.Attach.Known) {
		return nil, false
	}
	last.Round = round
	if err := ctx.OverridePipeline(map[string]any{state: map[string]any{"attach": last}}); err != nil {
		return nil, false
	}
	return last.result(box), true
}

// 列表只负责等稳。下一轮仍从新图选择 NPC 并独立核对名称、位置和遮挡。
type stableNPCList struct{}

func (*stableNPCList) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || arg.Img == nil || !recogtarget.RoundAvailable(arg.TaskID) {
		return nil, false
	}
	const source = "__ArenaNpcListSource"
	node, err := ctx.GetNode(source)
	if err != nil || node == nil || node.PreWaitFreezes == nil {
		return nil, false
	}
	d, err := ctx.RunRecognition(source, arg.Img)
	if err != nil || d == nil || !d.Hit || d.Name != source {
		return nil, false
	}
	if !recogtarget.WaitListStable(ctx, arg, d.Box, node.PreWaitFreezes) {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: d.Box}, true
}
