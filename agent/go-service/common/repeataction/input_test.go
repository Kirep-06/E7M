package repeataction

import (
	"errors"
	"testing"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type inputRecord struct {
	hits              map[string]uint64
	key, raw          string
	readErr, writeErr bool
}

var errRecord = errors.New("record unavailable")

func (r *inputRecord) GetHitCount(node string) (uint64, error) { return r.hits[node], nil }
func (r *inputRecord) GetAnchor(key string) (string, error) {
	if key != r.key || r.readErr {
		return "", errRecord
	}
	return r.raw, nil
}
func (r *inputRecord) SetAnchor(key, value string) error {
	if r.writeErr {
		return errRecord
	}
	r.key, r.raw = key, value
	return nil
}

func TestSceneTarget(t *testing.T) {
	const name = "SceneCloseAccountRankUp"
	point := maa.Rect{637, 692, 1, 1}
	arrow := maa.Rect{624, 683, 26, 18}
	if !sceneTarget(name, arrow, point) || !sceneTarget("SceneCloseRewardPopup", arrow, arrow) {
		t.Fatal("valid target rejected")
	}
	if sceneTarget(name, maa.Rect{596, 209, 88, 23}, point) || sceneTarget(name, maa.Rect{611, 683, 26, 18}, point) ||
		sceneTarget(name, arrow, maa.Rect{638, 692, 1, 1}) || sceneTarget("SceneCloseRewardPopup", arrow, point) {
		t.Fatal("invalid fixed target")
	}
}

func TestInputReservation(t *testing.T) {
	p := inputPolicy{After: []string{"Arrived"}}
	r := &inputRecord{hits: map[string]uint64{"Tap": 1}}
	send := func(first bool) bool { return p.reserve(r, "Tap", "", 3, first) }
	if !send(true) {
		t.Fatal("first input rejected")
	}
	r.readErr = true
	if send(false) {
		t.Fatal("lost anchor reinitialized for an inner input")
	}
	r.readErr = false
	if !send(false) || !send(false) || send(false) {
		t.Fatal("wrong inner limit")
	}
	r.hits["Tap"]++
	r.hits["Gone"]++
	if send(true) {
		t.Fatal("temporary miss reset the limit")
	}
	r.hits["Arrived"]++
	if !send(true) {
		t.Fatal("confirmed next stage not accepted")
	}
	r.hits["Arrived"] = 0
	if send(true) {
		t.Fatal("decreasing counter accepted")
	}
	r.hits["Arrived"] = 1
	r.writeErr = true
	if send(false) {
		t.Fatal("write failure ignored")
	}
	r.writeErr = false
	r.raw = "broken"
	if send(true) {
		t.Fatal("damaged record reinitialized")
	}
	r.readErr = true
	if send(true) {
		t.Fatal("missing prior record reinitialized")
	}
}

func TestInputIdentity(t *testing.T) {
	p := inputPolicy{After: []string{}}
	r := &inputRecord{hits: map[string]uint64{}}
	send := func(page string) bool {
		r.hits["Exit"]++
		return p.reserve(r, "Exit", page, 3, true)
	}
	if !send("List") || !send("List") || !send("List") || send(unknownPage) || send("List") || !send("Hub") || send("List") {
		t.Fatal("incorrect exit page accounting")
	}
	r = &inputRecord{hits: map[string]uint64{}}
	if !send(unknownPage) || send(unknownPage) || send("Hub") {
		t.Fatal("unconfirmed page granted a new attempt")
	}
	r = &inputRecord{hits: map[string]uint64{"Open": 1}}
	p.Peer = "Full"
	if !p.reserve(r, "Open", "", 1, true) {
		t.Fatal("first input rejected")
	}
	r.hits["Full"]++
	p.Peer = "Open"
	if p.reserve(r, "Full", "", 1, true) {
		t.Fatal("alias bypassed a single input limit")
	}
}

func TestReentryKeepsInputCount(t *testing.T) {
	p := inputPolicy{After: []string{"Selected"}, Resume: "List"}
	r := &inputRecord{hits: map[string]uint64{"Pick": 1, "List": 1}}
	source := retryIdentity{Exact: "slot"}
	for n := 0; n <= 3; n++ {
		u := p.usage(r, "Pick", 3, true)
		if u == nil || !p.observeReentry(r, u, source, time.Second) || u.Sent[""] != n {
			t.Fatal("reentry lost used inputs", n)
		}
		if n > 0 && u.remaining(source, time.Second).IsZero() {
			t.Fatal("no observation window after recovery")
		}
		if u.reserve(r, "", 3) != (n < 3) {
			t.Fatal("wrong input limit", n)
		}
		u = p.usage(r, "Pick", 3, true)
		if !p.observeReentry(r, u, source, time.Second) || n < 3 && u.Pending != nil {
			t.Fatal("ordinary reentry reopened observation")
		}
		r.hits["List"]++
		r.hits["Pick"]++
	}
}
