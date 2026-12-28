package recogtarget

import (
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestRoundIsolation(t *testing.T) {
	s := &roundSink{tasks: make(map[int64][]*candidateRound)}
	d := maa.NodeNextListDetail{TaskID: 1, NodeID: 5, ListID: 6, Round: 1, List: []maa.NextItem{{Name: "A"}}}
	d.ContextID = 9
	start := func(d maa.NodeNextListDetail) { s.OnNodeNextList(nil, maa.EventStatusStarting, d) }
	finish := func(d maa.NodeNextListDetail) { s.OnNodeNextList(nil, maa.EventStatusFailed, d) }
	start(d)
	outer := s.current(1)
	if outer == nil || !outer.contains(nil, "A") || outer.contains(nil, "B") {
		t.Fatal("member")
	}
	child := d
	child.ContextID++
	start(child)
	if s.consume(1, outer) || !s.consume(1, s.current(1)) {
		t.Fatal("wrong child")
	}
	finish(d)
	if s.current(1) != nil {
		t.Fatal("mismatched end unblocked child")
	}
	finish(child)
	if !s.consume(1, outer) || s.consume(1, outer) {
		t.Fatal("outer not restored")
	}
	other := d
	other.TaskID++
	start(other)
	if s.current(2) == nil || s.current(1) != nil {
		t.Fatal("different task")
	}
	finish(d)
	d.Round++
	start(d)
	if s.current(1) == nil || s.consume(1, outer) {
		t.Fatal("stale snapshot")
	}
	s.OnNodeNextList(nil, maa.EventStatusSucceeded, d)
	if s.current(1) != nil {
		t.Fatal("selected round leaked")
	}
	s.OnTaskerTask(nil, maa.EventStatusCancelled, maa.TaskerTaskDetail{TaskID: 2})
	if len(s.tasks) != 0 {
		t.Fatal("task leaked")
	}
}
