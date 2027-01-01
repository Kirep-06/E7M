package exploration

import (
	"encoding/json"
	"image/png"
	"os"
	"slices"
	"testing"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestEventTextSignature(t *testing.T) {
	file, err := os.Open("../../../tests/E7MTestset/ADB/Default/DimensionalExploration/Explore00519.png")
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	img, err := png.Decode(file)
	if err != nil {
		t.Fatal(err)
	}
	f := frame{img: img}
	// NodeProgressionBot._event_signature, EAB 7d08d2e, same three-card frame.
	const want = "ce6d8d8977ad8fc8c8086a0773c04ff3635f34f6dbb15c9a478a8103a003a898"
	if got := f.eventSignature(); got != want {
		t.Fatalf("event text mask: got %s, want %s", got, want)
	}
}

func TestChooseEventTextTransition(t *testing.T) {
	a, b := box{79, 556, 362, 131}, box{459, 556, 362, 131}
	initial := evidence{Box: a, Refs: []box{a, b}, Choices: []box{a, b}, Picture: sample{12, 18, 42}, Signature: "caption and first options"}
	next := journal{Route: "Event", LastChoice: true, Steps: 7}
	next.Event.choices(initial.Signature, initial.Choices, false)
	for _, tc := range []struct {
		signature string
		ready     bool
	}{
		{initial.Signature, true}, {"same caption but different options", false}, {"", false},
	} {
		fresh := initial
		fresh.Signature = tc.signature
		c := candidate{evidence: initial}
		miss := c.cancelOnTransition("ChooseEvent", fresh, next, true, true)
		if miss == tc.ready || (c.Next != nil) != tc.ready {
			t.Fatal("text change must invalidate the whole round")
		}
		if !tc.ready && c.input(nil, nil, "ChooseEvent", 1, false, nil) {
			t.Fatal("stale selection issued")
		}
		if c.eventReady(0) {
			t.Fatal("two captures cannot authorize a choice")
		}
	}
}

func TestEventFinalCapture(t *testing.T) {
	a, b, c := box{79, 556, 362, 131}, box{459, 556, 362, 131}, box{839, 556, 362, 131}
	initial := evidence{Box: a, Refs: []box{a, b, c}, Choices: []box{a, b}, Picture: sample{12, 18, 42}, Signature: "same group"}
	next := journal{Route: "Event", LastChoice: true, EventStart: 100, Steps: 100}
	next.Event.choices(initial.Signature, initial.Choices, false)
	for _, name := range []string{"stable", "text", "unavailable", "reorder", "other card", "covered", "successor", "stop"} {
		t.Run(name, func(t *testing.T) {
			var d eventDraw
			calls := 0
			draw := func(n int) int {
				calls++
				if n != 2 {
					t.Fatal("ineligible card in draw")
				}
				return 1
			}
			p := candidate{evidence: initial}
			if d.check(&p, draw) || calls != 0 || p.cancelOnTransition("ChooseEvent", initial, next, true, true) ||
				!d.check(&p, draw) || calls != 1 || p.Box != a || p.Next.Choice != (box{}) || p.eventReady(100) {
				t.Fatal("second capture must only draw")
			}
			last := initial
			switch name {
			case "text":
				last.Signature = "same caption, changed cost"
			case "unavailable":
				last.Choices = []box{a}
			case "reorder":
				last.Choices = []box{b, a}
			case "other card":
				last.Refs = []box{a, b}
			case "successor":
				last = evidence{}
			}
			miss := p.cancelOnTransition("ChooseEvent", last, next, name != "stop", name != "covered")
			if name != "stable" {
				if miss != (name != "stop") || p.Next != nil || d.check(&p, draw) || calls != 1 || p.eventReady(100) || p.input(nil, nil, "ChooseEvent", 1, false, nil) {
					t.Fatal("withdrawn selection still active")
				}
				return
			}
			if miss || !d.check(&p, draw) || calls != 1 || p.Box != b || p.Next.Choice != b || next.Choice != (box{}) {
				t.Fatal("did not bind the one draw to the last frame")
			}
			data, err := json.Marshal(p)
			var seen candidate
			if err != nil || json.Unmarshal(data, &seen) != nil || !seen.eventReady(1299) || seen.eventReady(1300) {
				t.Fatal("lost verified choice or renewed deadline")
			}
			seen.EventPick = 1
			if seen.eventReady(1299) {
				t.Fatal("draw replaced in transit")
			}
		})
	}
}

func TestEventObservationLimit(t *testing.T) {
	g := target{rounds: make(map[int64]round)}
	r := maa.NodeNextListDetail{ContextEventDetail: maa.ContextEventDetail{ContextID: 1, Reason: "no_candidate_selected"}, TaskID: 7, Name: prefix + "ChooseEvent",
		NodeID: 10, ListID: 3, Round: 1, List: []maa.NextItem{{Name: prefix + "ChooseEvent"}, {Name: prefix + "Map"}}}
	for i := 1; i <= 3; i++ {
		g.OnNodeNextList(nil, maa.EventStatusStarting, r)
		if g.beginEventRound(7) != i {
			t.Fatal("outer list refreshed attempts")
		}
		g.invalidate(7, prefix+"ChooseEvent")
		if !g.blocked(7) {
			t.Fatal("stale map remained eligible")
		}
		g.OnNodeNextList(nil, maa.EventStatusFailed, r)
		r.ListID++
	}
	if g.beginEventRound(7) != 0 || g.blocked(7) || g.beginEventRound(8) != 1 {
		t.Fatal("fourth round, blocked fresh successor, or task leak")
	}
	g.progress(8)
	if g.beginEventRound(8) != 1 || g.beginEventRound(7) != 0 {
		t.Fatal("wrong phase reset")
	}
	g.OnTaskerTask(nil, maa.EventStatusCancelled, maa.TaskerTaskDetail{TaskID: 7})
	if g.beginEventRound(7) != 1 || waitLoot(time.Second, func() bool { return true }) {
		t.Fatal("cancel ignored")
	}
}

func TestEventCancelledChoices(t *testing.T) {
	a, b, c := box{79, 556, 362, 131}, box{459, 556, 362, 131}, box{839, 556, 362, 131}
	for _, offset := range []int{-3, -2, -1, 0, 1, 2, 3} {
		var g eventGroup
		g.choices("page", []box{a, b}, false)
		probe := g
		if !probe.cancel(a) || probe.cancel(a) || !slices.Equal(g.Remaining, []box{a, b}) {
			t.Fatal("invalid cancellation or live slice mutation")
		}
		data, err := json.Marshal(probe)
		if err != nil || json.Unmarshal(data, &g) != nil {
			t.Fatal("lost journal")
		}
		shift := func(p box) box { p[0] += offset; p[1] -= offset; return p }
		moved := []box{shift(a), shift(b), shift(c)}
		if len(g.choices("different", moved, true)) != 0 || len(g.choices("page", moved, false)) != 0 || !g.Cancelled {
			t.Fatal("ambiguous return restarted the choice budget")
		}
		changedSize := shift(b)
		changedSize[2] += 3
		if len(g.choices("page", []box{changedSize}, true)) != 0 || !g.Cancelled {
			t.Fatal("out-of-range width unlocked an option")
		}
		available := g.choices("page", moved, true)
		if abs(offset) > 2 {
			if len(available) != 0 || !g.Cancelled {
				t.Fatal("unverified shift", offset)
			}
			continue
		}
		if !slices.Equal(available, []box{shift(b)}) || !g.cancel(shift(b)) {
			t.Fatal("rejected A or initially unavailable C returned", offset)
		}
		if len(g.choices("page", []box{a, b, c}, true)) != 0 {
			t.Fatal("A to B to A reset the budget")
		}
	}
}

func TestEventChoiceNoRollingDrift(t *testing.T) {
	a, b, c := box{79, 556, 362, 131}, box{459, 556, 362, 131}, box{839, 556, 362, 131}
	var g eventGroup
	g.choices("page", []box{a, b, c}, false)
	if !g.cancel(a) {
		t.Fatal("first warning")
	}
	b[0] += 2
	c[0] += 2
	if !slices.Equal(g.choices("page", []box{b, c}, true), []box{b, c}) || !g.cancel(b) {
		t.Fatal("second warning")
	}
	c[0] += 2
	if len(g.choices("page", []box{c}, true)) != 0 {
		t.Fatal("rolling reference accepted 0 -> 2 -> 4")
	}
}
