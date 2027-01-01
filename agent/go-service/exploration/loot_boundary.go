package exploration

import (
	"reflect"
	"slices"
	"strings"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

const resumeLoot = prefix + "ResumeLoot"

// A recognition hit can be delivered to ExploreVerify after the observation
// round ends. The old action must fail, but that is not a delivery failure.
// Retain only the source list and request, never the proposed action or box.
type lootOrigin struct {
	Task, Context, Checked int64
	Parent, Step           string
	List                   []maa.NextItem
	Close                  lootClose
}

func (t *target) origin(task int64, name string, c lootClose, checked int64) *lootOrigin {
	t.mu.Lock()
	defer t.mu.Unlock()
	r := t.rounds[task]
	if r.invalid || r.listType != "next" || !strings.HasPrefix(r.parent, prefix) ||
		!slices.Contains(r.items, maa.NextItem{Name: name}) ||
		!slices.Contains(r.items, maa.NextItem{Name: prefix + "ObserveLoot", JumpBack: true}) {
		return nil
	}
	return &lootOrigin{task, r.context, checked, r.parent, name, r.items, c}
}

func (o *lootOrigin) crossed(task int64, step string, c lootClose, now int64) bool {
	return o != nil && task > 0 && o.Task == task && o.Context > 0 && o.Step == step &&
		c.Round > 0 && c.Round <= 3 && o.Checked >= c.Deadline-30_000 && o.Checked < c.Deadline &&
		c.expired(now) && reflect.DeepEqual(o.Close, c)
}

type lootPipeline interface {
	GetNode(string) (*maa.Node, error)
	OverrideNext(string, []maa.NextItem) error
}

func (o *lootOrigin) source(ctx lootPipeline) bool {
	parent, err := ctx.GetNode(o.Parent)
	return err == nil && parent != nil && slices.Equal(parent.Next, o.List)
}

// Inner RunAction receives a pipeline copy. The parent owns the static
// handlers. Only a matching boundary crossing arms a return to its list.
func lootHandlers(items []maa.NextItem) bool {
	return slices.Equal(items, []maa.NextItem{{Name: resumeLoot}, {Name: "FailedNode"}})
}

func (t *target) arm(ctx lootPipeline, o *lootOrigin) bool {
	n, err := ctx.GetNode(o.Step)
	if err != nil || n == nil || !lootHandlers(n.OnError) || !o.source(ctx) {
		return false
	}
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.loot == nil {
		t.loot = make(map[int64]lootChanges)
	}
	c := t.loot[o.Task]
	c.recovery = o
	t.loot[o.Task] = c
	return true
}

func (t *target) recoveryMatch(id int64) bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	o, r := t.loot[id].recovery, t.rounds[id]
	return o != nil && !r.invalid && o.Task == id && o.Context == r.context && o.Step == r.parent &&
		r.listType == "on_error" && lootHandlers(r.items)
}

func (t *target) resume(ctx lootPipeline, task int64, c lootClose, now int64) bool {
	t.mu.Lock()
	state := t.loot[task]
	o := state.recovery
	if o == nil {
		t.mu.Unlock()
		return false
	}
	state.recovery = nil
	t.loot[task] = state
	t.mu.Unlock()

	step, err := ctx.GetNode(o.Step)
	if err != nil || step == nil || !lootHandlers(step.OnError) || !o.crossed(task, o.Step, c, now) ||
		!o.source(ctx) || !restoreList(ctx, o.List) {
		return false
	}
	log.Info().Str("step", o.Step).Int("round", c.Round).Msg("关窗观察跨轮，未发旧输入，返回原候选列表")
	return true
}

// Exhausting the inputs on a live card leaves the original timed result
// observation in force. The same card cannot re-enter as a fresh request.
func (t *target) awaitingCard(id int64, s journal) bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	r := t.rounds[id]
	return id > 0 && !r.invalid && r.context > 0 && r.parent == prefix+"CloseLoot" &&
		r.listType == "on_error" && lootHandlers(r.items) && t.loot[id].recovery == nil &&
		s.Request != nil && s.Request.Step == "CloseLoot" && s.Close.Requested &&
		s.Close.Round == 1 && !s.Close.OnlyResult && s.Close.Card.same(s.Request.Target.Card)
}

func restoreList(ctx lootPipeline, list []maa.NextItem) bool {
	if len(list) == 0 || ctx.OverrideNext(resumeLoot, list) != nil {
		return false
	}
	node, err := ctx.GetNode(resumeLoot)
	return err == nil && node != nil && slices.Equal(node.Next, list)
}
