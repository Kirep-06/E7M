package exploration

import (
	"slices"
	"strings"
	"sync"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// The framework shares the first screenshot among all candidates in a list.
// A new capture inside ExploreTarget does not replace that outer screenshot.
type target struct {
	mu          sync.Mutex
	rounds      map[int64]round
	motion      map[int64]sample
	loot        map[int64]lootChanges
	eventRounds map[int64]int
	rechecks    map[int64]recheckSummary
}

const maxEventRounds = 3

// Count complete observation attempts separately from issued choices. ReadEvent,
// network recovery and outer list changes must not start a fresh allowance.
func (t *target) beginEventRound(id int64) int {
	t.mu.Lock()
	defer t.mu.Unlock()
	if id <= 0 || t.eventRounds[id] >= maxEventRounds {
		return 0
	}
	if t.eventRounds == nil {
		t.eventRounds = make(map[int64]int)
	}
	t.eventRounds[id]++
	return t.eventRounds[id]
}

// Cancelled final captures do not consume taps. The two limits belong to
// different phases of the same card, not to a particular list or frame.
type lootChanges struct {
	before, after int
	different     bool
	gone          bool
	incoming      *lootCard
	recovery      *lootOrigin
}

func (c lootChanges) exhausted() bool { return c.before >= 3 || c.after >= 3 }

func (t *target) changes(id int64) lootChanges {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.loot[id]
}

func (t *target) changed(id int64, sent, different, final bool) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.loot == nil {
		t.loot = make(map[int64]lootChanges)
	}
	c := t.loot[id]
	c.different = c.different || different
	if final && !c.exhausted() {
		if sent {
			c.after++
		} else {
			c.before++
		}
	}
	t.loot[id] = c
}

func (t *target) progress(id int64) {
	t.mu.Lock()
	defer t.mu.Unlock()
	delete(t.loot, id)
	delete(t.eventRounds, id)
}

// 回到主页并提交 credit 后，新回执已不引用旧战斗采样。
// Again 仍可能需要补点，保留请求、候选轮次和框架识别详情。
func (t *target) releaseSettlement(id int64) {
	t.mu.Lock()
	delete(t.motion, id)
	t.mu.Unlock()
	templateImages.clear()
}

// A missing control, network layer or blank frame is never a card change.
func (t *target) observeCard(id int64, p evidence) bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.loot == nil {
		t.loot = make(map[int64]lootChanges)
	}
	c := t.loot[id]
	switch p.Kind {
	case "cardGap":
		c.gone = true
	case "nextCard":
		c.different = c.different || !c.gone || c.incoming != nil && !c.incoming.same(p.Card)
		if c.incoming == nil {
			c.incoming = &p.Card
		}
	case "otherCard":
		c.different = true
	default:
		if c.gone && (p.Box != (box{}) || p.Card.same(p.Card)) {
			c.different = true
		}
	}
	t.loot[id] = c
	return !c.different && c.gone == (p.Kind == "nextCard")
}

type round struct {
	parent, listType    string
	context, node, list int64
	number              uint64
	items               []maa.NextItem
	invalid             bool
}

// Mixed lists share the first screenshot with native recognitions.
func (t *target) available(id int64) bool {
	t.mu.Lock()
	r, active := t.rounds[id]
	t.mu.Unlock()
	// Standalone recognition has no NextList and cannot issue an action.
	if !active {
		return !recogtarget.RoundConsumed(id)
	}
	return !r.invalid && recogtarget.RoundAvailable(id)
}

func (t *target) blocked(id int64) bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.rounds[id].invalid
}

func (t *target) invalidate(id int64, name string) {
	t.mu.Lock()
	defer t.mu.Unlock()
	r := t.rounds[id]
	if !slices.ContainsFunc(r.items, func(i maa.NextItem) bool { return i.Name == name }) {
		// Missing or unrelated start notification. Only task end can clear this.
		r = round{}
	}
	recogtarget.InvalidateRound(id, r.context, r.node, r.list, r.number)
	r.invalid = true
	t.rounds[id] = r
}

func (t *target) OnNodeNextList(_ *maa.Context, status maa.EventStatus, d maa.NodeNextListDetail) {
	if d.TaskID <= 0 || d.ParentTaskID != 0 || d.TaskParent != nil || d.ContextID <= 0 ||
		d.NodeID <= 0 || d.ListID <= 0 || d.Round == 0 || d.Name != root && !strings.HasPrefix(d.Name, prefix) {
		return
	}
	t.mu.Lock()
	defer t.mu.Unlock()
	r, active := t.rounds[d.TaskID]
	if status == maa.EventStatusStarting {
		if !active {
			t.rounds[d.TaskID] = round{parent: d.Name, listType: d.ListType, context: d.ContextID, node: d.NodeID, list: d.ListID, number: d.Round, items: d.List}
		} else {
			// An overlapping start cannot identify the end of the previous frame.
			t.rounds[d.TaskID] = round{invalid: r.invalid}
		}
		return
	}
	if !active || r.context != d.ContextID || r.node != d.NodeID || r.list != d.ListID || r.number != d.Round {
		return
	}
	if !r.invalid || status == maa.EventStatusFailed && d.Reason == "no_candidate_selected" && d.SelectedIndex == nil {
		delete(t.rounds, d.TaskID)
	}
}

func (t *target) OnTaskerTask(task *maa.Tasker, status maa.EventStatus, d maa.TaskerTaskDetail) {
	if status == maa.EventStatusSucceeded || status == maa.EventStatusFailed || status == maa.EventStatusCancelled {
		t.mu.Lock()
		pending, ok := t.rechecks[d.TaskID]
		delete(t.rechecks, d.TaskID)
		delete(t.motion, d.TaskID)
		delete(t.rounds, d.TaskID)
		delete(t.loot, d.TaskID)
		delete(t.eventRounds, d.TaskID)
		t.mu.Unlock()
		if d.Entry == root {
			templateImages.clear()
		}
		if ok {
			outcome := "task_failed"
			if status == maa.EventStatusCancelled || task != nil && task.Stopping() {
				outcome = "cancelled"
			} else if status == maa.EventStatusSucceeded {
				outcome = "task_ended_without_recheck"
			}
			pending.report(d.TaskID, "", outcome)
		}
	}
}

func (*target) OnNodePipelineNode(*maa.Context, maa.EventStatus, maa.NodePipelineNodeDetail) {}

// E7MSkipEmptyNodeEvents 仅允许构建适配跳过下方三个空回调。增加处理逻辑时移除此声明。
func (*target) E7MSkipEmptyNodeEvents() {}

func (*target) OnNodeRecognitionNode(*maa.Context, maa.EventStatus, maa.NodeRecognitionNodeDetail) {}
func (*target) OnNodeActionNode(*maa.Context, maa.EventStatus, maa.NodeActionNodeDetail)           {}
func (*target) OnNodeRecognition(*maa.Context, maa.EventStatus, maa.NodeRecognitionDetail)         {}
func (*target) OnNodeAction(*maa.Context, maa.EventStatus, maa.NodeActionDetail)                   {}
