package exploration

import (
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"slices"
	"testing"
)

type testLootPipeline struct {
	nodes    map[string]*maa.Node
	loseJump bool
}

func (p testLootPipeline) GetNode(k string) (*maa.Node, error) { return p.nodes[k], nil }
func (p testLootPipeline) OverrideNext(name string, list []maa.NextItem) error {
	p.nodes[name].Next = slices.Clone(list)
	if p.loseJump {
		p.nodes[name].Next[0].JumpBack = false
	}
	return nil
}
func TestLootBoundary(t *testing.T) {
	const step, parent = prefix + "Narration", prefix + "CloseLoot"
	list := []maa.NextItem{{Name: "SceneWaitNetworkExit", JumpBack: true}, {Name: step}, {Name: prefix + "Map"}, {Name: prefix + "ObserveLoot", JumpBack: true}}
	c := lootClose{Requested: true, Round: 1, Deadline: 30000, Card: lootCard{Name: sample{15, 40}}}
	for _, test := range []string{"ok", "foreign handler", "changed handler", "changed list", "lost jump", "stop"} {
		g := target{rounds: map[int64]round{7: {parent: parent, context: 3, listType: "next", items: list}}}
		o := g.origin(7, step, c, 29999)
		if !o.crossed(7, step, c, 30001) || o.crossed(7, step, c, 29999) || o.crossed(8, step, c, 30001) || o.crossed(7, parent, c, 30001) || g.origin(7, step, c, 30000).crossed(7, step, c, 30001) {
			t.Fatal("wrong boundary or unrelated error selected recovery")
		}
		for i := 0; i < 4; i++ {
			other := c
			switch i {
			case 0:
				other.Requested = false
			case 1:
				other.Card.Name = sample{40, 15}
			case 2:
				other.Round++
			case 3:
				other.Deadline--
			}
			if o.crossed(7, step, other, 30001) {
				t.Fatal("different request accepted")
			}
		}
		p := testLootPipeline{nodes: map[string]*maa.Node{parent: {Next: slices.Clone(list)}, step: {OnError: []maa.NextItem{{Name: resumeLoot}, {Name: "FailedNode"}}}, resumeLoot: {}}}
		if test == "foreign handler" {
			p.nodes[step].OnError = []maa.NextItem{{Name: "keep"}}
			if g.arm(p, o) || p.nodes[step].OnError[0].Name != "keep" {
				t.Fatal("overwrote foreign handler")
			}
			continue
		}
		if !g.arm(p, o) || g.recoveryMatch(7) {
			t.Fatal("ordinary list can recover")
		}
		g.rounds[7] = round{parent: step, context: 3, listType: "on_error", items: p.nodes[step].OnError}
		if !g.recoveryMatch(7) || g.recoveryMatch(8) {
			t.Fatal("wrong recovery root")
		}
		switch test {
		case "changed handler":
			p.nodes[step].OnError = nil
		case "lost jump":
			p.loseJump = true
		case "changed list":
			p.nodes[parent].Next[0].Anchor = true
		case "stop":
			g.OnTaskerTask(nil, maa.EventStatusCancelled, maa.TaskerTaskDetail{TaskID: 7})
		}
		if g.resume(p, 7, c, 30002) != (test == "ok") || g.resume(p, 7, c, 30003) {
			t.Fatalf("%s: recovery result", test)
		}
		if test == "ok" && (!slices.Equal(list, p.nodes[resumeLoot].Next) || !lootHandlers(p.nodes[step].OnError)) {
			t.Fatal("parent list or handler changed")
		}
	}
}

func TestLootFinalNetwork(t *testing.T) {
	c := lootClose{Requested: true, Deadline: 92000, Round: 3}
	if c.interruptFinal(false) || !c.interruptFinal(true) || c.interruptFinal(true) || c.Deadline != 92000 || !c.Requested {
		t.Fatal("unbounded final capture or unknown overlay accepted")
	}
}
