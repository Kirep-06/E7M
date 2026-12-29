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
	anchors           map[string]string
	readErr, writeErr bool
}

var errRecord = errors.New("record unavailable")

func (r *inputRecord) GetHitCount(node string) (uint64, error) { return r.hits[node], nil }
func (r *inputRecord) GetAnchor(key string) (string, error) {
	if value, ok := r.anchors[key]; ok && !r.readErr {
		return value, nil
	}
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
	if r.anchors != nil {
		r.anchors[key] = value
	}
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
	send := func(layer string) bool {
		r.hits["Exit"]++
		u := p.usage(r, "Exit", 3, true)
		if u == nil {
			return false
		}
		u.enterLayer(layer)
		return u.reserve(r, "", 3)
	}
	if !send("") || !send("List") || !send("") || send("List") || send("") || !send("Hub") {
		t.Fatal("incorrect exit layer accounting")
	}
	r = &inputRecord{hits: map[string]uint64{}}
	if !send("") || !send("") || !send("") || send("") || send("Hub") {
		t.Fatal("unconfirmed layer reset budget")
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
		if u == nil || !p.observeReentry(r, u, "", source, time.Second) || u.Sent[""] != n {
			t.Fatal("reentry lost used inputs", n)
		}
		if n > 0 && u.remaining(source, time.Second).IsZero() {
			t.Fatal("no observation window after recovery")
		}
		if u.reserve(r, "", 3) != (n < 3) {
			t.Fatal("wrong input limit", n)
		}
		u = p.usage(r, "Pick", 3, true)
		if !p.observeReentry(r, u, "", source, time.Second) || n < 3 && u.Pending != nil {
			t.Fatal("ordinary reentry reopened observation")
		}
		r.hits["List"]++
		r.hits["Pick"]++
	}
}

func TestExitAliasDoesNotRefreshBudget(t *testing.T) {
	const alias = "__ScenePrivateMailboxExit"
	p := inputPolicy{After: []string{}}
	r := &inputRecord{hits: map[string]uint64{anyExit: 1}}
	if !p.reserve(r, anyExit, "", 3, true) {
		t.Fatal("initial back")
	}
	r.hits[anyExit]++
	if !p.reserve(r, anyExit, "", 3, true) {
		t.Fatal("second back")
	}
	r.hits[alias]++
	u := p.usage(r, alias, 3, true)
	source := retryIdentity{Exact: "mailbox"}
	if u == nil || !u.resumeControl(r, alias, "", source, time.Second, 3, false) {
		t.Fatal("alias handoff")
	}
	u = p.usage(r, alias, 3, false)
	if u.Sent[""] != 2 || u.remaining(source, time.Second).IsZero() || !u.reserve(r, "", 3) {
		t.Fatal("lost remaining observation")
	}
	r.hits[anyExit]++
	if p.reserve(r, anyExit, "", 3, true) {
		t.Fatal("fourth back")
	}
}

func TestNetworkReentrySharesBudgetAcrossPrompts(t *testing.T) {
	const name = "__ScenePrivateRetry"
	p := inputPolicy{After: []string{}}
	r := &inputRecord{hits: map[string]uint64{name: 1}}
	if !p.reserve(r, name, "", 3, true) {
		t.Fatal("first retry")
	}
	u := p.usage(r, name, 3, false)
	prompt := retryIdentity{Exact: "regular"}
	if !u.rememberWindow(r, "", prompt, time.Now(), time.Time{}, true) {
		t.Fatal("final observation")
	}
	r.hits[name]++
	u = p.usage(r, name, 3, true)
	if u == nil || u.Pending == nil || !u.remaining(prompt, time.Second).IsZero() {
		t.Fatal("lost or renewed original deadline")
	}
	version := retryIdentity{Exact: "version"}
	if !u.resumeControl(r, name, "", version, time.Second, 3, true) || u.Sent[""] != 1 ||
		u.remaining(version, time.Second).IsZero() || !u.remaining(prompt, time.Second).IsZero() {
		t.Fatal("changed prompt reused old evidence or reset the counter")
	}
	if !u.reserve(r, "", 3) || !u.rememberWindow(r, "", version, time.Now(), time.Time{}, true) {
		t.Fatal("second retry")
	}
	r.hits[name]++
	u = p.usage(r, name, 3, true)
	if !u.resumeControl(r, name, "", prompt, time.Second, 3, true) || u.Sent[""] != 2 || !u.reserve(r, "", 3) {
		t.Fatal("third retry")
	}
	r.hits[name]++
	if p.reserve(r, name, "", 3, true) {
		t.Fatal("prompt transition allowed fourth retry")
	}
}

func TestIndependentNetworkRecovery(t *testing.T) {
	p := inputPolicy{After: []string{}}
	r := &inputRecord{hits: map[string]uint64{"Pay": 1}, anchors: make(map[string]string)}
	if !p.reserve(r, "Pay", "", 3, true) {
		t.Fatal("business input")
	}
	for round := range 2 {
		for _, control := range []string{networkRetry, networkClose} {
			for i := range 3 {
				r.hits[control]++
				u := p.usage(r, control, 3, true)
				if u == nil || u.Sent[""] != i || i == 0 && (u.Pending != nil || u.Deadlines != nil) {
					t.Fatalf("round %d %s before attempt %d: %+v", round, control, i+1, u)
				}
				u.Deadlines = map[string]int64{"": 1}
				if !u.reserve(r, "", 3) || !u.rememberWindow(r, "", retryIdentity{Exact: control}, time.Now(), time.Now(), true) {
					t.Fatal("record network input")
				}
				r.hits["__ScenePrivateDiamond"]++
				r.hits["__ScenePrivateRetryGone"]++
			}
			r.hits[control]++
			if p.reserve(r, control, "", 3, true) {
				t.Fatal("fourth input in same outage")
			}
		}
		if !clearNetworkInputs(r) || p.usage(r, networkRetry, 3, false) != nil {
			t.Fatal("old callback reopened on recovery")
		}
		u := p.usage(r, "Pay", 3, true)
		if u == nil || u.Sent[""] != 1 {
			t.Fatal("network recovery lost original business count")
		}
	}
	r.readErr = true
	if clearNetworkInputs(r) || p.reserve(r, networkRetry, "", 3, true) {
		t.Fatal("unreadable record treated as recovery")
	}
}
